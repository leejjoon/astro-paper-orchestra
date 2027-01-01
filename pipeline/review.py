"""Local reports that can run before and after outline generation without a model."""

import json
from pathlib import Path

from methods.claims import claim_rows
from methods.evidence import evidence_index, measurement_context
from methods.materials import inventory, render_inventory
from methods.outline import astronomy_template, review_warnings
from methods.outline_review import reviewable_sections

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


def source_inventory(work, sources, figures):
    root = Path(work.materials)
    return inventory(
        **sources,
        user_figures=figures,
        idea_name=Path(work.idea).name,
        log_name=Path(work.log).name,
        must_cite=_read(root / "must_cite.txt", optional=True),
        must_cite_bib=_read(root / "must_cite.bib", optional=True),
    )


def materials(work: Workspace):
    report = source_inventory(work, *_sources(work))
    _publish(
        work,
        "materials",
        {
            "materials.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            "materials.md": render_inventory(report),
        },
    )
    print(f"{len(report['questions'])} questions for the author.")


def _claim_report(plan, records, warnings):
    """Display supplied excerpts beside each claim, keeping manuscript markup inert."""
    lines = [
        "# Outline review",
        "",
        "Check the linked evidence and resolve questions before drafting.",
        "",
        f"## Review warnings ({len(warnings)})",
        "",
    ]

    def literal(text):
        lines.extend("    " + line for line in text.splitlines())

    for warning in warnings:
        literal(f"{warning['where']} — {warning['message']}")
    try:
        rows = list(claim_rows(plan)) if reviewable_sections(plan) else []
    except ValueError:
        rows = []
    if not rows:
        lines.extend(["", "No complete set of claim links. Review the original sources manually."])
    entries = {
        item["id"]: item for field in ("passages", "measurements", "figures") for item in records[field]
    }
    for where, text, link in rows:
        lines.extend(["", f"## {where.removeprefix('outline: ').capitalize()} · {link['kind']}", ""])
        literal(text)
        lines.append("")
        for key in link["evidence_ids"]:
            item = entries.get(key)
            if item is None:
                literal(f"{key}  Missing from current records")
            elif "caption" in item:
                literal(f"{key}  {item['name']}  {item['caption']}")
            else:
                literal(f"{key}  {item['source']} L{item['line']}")
                if "value" in item:
                    literal(
                        f"{item['quantity']}  |  {item['method']}  |  {item['value']} {item['unit']}"
                    )
                    literal(measurement_context(item))
                else:
                    literal(item["text"])
    return "\n".join(lines) + "\n"


def outline(work: Workspace):
    sources, figures = _sources(work)
    template = _read(work.input_template())
    guidelines = _read(work.guidelines, optional=True)
    raw_plan = _read(work.outline)
    records = inventory(
        **sources, user_figures=figures, idea_name=Path(work.idea).name, log_name=Path(work.log).name
    )
    astronomy = astronomy_template(template, guidelines)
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
                allow_stems=not astronomy,
                records=records if astronomy else None,
            )
        ]
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise WorkspaceError("Check the structure of outline.json.") from exc
    report = {"schemaVersion": 1, "warnings": warnings, "evidence": evidence_index(records)}
    _publish(
        work,
        "review-outline",
        {
            "outline-review.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            "outline-review.md": _claim_report(plan, records, warnings),
        },
    )
    print(f"{len(warnings)} warnings. Verify source associations and scientific claims manually.")
    for warning in warnings:
        print(f"  {warning['where']} — {warning['message']}")
