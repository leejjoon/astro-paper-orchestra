"""Assemble a review copy from linked author records without generating new claims."""

import re
from itertools import islice
from pathlib import Path

from methods.claims import claim_rows
from methods.evidence import METADATA, MISSING
from methods.literature_claims import ESCAPE
from methods.materials import TODO
from methods.outline import review_warnings
from methods.outline_review import DISCOVERY, reviewable_sections
from utils import step_problems
from utils.latex import document_body

from .figure_review import CAPTION, LABEL, inspect_tex, references
from .figures import review_inputs
from .research import read_json
from .review import _sources, source_inventory
from .workspace import WorkspaceError

HEADING = re.compile(r"\\section\*?\s*(?:\[[^]]*\]\s*)?\{([^{}]*)\}")
SLOT = re.compile(r"(?m)^[ \t]*% ORCHESTRA[ \t]*$")
TABLE = re.compile(r"\\begin\{(table\*?)\}(.*?)\\end\{\1\}", re.DOTALL)
PLAIN = {**ESCAPE, ord("\\"): r"\textbackslash{}"}


def plain(text):
    return text.replace("−", "-").translate(PLAIN)


def sections(text):
    body, _ = document_body(text)
    headings = list(HEADING.finditer(body))
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        yield heading[1].strip().casefold(), body[heading.start() : end].strip()


def protect_template(template, draft):
    """Protect author-edited openings even without a passage-based literature run."""
    begin = r"\begin{document}"
    if begin in template and (
        begin not in draft
        or r"\end{document}" not in draft
        or template.split(begin)[0].strip() != draft.split(begin)[0].strip()
    ):
        raise WorkspaceError("Restore the chosen template preamble in the writer output.")
    bibliography = re.compile(r"(?m)^[ \t]*\\(bibliography(?:style)?)\s*\{([^{}]*)\}")
    if bibliography.findall(template) != bibliography.findall(draft):
        raise WorkspaceError("Restore the chosen bibliography and style in the writer output.")
    for title in ("introduction", "related work"):
        before = [s for key, s in sections(template) if key == title]
        after = [s for key, s in sections(draft) if key == title]
        if before and before != after:
            raise WorkspaceError(f"Opening changed in {title.title()}. Restore the author text.")


def estimate_tex(row):
    """Typeset the supplied precision and exponent without numeric conversion."""

    def number(value):
        return re.sub(r"[eE]([+-]?\d+)$", r"\\times 10^{\1}", plain(value))

    value = number(row["value"])
    if "uncertainty" in row:
        value += r" \pm " + number(row["uncertainty"])
    return f"${value}$ " + plain(row["unit"])


def measurement_table(rows, index):
    label = f"tab:measurements-{index}"
    lines = []
    for row in rows:
        if "sample" in row:
            lines.append(
                f"For {plain(row['sample'])}, the {plain(row['method'])} estimate of "
                f"{plain(row['quantity'])} was {estimate_tex(row)} "
                f"({plain(row['convention'])}, {plain(row['status'])})."
            )
    lines += [
        rf"Table~\ref{{{label}}} lists the measurements and their status.",
        r"\begin{table}[p]",
        r"\centering",
        r"\small",
        r"\caption{Measurements from the observing log.}\label{" + label + "}",
        r"\begin{tabular}{llllll}",
        r"\hline",
        r"Quantity & Sample & Method & Estimate & Uncertainty type & Status \\",
        r"\hline",
    ]
    for row in rows:
        fields = [
            plain(row.get(k, "")) for k in ("quantity", "sample", "method", "convention", "status")
        ]
        fields.insert(3, estimate_tex(row))
        lines.extend(["% " + row["id"], " & ".join(fields) + r" \\"])
    return lines + [r"\hline", r"\end{tabular}", r"\end{table}"]


def figure(item):
    name = item["name"]
    if not re.fullmatch(r"[\w.-]+", name) or not item["caption"].strip():
        raise WorkspaceError(f"Check filename and caption for {name} before writing.")
    label = "fig:" + Path(name).stem
    return [
        "% " + item["id"],
        rf"See Figure~\ref{{{label}}}.",
        r"\begin{figure}",
        r"\centering",
        rf"\includegraphics[width=\linewidth]{{figures/{name}}}",
        r"\caption{" + item["caption"] + "}",
        rf"\label{{{label}}}",
        r"\end{figure}",
    ]


