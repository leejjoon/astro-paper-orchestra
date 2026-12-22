"""Build a new review round from the selected manuscript and its own assets."""

import filecmp
import os
import os.path as osp
import shutil
import time

from .runner import report
from .workspace import Workspace, require


def refine(work: Workspace, *, model=None, rounds=1, from_tex=None, review_model=None):
    from methods.agents.content_refinement_agent import ContentRefinementAgent

    cfg = work.load_config()
    require(work.draft, "Run `write` first.")
    model = model or cfg["reflection_model"]

    previous = work.refine_rounds()
    if from_tex:
        src_tex = osp.abspath(from_tex)
    elif previous:
        src_tex = osp.join(work.refine_dir, previous[-1], "final_refined_paper.tex")
    else:
        src_tex = work.draft
    require(src_tex, "Input .tex for refinement not found.")

    n = int(previous[-1].split("_")[1]) + 1 if previous else 1
    round_dir = osp.join(work.refine_dir, f"round_{n}")
    copy_build_files(work, osp.dirname(src_tex), round_dir)
    input_tex = osp.join(round_dir, "input_paper.tex")
    shutil.copy(src_tex, input_tex)
    print(f" >> Refinement round {n}: input {src_tex}")

    t0 = time.time()
    review_model = review_model or cfg.get("review_model") or model
    if review_model == model:
        from utils import step_problems

        step_problems.warning(
            "refine: review model",
            f"the reviews use {model}, the model that rewrites the paper: it is "
            f"checking its own work. Set review_model in config.json or pass --review-model.",
        )
    print(f" >> Rewriting with {model}; reviewing with {review_model}")
    agent = ContentRefinementAgent(
        experimental_log_path=work.log,
        citation_map_path=work.citation_map,
        guidelines_path=work.guidelines,
        model_name=model,
        max_reflections=rounds,
        work_dir=round_dir,
        review_model_name=review_model,
    )
    out_pdf = agent.run(texfile_path=input_tex)
    work.mark(f"refine_round_{n}", model=model, review_model=review_model, input=src_tex, reflections=rounds)
    report(
        t0,
        [
            osp.join(round_dir, "content_refinement_worklog.json"),
            osp.join(round_dir, "final_refined_paper.tex"),
            out_pdf
            if isinstance(out_pdf, str) and out_pdf.endswith(".pdf")
            else osp.join(round_dir, "final_refined_paper.pdf"),
        ],
    )
    print(
        "\nThe worklog has reviewer scores and what changed. To refine a hand-edited "
        "version next, pass --from-tex <file>."
    )
    return osp.join(round_dir, "final_refined_paper.tex")


BUILD_EXTS = (".cls", ".sty", ".bst", ".bib", ".clo", ".bbx", ".cbx")


def _is_build_file(name: str) -> bool:
    # revtex-style classes write <job>Notes.bib on every build; it is output, not input.
    return name.endswith(BUILD_EXTS) and not name.endswith("Notes.bib")


def copy_build_files(work: Workspace, base: str, round_dir: str) -> dict:
    """Give a new refine round what its input .tex needs to build: class, style, .bst and
    .bib files and figures/, taken from the input's own folder (the previous round, or the
    folder of --from-tex), so fixes made there carry over. Anything that folder lacks comes
    from latex_writeup/, with a warning. Reports, .aux files and drafts are not copied.
    Returns {name: source folder}."""
    from utils import step_problems

    os.makedirs(round_dir)
    sources = {}
    for d in dict.fromkeys([osp.abspath(base), osp.abspath(work.latex)]):
        for name in sorted(os.listdir(d)):
            src = osp.join(d, name)
            if name in sources:
                continue
            if name == "figures" and osp.isdir(src):
                shutil.copytree(src, osp.join(round_dir, name))
            elif osp.isfile(src) and _is_build_file(name):
                shutil.copy2(src, osp.join(round_dir, name))
            else:
                continue
            sources[name] = d
            if d != osp.abspath(base):
                step_problems.warning(
                    "refine: build files", f"{name} is not in {base}; copied from latex_writeup/"
                )

    # A file fixed in latex_writeup/ after the base got its copy is probably a fix in the
    # wrong place: the round uses the base's version, so say so.
    if osp.abspath(base) != osp.abspath(work.latex):
        for name, d in sources.items():
            if d != osp.abspath(base):
                continue
            pairs = [(name, osp.join(base, name), osp.join(work.latex, name))]
            if name == "figures":
                pairs = [
                    (f"figures/{f}", osp.join(base, "figures", f), osp.join(work.latex, "figures", f))
                    for f in os.listdir(osp.join(base, "figures"))
                ]
            for label, ours, theirs in pairs:
                if (
                    osp.isfile(theirs)
                    and osp.getmtime(theirs) > osp.getmtime(ours)
                    and not filecmp.cmp(ours, theirs, shallow=False)
                ):
                    step_problems.warning(
                        "refine: build files",
                        f"latex_writeup/{label} is newer than the copy in {osp.basename(base)}/ and "
                        f"differs; the round uses {osp.basename(base)}/{label}",
                    )
    print(
        f" >> Build files for {osp.basename(round_dir)}: "
        + ", ".join(f"{k} ({osp.relpath(v, work.root)})" for k, v in sources.items())
    )
    return sources
