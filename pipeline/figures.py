"""Register author figures and generate plots."""

import json
import os
import os.path as osp
import shutil
import time

from .runner import report
from .workspace import Workspace, WorkspaceError, backup, require

FIGURE_EXTS = (".pdf", ".png", ".jpg")  # what the section writer understands


def load_figures_info(work: Workspace) -> list:
    if osp.exists(work.figures_info):
        with open(work.figures_info) as f:
            return json.load(f)
    return []


def save_figures_info(work: Workspace, info: list):
    os.makedirs(work.figures, exist_ok=True)
    with open(work.figures_info, "w") as f:
        json.dump(info, f, indent=4)


def plotting(work: Workspace, *, model=None, image_model=None):
    from methods.agents.plotting_agent import PlottingAgent

    cfg = work.load_config()
    require(work.outline, "Run `outline` first.")
    model = model or cfg["plotting_model"]
    backup(work, "plotting", [work.plot_dir])

    t0 = time.time()
    results = PlottingAgent(
        model_name=model,
        image_model_name=image_model or cfg["image_model"],
        max_critic_rounds=cfg["plotting_max_critic_rounds"],
    ).run(
        outline_json_path=work.outline,
        raw_materials_dir=work.materials,
        output_filepath=work.plot_results,
    )

    # Register generated figures (replacing earlier generated ones, keeping user figures).
    info = [f for f in load_figures_info(work) if f.get("source") != "plotting_agent"]
    new_files = []
    for res in results or []:
        if "image_path" not in res:
            continue
        src = osp.join(work.plot_dir, res["image_path"])
        if not osp.exists(src):
            continue
        name = osp.basename(src)
        shutil.copy(src, osp.join(work.figures, name))
        info.append({"name": name, "caption": res.get("caption", ""), "source": "plotting_agent"})
        new_files.append(osp.join(work.figures, name))
    save_figures_info(work, info)
    work.mark("plotting", model=model, n_figures=len(new_files))
    report(t0, [work.plot_results, work.figures_info] + new_files)


def add_figure(work: Workspace, *, file, caption, name=None, verification=None):
    work.load_config()
    require(file, "Figure file not found.")
    ext = osp.splitext(file)[1].lower()
    if ext not in FIGURE_EXTS:
        raise WorkspaceError(f"Unsupported figure type {ext}; use one of {FIGURE_EXTS}")
    name = name or osp.basename(file)
    shutil.copy(file, osp.join(work.figures, name))
    info = [f for f in load_figures_info(work) if f["name"] != name]
    entry = {"name": name, "caption": caption, "source": "user"}
    if verification:
        entry["verification"] = verification  # read by factcheck only, never by the writer
    info.append(entry)
    save_figures_info(work, info)
    print(f"Added figures/{name}. Registered figures:")
    for f in info:
        print(f"   [{f.get('source', '?')}] {f['name']}: {f['caption'][:80]}")


def remove_figure(work: Workspace, *, name):
    info = load_figures_info(work)
    kept = [f for f in info if f["name"] != name]
    if len(kept) == len(info):
        raise WorkspaceError(f"No registered figure named {name}")
    save_figures_info(work, kept)
    print(f"Unregistered {name} (file left in figures/).")
