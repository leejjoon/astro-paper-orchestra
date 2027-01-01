"""Review literal figure placements and references without compiling or running author code."""

import json
import re
from collections import Counter
from pathlib import Path

from methods.outline import figure_warnings
from utils.factcheck import check
from utils.latex import document_body

from .figure_sources import panel_observations, panel_text
from .figures import review_inputs
from .workspace import WorkspaceError, require

FLOAT = re.compile(r"\\begin\{(figure\*?)\}(.*?)\\end\{\1\}", re.DOTALL)
GRAPHIC = re.compile(r"\\(?:includegraphics\*?|plotone)\s*(?:\[[^]]*\]\s*)?\{([^{}]+)\}")
LABEL = re.compile(r"\\label\s*\{([^{}]+)\}")
CAPTION = re.compile(r"\\caption\s*(?:\[[^]]*\]\s*)?\{")
REFERENCE = re.compile(r"\\(?:ref|autoref|[cC]ref)\*?\s*\{([^{}]+)\}(?:[~ ]*\(([a-z])\))?")


def caption_of(block):
    r"""Read one balanced caption, including groups such as \textit{...}."""
    start = CAPTION.search(block)
    if start:
        depth = 1
        for token in re.finditer(r"\\.|[{}]", block[start.end() :]):
            if token.group() == "{":
                depth += 1
            elif token.group() == "}":
                depth -= 1
                if not depth:
                    text = block[start.end() : start.end() + token.start()]
                    return " ".join(LABEL.sub("", text).split())
    return ""


def check_reference(item, line, prose, panel, ambiguous):
    """A number can agree with plotted data without verifying a visual interpretation."""
    ref = {
        "line": line,
        "text": prose,
        "panel": panel,
        "issues": [],
        "review": "Inspect the image and interpretation.",
    }
    item["references"].append(ref)
    panels = item["panels"]
    if panel and panel not in panels:
        ref["issues"].append(f"No verified data for panel ({panel}).")
    if ambiguous:
        ref["issues"].append("Multiple references on one line. Check attribution manually.")
        return
    if not panel and len(panels) == 1:
        panel = next(iter(panels))
    data = panels.get(panel)
    if data:
        for term in re.findall(
            r"\b(standard error|standard deviation|confidence interval)s?\b", prose, re.IGNORECASE
        ):
            if term.casefold() != data["convention"].casefold().removesuffix("s"):
                ref["issues"].append(f"Check uncertainty convention against {data['convention']}.")
    if not check(prose, {}):
        phrase = REFERENCE.sub("", prose)
        phrase = re.sub(r"^(?:figure|fig\.?)?[\s~:,.–-]*", "", phrase, flags=re.IGNORECASE)
        if phrase and phrase.casefold() in item["caption"].casefold():
            ref["review"] = "Wording occurs in the registered caption."
        return
    ref["review"] = "Check numerical claim against plotted values."
    if not data:
        ref["issues"].append("Numerical claim needs values for a specific panel.")
        return
    ref["checkedPanel"] = panel
    ref["review"] = f"Compared numbers with panel ({panel})."
    failures = check(prose, {}, detailed=True, measurements=panel_observations(data, panel))
    for failure in failures:
        ref["issues"].append(f"{failure['number']} — {failure['issue']}.")


def references(text):
    """Cleveref accepts several labels in a single reference command."""
    for match in REFERENCE.finditer(text):
        labels = match[1].split(",") if match[0].startswith((r"\cref", r"\Cref")) else [match[1]]
        for label in labels:
            yield label.strip(), match[2]


def caption_matches(caption, registered):
    """Permit TeX escaping of literal punctuation in plain-text plot captions."""
    expected = " ".join(registered.split())
    return bool(caption) and (
        caption == expected or re.sub(r"\\([%&#_$])", r"\1", caption) == expected
    )


def inspect_tex(text, items, issues):
    body, offset = document_body(text)
    counts = Counter(LABEL.findall(body))
    by_label = {}
    ranges = []
    for block in FLOAT.finditer(body):
        ranges.append(block.span())
        start = offset + body.count("\n", 0, block.start()) + 1
        labels = LABEL.findall(block[2])
        first_label = LABEL.search(block[2])
        caption_start = CAPTION.search(block[2])
        if first_label and caption_start and first_label.start() < caption_start.start():
            issues.append(f"L{start} place the figure label after the caption to bind its counter.")
        caption = caption_of(block[2])
        paths = GRAPHIC.findall(block[2])
        if not paths:
            issues.append(f"L{start} has no recognized graphic in the figure.")
        for path in paths:
            name = path.removeprefix("./").removeprefix("figures/")
            if name not in items:
                issues.append(f"L{start} uses unregistered graphic {path}.")
                continue
            item = items[name]
            item["placements"].append({"line": start, "caption": caption, "labels": labels})
            if path.removeprefix("./") != "figures/" + name:
                item["issues"].append(f"L{start} check the graphics path for {path}.")
            if not caption_matches(caption, item["caption"]):
                item["issues"].append(f"L{start} caption missing or different from registration.")
            if not labels:
                item["issues"].append(f"L{start} missing figure label.")
            for label in labels:
                if counts[label] != 1:
                    issues.append(f"L{start} duplicate label {label}.")
                else:
                    by_label.setdefault(label, []).append(item)

    for graphic in GRAPHIC.finditer(body):
        if not any(start <= graphic.start() < end for start, end in ranges):
            issues.append(f"Check graphic outside a figure environment ({graphic[1]}).")
    for line, prose in enumerate(body.splitlines(), offset + 1):
        refs = list(references(prose))
        for label, panel in refs:
            targets = by_label.get(label, [])
            if not targets and (label.lower().startswith("fig") or label not in counts):
                issues.append(f"L{line} unresolved reference {label}.")
            for item in targets:
                check_reference(
                    item, line, prose.strip(), panel, len(refs) > 1 or len(targets) > 1
                )
    for item in items.values():
        if not item["placements"]:
            item["issues"].append("No placement found in the draft.")
        if not item["references"]:
            item["issues"].append("No manuscript reference found.")


