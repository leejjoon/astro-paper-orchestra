"""Initialize, outline, research and write a manuscript."""

import datetime
import json
import os
import os.path as osp
import shutil
import tempfile
import time
from pathlib import Path

from citations import Corpus

from .figures import save_figures_info
from .runner import report
from .workspace import (
    DEFAULT_CONFIG,
    REPO_DIR,
    Workspace,
    WorkspaceError,
    backup,
    require,
)


def compile_tex(tex_path: str) -> str:
    from utils.pdf_utils import compile_latex

    d, name = osp.split(tex_path)
    stem = osp.splitext(name)[0]
    pdf = osp.join(d, f"{stem}.pdf")
    compile_latex(d, pdf, stem, timeout=60)
    return pdf if osp.exists(pdf) else None


DEFAULT_TEMPLATE = osp.join(REPO_DIR, "templates", "aastex7")


def init(
    work: Workspace,
    *,
    materials,
    template=DEFAULT_TEMPLATE,
    force=False,
    idea_filename=DEFAULT_CONFIG["idea_filename"],
    log_filename=DEFAULT_CONFIG["experimental_log_filename"],
    cutoff=None,
    writer_model=None,
    reflection_model=None,
    review_model=None,
    plotting_model=None,
    image_model=None,
):
    if osp.exists(work.config_path) and not force:
        raise WorkspaceError(f"{work.root} is already initialised (use --force to re-initialise).")
    require(materials, "Give the folder with your idea and experimental log.")
    require(osp.join(template, "template.tex"), "Template folder needs template.tex")
    require(osp.join(template, "guidelines.md"), "Template folder needs guidelines.md")

    cfg = dict(DEFAULT_CONFIG)
    cfg["idea_filename"] = idea_filename
    cfg["experimental_log_filename"] = log_filename
    cfg["research_cutoff"] = cutoff or datetime.datetime.now().strftime("%Y-%m")
    models = dict(
        writer_model=writer_model,
        reflection_model=reflection_model,
        review_model=review_model,
        plotting_model=plotting_model,
        image_model=image_model,
    )
    cfg.update({key: value for key, value in models.items() if value})

    for fname in (cfg["idea_filename"], cfg["experimental_log_filename"]):
        require(osp.join(materials, fname), f"Raw materials must contain {fname}")

    os.makedirs(work.root, exist_ok=True)
    if osp.abspath(materials) != work.materials:
        shutil.copytree(materials, work.materials, dirs_exist_ok=True)
    shutil.copytree(template, work.latex, dirs_exist_ok=True)
    shutil.copy(work.template, work.template_skeleton)
    os.makedirs(work.figures, exist_ok=True)
    if not osp.exists(work.figures_info):
        save_figures_info(work, [])
    with open(work.config_path, "w") as f:
        json.dump(cfg, f, indent=2)
    work.mark("init", materials=osp.abspath(materials), template=osp.abspath(template))

    print(f"Initialised {work.root}")
    print(json.dumps(cfg, indent=2))
    print(
        "\nBefore `outline`, review/edit:\n"
        f"   {work.idea}\n   {work.log}\n"
        f"   {work.template}   (title, authors, keywords, acknowledgments)\n"
        f"   {work.guidelines}"
    )


def outline(work: Workspace, *, model=None):
    from google.genai import types  # noqa: F401  (ensures dependency is importable)

    from methods.agents.outline_agent import OutlineAgent
    from methods.claims import InvalidClaimLinks

    cfg = work.load_config()
    model = model or cfg["writer_model"]
    backup(work, "outline", [work.outline])

    t0 = time.time()
    try:
        OutlineAgent(model_name=model, cutoff_date=cfg["research_cutoff"]).run(
            idea_file=work.idea,
            experimental_log_file=work.log,
            latex_template_file=work.input_template(),
            conference_guidelines_file=work.guidelines,
            output_filepath=work.outline,
            figures_info_file=work.figures_info,
        )
    except InvalidClaimLinks as exc:
        raise WorkspaceError(str(exc)) from exc
    work.mark("outline", model=model)
    report(t0, [work.outline])
    print(
        "\nIn outline.json check: plotting_plan (figures to generate), "
        "intro_related_work_plan (search queries), section_plan (structure, citation_hints)."
    )


