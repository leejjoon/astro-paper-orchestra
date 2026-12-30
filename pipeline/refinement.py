"""Build a new review round from the selected manuscript and its own assets."""

import filecmp
import os
import os.path as osp
import shutil
import time
import uuid

from .drafting import check_manuscript
from .runner import report
from .workspace import Workspace, require


def refine(work: Workspace, *, model=None, rounds=1, from_tex=None, review_model=None):
    from methods.agents.content_refinement_agent import ContentRefinementAgent

    cfg = work.load_config()
    require(work.draft, "Run `write` first.")
    model = model or cfg["reflection_model"]

    src_tex = osp.abspath(from_tex) if from_tex else work.latest_draft()
    require(src_tex, "Input .tex for refinement not found.")

    # Match the bibliography fallback in copy_build_files before creating a round.
    base = osp.dirname(src_tex)
    bib_dir = base if osp.isfile(osp.join(base, "references.bib")) else work.latex
    binding = check_manuscript(work, src_tex, bib_dir=bib_dir)

    n = work.last_round_number() + 1
    round_dir = osp.join(work.refine_dir, f"round_{n}")
    # A partial or rejected round remains inspectable but cannot become the
    # default input to review, verification or the next refinement.
    candidate = osp.join(work.refine_dir, f"candidate_{uuid.uuid4().hex}")
    print(f" >> Refinement round {n}: input {src_tex}, staging in {candidate}")
    copy_build_files(work, base, candidate)
    input_tex = osp.join(candidate, "input_paper.tex")
    shutil.copy(src_tex, input_tex)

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
        work_dir=candidate,
        review_model_name=review_model,
        protect_opening=bool(binding.opening),
    )
    agent.run(texfile_path=input_tex)
    result = osp.join(candidate, "final_refined_paper.tex")
    require(result, "Refinement produced no manuscript.")
    check_manuscript(work, result, expected=binding)
    os.rename(candidate, round_dir)
    work.mark(f"refine_round_{n}", model=model, review_model=review_model, input=src_tex, reflections=rounds)
    report(
        t0,
        [
            osp.join(round_dir, "content_refinement_worklog.json"),
            osp.join(round_dir, "final_refined_paper.tex"),
            osp.join(round_dir, "final_refined_paper.pdf"),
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