def section_evidence(claims, entries, used):
    lines, rows, plots = [], [], []
    for where, text, link in claims:
        ids = link["evidence_ids"]
        if link["kind"] != "source" or any(key not in entries for key in ids):
            step_problems.warning(
                where, "Withheld question, calculation or stale link. Review outline.json."
            )
            continue
        for key in ids:
            if key in used:
                continue
            item = entries[key]
            if "value" in item:
                if item.get("status", "").casefold() != "superseded":
                    rows.append(item)
            elif "caption" in item:
                plots.append(item)
            else:
                passage = item["text"]
                if any(entries[k].get("passageId") == key for k in ids):
                    continue
                field = METADATA.fullmatch(passage)
                if (
                    text != passage
                    or passage.startswith("|")
                    or TODO.search(passage)
                    or passage.endswith("?")
                    or (field and MISSING.fullmatch(field[2]))
                ):
                    step_problems.warning(where, f"Withheld prose. Check wording against {key}.")
                    continue
                lines.extend(
                    ["% " + key, plain(passage) + ("" if passage.endswith((".", "!")) else ".")]
                )
            used.add(key)
    return lines, rows, plots


def assemble(template, plan, records):
    """Use the outline for placement only. Prose and values come from the current records."""
    entries = {
        r["id"]: r for field in ("passages", "measurements", "figures") for r in records[field]
    }
    if not reviewable_sections(plan):
        raise WorkspaceError("Check the sections and bullets in outline.json.")
    try:
        links = iter(list(claim_rows(plan)))
    except ValueError as exc:
        raise WorkspaceError(f"Review claim links in outline.json. {exc}") from exc
    slots = list(SLOT.finditer(template))
    titles = [s["section_title"].strip().casefold() for s in plan["section_plan"]]
    actual = []
    for slot in slots:
        if r"\end{document}" in template[: slot.start()]:
            raise WorkspaceError("Place % ORCHESTRA lines inside the document.")
        headings = list(sections(template[: slot.start()]))
        actual.append(headings[-1][0] if headings else None)
    if (
        actual != titles
        or len(set(titles)) != len(titles)
        or {"introduction", "related work"} & set(titles)
    ):
        raise WorkspaceError(
            "Place one % ORCHESTRA line in each planned body section in outline order."
        )

    output, offset, used = [], 0, set()
    for index, (slot, section) in enumerate(zip(slots, plan["section_plan"]), 1):
        output.append(template[offset : slot.start()])
        offset = slot.end()
        count = sum(len(sub["content_bullets"]) for sub in section["subsections"])
        lines, rows, plots = section_evidence(islice(links, count), entries, used)
        if rows:
            lines.extend(measurement_table(rows, index))
        for item in plots:
            lines.extend(figure(item))
        if not lines:
            step_problems.warning("write", f"No usable evidence for {section['section_title']}.")
        output.append("\n".join(lines))
    output.append(template[offset:])
    for row in records["measurements"]:
        if row["id"] not in used and row.get("status", "").casefold() != "superseded":
            step_problems.warning(
                "write", f"Check omitted measurement {row['id']} on log line {row['line']}."
            )
    return "".join(output)


def writer_inputs(work, template):
    sources, figures = _sources(work)
    records = source_inventory(work, sources, figures)
    for question in records["questions"]:
        step_problems.warning("materials", question)
    try:
        plan = read_json(work.outline)
        warnings = list(
            review_warnings(
                plan,
                figures,
                template=template,
                **sources,
                log_name=Path(work.log).name,
                records=records,
            )
        )
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise WorkspaceError("Check the structure of outline.json.") from exc
    for where, message in warnings:
        step_problems.warning(where, message)
    return plan, records


def check_writer_figures(work):
    """Do not send missing, uncaptioned or stale images to a model."""
    for entry, _, warnings in review_inputs(work, Path(work.figures)):
        if not entry.get("caption", "").strip():
            warnings.append("Supply a caption with add-figure or remove the plot.")
        if warnings:
            raise WorkspaceError(f"Check {entry['name']} before writing. " + " ".join(warnings))


def check_floats(work, draft):
    issues, items = [], {}
    for entry, panels, warnings in review_inputs(work, Path(work.figures)):
        items[entry["name"]] = {
            "caption": entry.get("caption", ""),
            "panels": panels,
            "issues": warnings,
            "placements": [],
            "references": [],
        }
    inspect_tex(draft, items, issues)
    for name, item in items.items():
        if item["placements"] and item["issues"]:
            issues.extend(f"{name}: {message}" for message in item["issues"])
        elif not item["placements"]:
            step_problems.warning("write: figures", f"No placement for {name}.")
        for ref in item["references"]:
            for warning in ref["issues"]:
                step_problems.warning("write: figures", f"{name} L{ref['line']}. {warning}")
    body, _ = document_body(draft)
    refs = {label for label, _ in references(body)}
    for table in TABLE.finditer(body):
        label = LABEL.search(table[2])
        caption = CAPTION.search(table[2])
        if not (label and caption and label.start() > caption.start() and label[1] in refs):
            issues.append(
                "Give each table a caption followed by a label and reference it in the text."
            )
    if issues:
        raise WorkspaceError("Check draft references. " + " ".join(issues))
    if DISCOVERY.search(body):
        step_problems.warning(
            "write: interpretation", "Verify the discovery claim against the observations."
        )