def render(report):
    lines = [
        "# Figure review",
        "",
        "Caption checks compare registered and draft wording. Panel checks use supplied values.",
        "Inspect the image for appearance, trends and any interpretation of the plotted marks.",
        "",
    ]
    for issue in report["issues"]:
        lines.append("    " + issue)
    for name, item in report["figures"].items():
        lines.extend(["", "## " + name, "", "    Registered caption  " + item["caption"]])
        if "revision" in item:
            lines.append("    Revision  " + item["revision"])
        if "provenance" in item:
            lines.append("    Provenance  " + item["provenance"])
        for role, source in item.get("inputs", {}).items():
            lines.append(f"    {role}  {source['name']}  figure_sources/{source['sha256']}")
        if old := item.get("replaces"):
            lines.append("    Replaced revision  " + old["revision"])
            lines.append("    Previous caption  " + old["caption"])
            lines.append("    Changed  " + ", ".join(old["changed"]))
            lines.append(
                "    Recheck the caption and cited lines below. Repeat factcheck and review-draft."
            )
        for placement in item["placements"]:
            labels = ", ".join(placement["labels"])
            lines.append(f"    L{placement['line']}  {labels}  {placement['caption']}")
        for panel, data in item["panels"].items():
            lines.append(f"    Panel ({panel})  {data['convention']}")
            lines.extend("        " + row for row in panel_text(data).splitlines())
        for issue in item["issues"]:
            lines.append("    REVIEW  " + issue)
        for ref in item["references"]:
            lines.append(f"    L{ref['line']}  {ref['text']}")
            lines.append("        " + ref["review"])
            for issue in ref["issues"]:
                lines.append("        REVIEW  " + issue)
    return "\n".join(lines) + "\n"


def review(work, *, tex=None):
    work.load_config()
    draft = Path(tex or work.latest_draft())
    if tex:
        require(str(draft), "Provide an existing TeX draft.")
    folder = draft.parent / "figures" if draft.is_file() else Path(work.figures)
    issues, items = [], {}
    for entry, panels, warnings in review_inputs(work, folder):
        name = entry["name"]
        item = {k: v for k, v in entry.items() if k != "verification"}
        item.setdefault("caption", "")
        items[name] = dict(item, issues=warnings, panels=panels, references=[], placements=[])
        if not panels:
            warnings.append("No verified panel values. Confirm numerical claims from source data.")
        for label, panel in panels.items():
            caption = item["caption"]
            if len(panels) > 1 and f"({label})" not in caption:
                warnings.append(f"Caption needs panel ({label}).")
            if not re.search(r"(?<!\w)" + re.escape(panel["unit"]) + r"(?![\w/])", caption):
                warnings.append(
                    f"Check the caption unit for panel ({label}) against {panel['unit']}."
                )
            if panel["convention"].casefold() not in caption.casefold():
                warnings.append(f"Check the caption for {panel['convention']} in panel ({label}).")
    if not items:
        issues.append("No registered figures.")
    if Path(work.outline).is_file():
        try:
            outline = json.loads(Path(work.outline).read_text())
        except ValueError as exc:
            raise WorkspaceError("Check the structure of outline.json.") from exc
        users = [x for x in items.values() if x.get("source") == "user"]
        issues.extend(message for _, message in figure_warnings(outline, users))
    if draft.is_file():
        inspect_tex(draft.read_text(), items, issues)
    else:
        issues.append("No draft yet. Placement and references remain unchecked.")
    report = {
        "schemaVersion": 1,
        "draft": str(draft) if draft.is_file() else None,
        "issues": issues,
        "figures": items,
    }
    md, js = (Path(work.root, "figure-review." + ext) for ext in ("md", "json"))
    work.backup("review-figures", [str(md), str(js)])
    md.write_text(render(report), encoding="utf-8")
    js.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Review {md} and {js}")
