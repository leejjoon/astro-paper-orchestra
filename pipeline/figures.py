"""Register author figures and generate plots."""

import json
import os
import os.path as osp
import shutil
import tempfile
import time
from pathlib import Path

from .figure_sources import checked_panels, digest, register_sources, revision
from .runner import report
from .workspace import Workspace, WorkspaceError, backup, require

FIGURE_EXTS = (".pdf", ".png", ".jpg")  # what the section writer understands


def load_figures_info(work: Workspace, *, index=None) -> list:
    index = index or work.figures_info
    if osp.exists(index):
        try:
            with open(index) as f:
                rows = json.load(f)
            if not isinstance(rows, list):
                raise TypeError
            names = set()
            for row in rows:
                name = row["name"]
                if not name or Path(name).name != name or name in names:
                    raise ValueError
                names.add(name)
                if not isinstance(row.get("caption", ""), str):
                    raise TypeError
                for role, source in row.get("inputs", {}).items():
                    if role not in ("data", "script", "values") or not isinstance(
                        source["name"], str
                    ):
                        raise ValueError
                    if not isinstance(source["sha256"], str):
                        raise TypeError
            return rows
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise WorkspaceError(f"Check figure entries in {index}.") from exc
    return []


def review_inputs(work, folder, *, values_only=False):
    """Check the copies used by this draft, including any refinement round."""
    index = folder / "info.json"
    local = None
    if index.is_file() and index.resolve() != Path(work.figures_info).resolve():
        local = {f["name"]: f for f in load_figures_info(work, index=index)}
    for entry in load_figures_info(work):
        if values_only and "values" not in entry.get("inputs", {}):
            continue
        name = entry["name"]
        warnings = []
        if local is not None and revision(local.get(name, {})) != revision(entry):
            warnings.append("The draft uses a different registration. Recheck its figure inputs.")
        panels = checked_panels(work, entry, folder / name, warnings)
        yield entry, panels, warnings


def save_figures_info(work: Workspace, info: list):
    os.makedirs(work.figures, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work.figures) as folder:
        index = Path(folder, "info.json")
        index.write_text(json.dumps(info, indent=4), encoding="utf-8")
        index.replace(work.figures_info)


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
        if any(f["name"] == name for f in info):
            raise WorkspaceError(f"Generated figure conflicts with registered figure {name}.")
        shutil.copy(src, osp.join(work.figures, name))
        info.append({"name": name, "caption": res.get("caption", ""), "source": "plotting_agent"})
        new_files.append(osp.join(work.figures, name))
    save_figures_info(work, info)
    work.mark("plotting", model=model, n_figures=len(new_files))
    report(t0, [work.plot_results, work.figures_info] + new_files)


def add_figure(
    work: Workspace,
    *,
    file,
    caption,
    name=None,
    verification=None,
    data=None,
    script=None,
    values=None,
    provenance=None,
):
    work.load_config()
    require(file, "Figure file not found.")
    ext = osp.splitext(file)[1].lower()
    if ext not in FIGURE_EXTS:
        raise WorkspaceError(f"Unsupported figure type {ext}; use one of {FIGURE_EXTS}")
    name = name or osp.basename(file)
    if Path(name).name != name or "\\" in name or Path(name).suffix.lower() != ext:
        raise WorkspaceError("Use a plain figure filename matching the input file type.")
    target = Path(work.figures, name)
    if target.is_symlink() or target.is_dir() or not Path(file).is_file():
        raise WorkspaceError("Expected a regular figure file.")
    info = load_figures_info(work)
    old = next((f for f in info if f["name"] == name), None)
    image = Path(file).read_bytes()
    entry = {"name": name, "caption": caption, "source": "user", "sha256": digest(image)}
    inputs = register_sources(work, values=values, data=data, script=script)
    if inputs:
        entry["inputs"] = inputs
    if provenance:
        entry["provenance"] = provenance
    if verification:
        entry["verification"] = verification  # read by factcheck only, never by the writer
    entry["revision"] = revision(entry)
    if old:
        if old.get("revision") == revision(old) == entry["revision"]:
            if target.is_file() and target.read_bytes() == image:
                print(f"Unchanged figures/{name}.")
                return
            entry = old
        elif old.get("revision") or target.exists():
            changes = [
                key
                for key in ("caption", "provenance", "verification")
                if old.get(key) != entry.get(key)
            ]
            if old.get("sha256") != entry["sha256"]:
                changes.append("image")
            changes.extend(
                role
                for role in ("data", "script", "values")
                if old.get("inputs", {}).get(role) != inputs.get(role)
            )
            entry["replaces"] = {
                "revision": old.get("revision", revision(old)),
                "caption": old.get("caption", ""),
                "changed": changes,
            }
        info[info.index(old)] = entry
    else:
        info.append(entry)
    if target.exists() or old:
        work.backup("add-figure", [str(target), work.figures_info])
    with tempfile.TemporaryDirectory(dir=work.figures) as folder:
        staged = Path(folder, name)
        staged.write_bytes(image)
        previous = Path(folder, "previous")
        if target.exists():
            target.replace(previous)
        try:
            staged.replace(target)
            save_figures_info(work, info)
        except BaseException:
            if previous.exists():
                previous.replace(target)
            else:
                target.unlink(missing_ok=True)
            raise
    print(f"Added figures/{name}. Registered figures:")
    for f in info:
        print(f"   [{f.get('source', '?')}] {f['name']}: {f.get('caption', '')[:80]}")


def remove_figure(work: Workspace, *, name):
    info = load_figures_info(work)
    kept = [f for f in info if f["name"] != name]
    if len(kept) == len(info):
        raise WorkspaceError(f"No registered figure named {name}")
    save_figures_info(work, kept)
    print(f"Unregistered {name} (file left in figures/).")
