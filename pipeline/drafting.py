"""Initialize, outline, research and write a manuscript."""

import datetime
import json
import os
import os.path as osp
import shutil
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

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


def compile_tex(tex_path: str, *, draft=False) -> str | None:
    if draft:
        from .tex_build import build_draft

        return build_draft(tex_path)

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


def literature(work: Workspace, *, model=None, claims=None, no_compile=False):
    from methods.agents.literature_review_agent import HybridLiteratureAgent

    from .research import handoff_id, passage_file, selection, write_introduction

    cfg = work.load_config()
    require(work.outline, "Run `outline` first.")
    allowed = selection(work)
    grounded = passage_file(work).exists()
    if claims and not grounded:
        raise WorkspaceError("Supply raw_materials/literature_passages.json before rendering claims.")
    if grounded and allowed is None:
        raise WorkspaceError("Run research and review the reading list before using passages.")
    if allowed is None and not osp.exists(work.citation_map):
        raise WorkspaceError("Run research and review the reading list before literature.")
    model = model or cfg["writer_model"]
    if claims:
        model = "saved claims"
    selection_id = handoff_id(work, allowed)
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
        if not write_introduction(work, agent, allowed, claims):
            work.mark("literature", model=model, selection=None)
            return
        if grounded and handoff_id(work, selection(work)) != selection_id:
            raise WorkspaceError("Evidence changed during drafting. Rerun literature.")

    # Same hand-off as the original pipeline: the filled-in template and the
    # bibliography become the writer's starting point.
    shutil.copy(osp.join(work.lit_dir, "updated_template.tex"), work.template)
    shutil.copy(osp.join(work.lit_dir, "references.bib"), osp.join(work.latex, "references.bib"))
    work.mark(
        "literature", model=model, selection=selection_id,
        opening=opening_id(work) if grounded else None,
    )

    outputs = [osp.join(work.lit_dir, "references.bib"), work.citation_map, work.template]
    if grounded:
        outputs.extend(osp.join(work.lit_dir, "literature_claims." + ext) for ext in ("md", "json"))
    if not no_compile:
        outputs.append(compile_tex(work.template) or osp.join(work.latex, "template.pdf"))
    report(t0, outputs)
    if grounded:
        print(
            "Review literature_claims.md before writing. To revise the opening, edit "
            "literature_draft.json and rerun literature with --claims."
        )
    else:
        print(
            "\nReview the cited papers (citation_map.json) and the Introduction/Related Work in "
            "latex_writeup/template.tex. Edits to template.tex are kept by `write`."
        )


def opening_id(work):
    """Bind the writer's input to the same proposed sentences and evidence report."""
    import hashlib

    digest = hashlib.sha256()
    for name in ("literature_draft.json", "literature_claims.json", "updated_template.tex"):
        path = Path(work.lit_dir) / name
        require(path, "Rerun literature to rebuild the opening.")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def check_opening(work, path):
    """Keep the verified opening intact when the body writer fills other sections."""
    from methods.literature_claims import reviewed_sections

    original = Path(work.lit_dir) / "updated_template.tex"
    require(original, "Rerun literature to rebuild the opening.")
    try:
        expected = reviewed_sections(original.read_text())
        actual = reviewed_sections(Path(path).read_text())
    except ValueError as exc:
        raise WorkspaceError(f"Cannot verify the literature sections. {exc}") from exc
    changed = [name for name in expected if actual[name] != expected[name]]
    if changed:
        raise WorkspaceError(
            f"Opening changed in {', '.join(changed)}. "
            "Update literature_draft.json and rerun literature with --claims."
        )


class LiteratureBinding(NamedTuple):
    selection: str | None
    opening: str | None


