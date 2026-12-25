"""Local reports that can run before and after outline generation without a model."""

import json
from pathlib import Path

from methods.materials import inventory, render_inventory
from methods.outline import astronomy_template, review_warnings

from .workspace import Workspace, WorkspaceError


def _read(path, *, optional=False):
    path = Path(path)
    if optional and not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise WorkspaceError(f"Cannot read {path} as UTF-8.") from exc


def _sources(work):
    try:
        rows = json.loads(_read(work.figures_info)) if Path(work.figures_info).exists() else []
        if not isinstance(rows, list):
            raise TypeError
        figures = [
            {"name": row["name"], "caption": row.get("caption", "")}
            for row in rows
            if row.get("source") == "user"
        ]
        if not all(isinstance(v, str) for f in figures for v in f.values()):
            raise ValueError
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise WorkspaceError("Check the author figure index.") from exc
    return {"idea": _read(work.idea), "experimental_log": _read(work.log)}, figures


def _publish(work, step, files):
    paths = [Path(work.root) / name for name in files]
    work.backup(step, [str(path) for path in paths])
    for path, text in zip(paths, files.values()):
        path.write_text(text, encoding="utf-8")
        print(f"Review {path}")


def materials(work: Workspace):
    sources, figures = _sources(work)
    root = Path(work.materials)
    report = inventory(
        **sources,
        user_figures=figures,
        idea_name=Path(work.idea).name,
        log_name=Path(work.log).name,
        must_cite=_read(root / "must_cite.txt", optional=True),
        must_cite_bib=_read(root / "must_cite.bib", optional=True),
    )
    _publish(
        work,
        "materials",
        {
            "materials.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            "materials.md": render_inventory(report),
        },
    )
    print(f"{len(report['questions'])} questions for the author.")


def outline(work: Workspace):
    sources, figures = _sources(work)
    template = _read(work.input_template())
    guidelines = _read(work.guidelines, optional=True)
    raw_plan = _read(work.outline)
    try:
        plan = json.loads(raw_plan)
        if (
            not isinstance(plan, dict)
            or not isinstance(plan.get("section_plan"), list)
            or not plan["section_plan"]
        ):
            raise ValueError
        warnings = [
            {"where": where, "message": message}
            for where, message in review_warnings(
                plan,
                figures,
                template=template,
                **sources,
                log_name=Path(work.log).name,
                allow_stems=not astronomy_template(template, guidelines),
            )
        ]
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise WorkspaceError("Check the structure of outline.json.") from exc
    report = {"schemaVersion": 1, "warnings": warnings}
    _publish(
        work,
        "review-outline",
        {"outline-review.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n"},
    )
    print(f"{len(warnings)} warnings. Verify source associations and scientific claims manually.")
    for warning in warnings:
        print(f"  {warning['where']} — {warning['message']}")