def literature(work: Workspace, *, model=None):
    from methods.agents.literature_review_agent import HybridLiteratureAgent

    from .research import handoff_id, selection, write_introduction

    cfg = work.load_config()
    require(work.outline, "Run `outline` first.")
    allowed = selection(work)
    if allowed is None and not osp.exists(work.citation_map):
        raise WorkspaceError("Run research and review the reading list before literature.")
    model = model or cfg["writer_model"]
    template = work.input_template()
    outputs = [work.lit_dir, work.template, osp.join(work.latex, "references.bib")]
    if template == work.template:
        outputs.append(work.template_skeleton)
    work.backup("literature", outputs)
    if template == work.template:
        shutil.copy2(template, work.template_skeleton)

    t0 = time.time()
    agent = HybridLiteratureAgent(
        idea_path=work.idea,
        experimental_log_path=work.log,
        latex_template_path=work.template_skeleton,
        conference_guidelines_path=work.guidelines,
        output_dir=work.lit_dir,
        model_name=model,
        max_workers=cfg["literature_max_workers"],
        must_cite_path=osp.join(work.materials, "must_cite.txt"),
        must_cite_bib_path=osp.join(work.materials, "must_cite.bib"),
    )
    if allowed is None:
        # Existing one-step workspaces can rerun until they adopt the reading list.
        agent.run(outline_path=work.outline, cutoff_date=cfg["research_cutoff"])
    else:
        write_introduction(work, agent, allowed)

    # Same hand-off as the original pipeline: the filled-in template and the
    # bibliography become the writer's starting point.
    shutil.copy(osp.join(work.lit_dir, "updated_template.tex"), work.template)
    shutil.copy(osp.join(work.lit_dir, "references.bib"), osp.join(work.latex, "references.bib"))
    work.mark("literature", model=model, selection=handoff_id(work, allowed))

    pdf = compile_tex(work.template)
    report(
        t0,
        [
            osp.join(work.lit_dir, "references.bib"),
            work.citation_map,
            work.template,
            pdf or osp.join(work.latex, "template.pdf"),
        ],
    )
    print(
        "\nReview the cited papers (citation_map.json) and the Introduction/Related Work in "
        "latex_writeup/template.tex. Edits to template.tex are kept by `write`."
    )


def write(work: Workspace, *, model=None, paper_notes=False, corpus=None):
    from methods.agents.section_writing_agent import SectionWritingAgent

    from .research import check_citations, handoff_id, selection

    cfg = work.load_config()
    allowed = selection(work)
    if allowed is not None:
        if work.load_state().get("literature", {}).get("selection") != handoff_id(work, allowed):
            raise WorkspaceError("Run literature with the current selection before writing.")
        check_citations(Path(work.template).read_text(), allowed)
    require(work.citation_map, "Run `literature` first.")
    model = model or cfg["writer_model"]
    outline = work.lit_outline if osp.exists(work.lit_outline) else work.outline
    notes = _writer_paper_notes(work, corpus) if (paper_notes or cfg.get("writer_paper_notes")) else None
    backup(work, "write", [work.draft, work.draft.replace(".tex", ".pdf")])

    t0 = time.time()
    writer = SectionWritingAgent(
        outline_path=outline,
        template_path=work.template,
        idea_path=work.idea,
        experimental_log_path=work.log,
        citation_map_path=work.citation_map,
        figures_info_path=work.figures_info,
        guidelines_path=work.guidelines,
        model_name=model,
        paper_notes=notes,
    )
    if allowed is None:
        writer.run(output_path=work.draft)
    else:
        with tempfile.TemporaryDirectory(dir=work.latex) as folder:
            candidate = Path(folder) / "candidate.tex"
            writer.run(output_path=str(candidate))
            check_citations(candidate.read_text(), allowed, final=True)
            candidate.replace(work.draft)
    pdf = compile_tex(work.draft) if osp.exists(work.draft) else None
    work.mark("write", model=model, compiled=bool(pdf))
    report(t0, [work.draft, pdf or work.draft.replace(".tex", ".pdf")])
    if not pdf:
        print("   PDF did not compile; see latex_writeup/raw_draft_paper.log")


def _writer_paper_notes(work, corpus):
    """Per-paper notes for the writer (design/01 stage B; see utils/paper_notes.py)."""
    from utils import paper_notes

    outline_path = work.lit_outline if osp.exists(work.lit_outline) else work.outline
    must = osp.join(work.materials, "must_cite.txt")
    with Corpus(work.corpus_root(corpus)) as library:
        notes, missing, _ = paper_notes.build(
            json.loads(Path(work.citation_map).read_text()),
            work.library_bib(),
            json.loads(Path(outline_path).read_text()),
            Path(must).read_text() if osp.exists(must) else "",
            library,
        )
    if missing:
        raise WorkspaceError(
            f"{len(missing)} body paper(s) have full text but no claim-free summary; run "
            f"`run_steps.py summaries --workdir {work.root}` first: {', '.join(missing)}"
        )
    n_notes = sum(1 for v in notes.values() if v["notes"])
    n_none = sum(1 for v in notes.values() if not v["fulltext"])
    print(
        f">> Paper notes: {n_notes} body papers with notes, {n_none} marked 'no full text', "
        f"{len(notes) - n_notes - n_none} abstract only."
    )
    return notes