def check_manuscript(work, path, *, bib_dir=None, expected=None):
    """Bind a draft to the reviewed selection, opening and its own build directory."""
    from citations.bibliography import bib_identities, changed_references

    from .research import check_citations, handoff_id, passage_file, selection

    allowed = selection(work)
    state = work.load_state().get("literature", {})
    binding = LiteratureBinding(state.get("selection"), state.get("opening"))
    final = expected is not None
    if final and binding != expected:
        raise WorkspaceError("Evidence changed during generation. Rerun literature.")
    if allowed is None:
        # Legacy writers have a citation map but no policy or reviewed selection.
        if not final or not bib_dir:
            return binding
        allowed = json.loads(Path(work.citation_map).read_text())
        used = check_citations(Path(path).read_text(), allowed)
    else:
        if not binding.selection or binding.selection != handoff_id(work, allowed):
            raise WorkspaceError("Run literature with the current selection before writing or refining.")
        if passage_file(work).exists():
            if binding.opening != opening_id(work):
                raise WorkspaceError("The claims or review changed. Rerun literature with --claims.")
            check_opening(work, path)
        used = check_citations(Path(path).read_text(), allowed, final=final)
    if not used:
        return binding
    bib = (Path(bib_dir) if bib_dir else Path(path).parent) / "references.bib"
    require(bib, "Restore references.bib for " + ", ".join(sorted(used)) + ".")
    actual = bib_identities(bib.read_text())
    changed = changed_references(used, actual, bib_identities(work.library_bib()))
    if changed:
        raise WorkspaceError(
            f"Restore the approved entries in {bib} for "
            + ", ".join(sorted(changed)) + "."
        )
    return binding


def write(work: Workspace, *, model=None, paper_notes=False, corpus=None, from_outline=False):
    from . import draft_review, manuscript

    cfg = work.load_config()
    binding = check_manuscript(work, work.template)
    require(work.citation_map, "Run `literature` first.")
    require(work.outline, "Run `outline` first.")
    template = Path(work.template).read_text()
    plan, records = manuscript.writer_inputs(work, template)
    if from_outline:
        if model or paper_notes or corpus:
            raise WorkspaceError("Use --from-outline without model or paper-note options.")
        model = "linked author records"
    else:
        model = model or cfg["writer_model"]
    t0 = time.time()
    with tempfile.TemporaryDirectory(dir=work.latex) as folder:
        candidate = Path(folder) / "candidate.tex"
        if from_outline:
            candidate.write_text(manuscript.assemble(template, plan, records))
        else:
            from methods.agents.section_writing_agent import SectionWritingAgent

            manuscript.check_writer_figures(work)
            notes = None
            if paper_notes or cfg.get("writer_paper_notes"):
                notes = _writer_paper_notes(work, corpus)
            writer = SectionWritingAgent(
                outline_path=work.lit_outline if osp.exists(work.lit_outline) else work.outline,
                template_path=work.template,
                idea_path=work.idea,
                experimental_log_path=work.log,
                citation_map_path=work.citation_map,
                figures_info_path=work.figures_info,
                guidelines_path=work.guidelines,
                model_name=model,
                paper_notes=notes,
            )
            writer.run(output_path=str(candidate))
        require(candidate, "The writer produced no draft.")
        try:
            check_manuscript(work, candidate, bib_dir=work.latex, expected=binding)
            if Path(work.template).read_text() != template:
                raise WorkspaceError("Template changed during writing. Check the edits and rerun write.")
            draft = candidate.read_text()
            manuscript.protect_template(template, draft)
            manuscript.check_floats(work, draft)
        except WorkspaceError:
            work.backup("rejected_write", [str(candidate)])
            raise
        backup(work, "write", [work.draft, work.draft.replace(".tex", ".pdf")])
        candidate.replace(work.draft)
    previous = work.last_round_number()
    work.mark("write", model=model, compiled=False, previous_round=previous)
    pdf = compile_tex(work.draft, draft=True)
    if pdf:
        work.mark("write", model=model, compiled=True, previous_round=previous)
    report(t0, [work.draft, pdf or work.draft.replace(".tex", ".pdf")])
    draft_review.review(work, tex=work.draft)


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
