"""Compare draft quantities with the supplied materials for author review.

Keep signs, bounds, symmetric errors and explicit method labels together.
Skip small bare integers and numbers inside citation and formatting commands.
"""

import json
import os
import re
from dataclasses import replace
from decimal import Decimal
from itertools import chain
from typing import Dict, Iterable, List, Set

from utils.latex import CITATION, document_body
from utils.physical import Observation, SourceIndex

_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:[eE]([-+]?\d+))?(?![\d_])")
# Match only a reciprocal second. In particular, ms⁻¹ is not m s⁻¹.
_VELOCITY_UNIT = (
    r"(?P<length>[ck]?m)"
    r"(?:\s*/\s*s|(?:\s+|\s*·\s*)s(?:⁻¹|\^?[−-]1))(?![\w^⁻])"
)
_VELOCITY = re.compile(r"(?<=\d)\s*" + _VELOCITY_UNIT)
_OTHER_UNIT = r"(?:(?i:ppm|percent)|[muµμ]?Jy|ms|s|[ck]?m|K|mag|dex|days?)(?![\w/^⁻²³])|%"
_UNIT = re.compile(rf"[^\S\r\n]*([ck]?m/s(?![\w^⁻²³])|{_OTHER_UNIT})")
_UNIT_CELL = re.compile(
    rf"(?<=\d)[ \t]*\|[ \t]*(?=(?:{_VELOCITY_UNIT}|{_OTHER_UNIT})[ \t]*(?:\||$))",
    re.MULTILINE,
)


def velocity_notation(text):
    """Use the same spelling for comparison and for pdfLaTeX output."""
    return _VELOCITY.sub(r" \g<length>/s", text)


def _normalize_signs(text):
    # Preserve explicit unary signs before discarding TeX groups and spacing.
    # Some sources use an attached en dash for minus. A spaced dash after
    # a label ("Run A – 7.3") or between numbers is a separator.
    text = text.replace("+/-", "±").replace(r"\pm", "±")
    text = re.sub(r"\\(?:leq?|lesssim)\b", "≤", text)
    text = re.sub(r"\\(?:geq?|gtrsim)\b", "≥", text)
    text = re.sub(r"–(?!\d)", " ", text).replace("–", "-")
    text = re.sub(r"(?<=\d)[ \t]+−[ \t]+(?=\d)", " - ", text)
    text = text.replace("{-}", "−").replace("{−}", "−")
    relation = r"\\(?:approx|sim|simeq|lesssim|gtrsim|leq?|geq?)"

    def math_sign(match):
        # Match paired delimiters so a closing math shift in "$A$ - 7" cannot
        # turn the separator into a sign. "$-$7" puts only the sign in math.
        body = match.group(1).strip()
        if re.fullmatch(rf"(?:{relation}\s*)?[-−]", body):
            return " −"
        return "$−" + body[1:] + "$" if body.startswith("-") else match.group()

    text = re.sub(r"(?<!\\)\$([^$\n]*)\$", math_sign, text)
    text = re.sub(r"(?<![\w$-])-\$(?=\d)", "$-", text)
    prefix = r"^|[({\[=:/|<>≤≥≈]|" + relation
    text = re.sub(rf"(?m)({prefix})[ \t]*-(?=[ \t\\~])", r"\1 −", text)
    return re.sub(r"−(?:[^\S\r\n]|\\[,!]|~)*(?=\d)", "-", text)


def _unwrap_units(text):
    # The exponent may be inside a unit group or outside it, e.g.
    # \mathrm{km\,s^{-1}}, \mathrm{s}^{-1}, or km s$^{-1}$.
    text = text.replace("−", "-")
    text = text.replace("$^{-1}$", "^-1").replace("^{-1}", "^-1")
    text = re.sub(r"\\(?:mathrm|text)\{([^{}]+)\}", r"\1", text)
    return re.sub(r"\{\\rm\s+([^{}]+)\}", r"\1", text)


def _normalize_source(text: str) -> str:
    text = text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2009", "").replace("\u202f", "")
    # 1.2 × 10⁻⁵ / 1.2×10^-5 -> 1.2e-5 ; 10⁸ -> 1e8
    # superscript exponents first: 2.4 × 10⁻⁸ -> 2.4e-8, 10⁸ -> 1e8
    sup = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"
    text = re.sub(rf"(\d(?:\.\d+)?)\s*[×x]\s*10([{sup}]+)",
                  lambda m: m.group(1) + "e" + m.group(2).translate(_SUPERSCRIPTS), text)
    text = re.sub(rf"(?<![\d.])10([{sup}]+)", lambda m: "1e" + m.group(1).translate(_SUPERSCRIPTS), text)
    text = text.translate(_SUPERSCRIPTS)
    # caret forms need the caret: 1.2 × 10^-5, 10^{8}
    text = re.sub(r"(\d(?:\.\d+)?)\s*[×x]\s*10\^\{?([-+]?\d+)\}?", r"\1e\2", text)
    text = re.sub(r"(?<![\d.])10\^\{?([-+]?\d+)\}?", r"1e\1", text)
    return text


def _normalize_tex(text: str) -> str:
    text = re.sub(r"(?<!\\)%.*", "", text)  # comments
    # drop commands whose arguments are not prose numbers
    text = re.sub(r"\\uat\{[^}]*\}\{[^}]*\}", " ", text)
    text = re.sub(r"\\(ref|eqref|label|url|href|bibliography\w*|uat|"
                  r"includegraphics|usepackage|documentclass|begin|end|hspace|vspace|setlength)"
                  r"\*?(\[[^\]]*\])*(\{[^}]*\})?", " ", text)
    text = re.sub(r"\[(width|height|scale|angle)=[^\]]*\]", " ", text)
    text = re.sub(r"(\d)\\,(\d{3})", r"\1\2", text)  # 45\,000
    text = text.replace("\\,", " ").replace("{,}", ",").replace("\\!", "").replace("~", " ")
    text = re.sub(r"\\(?:times|cdot)\s*10\^\{?([-+]?\d+)\}?", r"e\1", text)
    text = re.sub(r"(\d)\s*e(?=[-+]?\d)", r"\1e", text)
    text = re.sub(r"(?<![\d.e])10\^\{?([-+]?\d+)\}?", r"1e\1", text)
    text = text.replace("$", " ").replace("\\%", "%")
    text = re.sub(r"\\[a-zA-Z]+", " ", text)  # remaining commands (\sim, \mu, ...)
    return text


def _unit(text, end):
    match = _UNIT.match(text, end)
    unit = match.group(1) if match else ""
    if unit.lower() in ("percent", "ppm"):
        unit = "%" if unit.lower() == "percent" else "ppm"
    elif unit in ("µJy", "μJy"):
        unit = "uJy"
    elif unit == "days":
        unit = "day"
    return unit, match.end() if match else end


def _negative(text, pos):
    sign = pos - 1
    if sign < 0 or text[sign] != "-":
        return False
    # Exclude ranges and identifiers such as 12-18 and Kepler-452.
    return sign == 0 or (not text[sign - 1].isalnum() and text[sign - 1] != "-")


_LIMIT = re.compile(r"(?:([<>≤≥])|\b(upper|lower) limit(?: of| is| was)?)\s*[:=]?\s*[+-]?\s*$", re.I)
_METHOD = re.compile(r"\s+for\s+([\w -]{1,80}?)(?=[.,;]| and |$)", re.I)
_CARD = re.compile(r"\bfor\s+([\w -]{1,80}?)\s*=\s*[+-]?\s*$", re.I)
_ERROR = re.compile(r"\s*±\s*")
_GROUP_END = re.compile(r"\s*\)")
_LABEL_UNIT = re.compile(r"\s*\|?[^|]*\(([^()|]+)\)\s*\|")
_BOUND_LABEL = re.compile(r"\b(upper|lower) limit\b", re.IGNORECASE)
_TABLE_HEADER = r"Quantity & Sample & Method & Estimate & Uncertainty type & Status \\"
_ESTIMATE = re.compile(
    r"\s*For (?P<sample>[^,]+), the (?P<method>[^,]{1,160}?) estimate of (?P<quantity>[^,]{1,160}?) was "
    r"(?P<estimate>[^()]+?)\s*\((?P<convention>[^,()]+),\s*(?P<status>[^()]+)\)\.?\s*",
    re.IGNORECASE,
)


def _draft_text(text):
    return velocity_notation(_normalize_tex(_unwrap_units(_normalize_signs(text))))


def _draft_label(text):
    """Undo the writer's literal escapes before general TeX cleanup can erase them."""
    text = text.strip().replace(r"\textasciitilde{}", "~").replace(r"\textasciicircum{}", "^")
    return re.sub(r"\\([%&#_{}$])", r"\1", text).replace(r"\textbackslash{}", "\\")


def _draft_observations(text, line, original, measurement_table):
    """Only the estimate is a measurement in the writer's labeled sentences and rows."""
    if match := _ESTIMATE.fullmatch(original):
        fields = match.groupdict()
        estimate = fields.pop("estimate")
        offset = match.start("estimate")
    elif measurement_table and original.rstrip().endswith(r"\\") and len(cells := re.split(r"(?<!\\)&", original)) == 6:
        quantity, sample, method, estimate, convention, status = cells
        fields = {
            "quantity": quantity, "sample": sample, "method": method,
            "convention": convention, "status": status.rstrip().removesuffix(r"\\"),
        }
        offset = sum(len(cell) + 1 for cell in cells[:3])
    else:
        yield from _observations(text, "draft", line, original)
        return

    # The writer escapes literal carets in units like m s^-1.
    estimate = estimate.replace(r"\textasciicircum{}", "^")
    parsed = list(_observations(_draft_text(estimate), "draft", line, original))
    if len(parsed) != 1 or not parsed[0].unit:
        yield from _observations(text, "draft", line, original)
        return
    obs = parsed[0]
    labels = {key: _draft_label(value) for key, value in fields.items()}
    bound = _BOUND_LABEL.search(labels["quantity"])
    yield replace(obs, **labels, position=len(_draft_text(original[:offset])) + obs.position,
                  limit=obs.limit or (bound[1].lower() if bound else ""))


def _observations(text, source, line, original):
    cells = [cell.strip() for cell in original.strip().strip("|").split("|")]
    table = len(cells) == 4 and _NUM.fullmatch(cells[2].lstrip("+-−"))
    # A two-cell row may supply the unit in its label, e.g. | RV (km/s) | ... |.
    label = _LABEL_UNIT.match(text) if len(cells) == 2 else None
    label_unit = ""
    if label and _UNIT.fullmatch(label[1]):
        label_unit, _ = _unit(label[1], 0)
    skip = 0
    for match in _NUM.finditer(text):
        pos, literal = match.start(), match.group()
        if pos < skip:
            continue
        unit, end = _unit(text, match.end())
        error = None
        marker = _ERROR.match(text, end)
        if marker and (other := _NUM.match(text, marker.end())):
            error_unit, error_end = _unit(text, other.end())
            if not error_unit and (close := _GROUP_END.match(text, other.end())):
                error_unit, error_end = _unit(text, close.end())
            if not unit or not error_unit or unit == error_unit:
                unit = unit or error_unit
                error = Decimal(other.group().replace(",", ""))
                end = skip = error_end
        if not unit and label and pos >= label.end():
            unit = label_unit
        scope = _METHOD.match(text, end)
        method = scope[1].strip() if scope else ""
        prefix = text[max(0, pos - 180):pos]
        if card := _CARD.search(prefix):
            method = card[1].strip()
            prefix = prefix[:card.start()]
        limit = ""
        if bound := _LIMIT.search(prefix):
            limit = "upper" if (bound[1] or bound[2]).lower() in ("<", "≤", "upper") else "lower"
        quantity = ""
        if table and literal == cells[2].lstrip("+-−"):
            quantity = cells[0]
            method = cells[1]
            if bound := _BOUND_LABEL.search(cells[0]):
                limit = bound[1].lower()
        yield Observation(
            source, line, original, literal, pos, Decimal(literal.replace(",", "")),
            _negative(text, pos), unit, method, limit, error, quantity=quantity,
        )


def _log_observation(row, source, line, original):
    # Only the value and uncertainty cells are quantitative evidence. A sample
    # number or a number in a method name is not a separate observation.
    value = row["value"].replace("−", "-")
    estimate = f"{value} ± {row['uncertainty']} {row['unit']}"
    parsed = list(_observations(_normalize_source(velocity_notation(estimate)), source, line, original))
    if len(parsed) != 1 or not parsed[0].unit or parsed[0].uncertainty is None:
        return None
    bound = _BOUND_LABEL.search(row["quantity"])
    return replace(
        parsed[0], quantity=row["quantity"], method=row["method"], sample=row["sample"],
        convention=row["convention"], status=row["status"], limit=bound[1].lower() if bound else "",
    )


def observations(sources):
    """Keep raw notation, method and source coordinates alongside parsed magnitudes."""
    from methods import evidence

    for name, source in sources.items():
        extended = False
        for line, original in enumerate(source.splitlines(), 1):
            cells = evidence.table_values(original.strip())
            if not cells:
                extended = False
            elif header := evidence.table_header(cells):
                extended = header == evidence.EXTENDED_COLUMNS
            elif extended:
                if len(cells) != len(evidence.EXTENDED_COLUMNS):
                    continue
                row = dict(zip(evidence.EXTENDED_COLUMNS, cells))
                if any(evidence.invalid_fields(row)):
                    continue
                record = _log_observation(row, name, line, original)
                if record is not None:
                    yield record
                    continue
            raw = re.sub(r"^[ \t]*-[ \t]+", "", original)
            raw = _unwrap_units(_normalize_signs(raw)).replace(r"\%", "%").replace(r"\,", " ").replace("~", " ")
            raw = _UNIT_CELL.sub(" ", raw.replace("$", " "))
            text = _normalize_source(velocity_notation(raw))
            yield from _observations(text, name, line, original)


def source_values(texts: Iterable[str]) -> Set[float]:
    values = set()
    for obs in observations(dict(enumerate(texts))):
        values.add(round(float(obs.magnitude), 12))
        if obs.uncertainty is not None:
            values.add(round(float(obs.uncertainty), 12))
    return values


def check(tex: str, sources: Dict[str, str], *, detailed=False, measurements=()) -> List[Dict]:
    known = SourceIndex(chain(observations(sources), measurements))
    body, offset_lines = document_body(tex)
    findings = []
    cited_lines = set()

    def strip_citation(match):
        cited_lines.add(offset_lines + body.count("\n", 0, match.start()) + 1)
        return " " + "\n" * match.group().count("\n")

    prose = CITATION.sub(strip_citation, body)
    measurement_table = False
    for lineno, line in enumerate(prose.splitlines(), start=offset_lines + 1):
        if " ".join(line.split()) == _TABLE_HEADER:
            measurement_table = True
            continue
        if r"\end{tabular}" in line:
            measurement_table = False
        norm = _draft_text(line)
        for obs in _draft_observations(norm, lineno, line, measurement_table):
            literal, pos, negative = obs.literal, obs.position, obs.negative
            if (not obs.unit and not obs.limit and obs.uncertainty is None
                    and obs.magnitude <= 10 and obs.magnitude == obs.magnitude.to_integral_value()):
                continue
            issue = known.conflict(obs)
            if not issue:
                continue
            context = norm[max(0, pos - 60): pos + 40].strip()
            row = {"line": lineno, "number": literal, "context": re.sub(r"\s+", " ", context)}
            if detailed:
                if negative:
                    row["number"] = "-" + literal
                row["issue"] = issue
                row["review"] = issue
                if lineno in cited_lines:
                    row["review"] += ". Citation on this line. Check ownership and run citecheck"
            findings.append(row)
    return findings


# Text a language model leaves behind (prompts, notes to the user, placeholders). The Open
# Journal of Astrophysics rejects papers with "prompts in the text".
_ARTIFACTS = [
    r"\bas an ai\b", r"\blanguage model\b", r"\bhere is\b", r"\bhere's\b", r"\bas requested\b",
    r"\bI have (?:added|revised|rewritten|updated)\b", r"\bthe user\b", r"\bTODO\b", r"\bTBD\b",
    r"\bXXX\b", r"\bplaceholder\b", r"\bto be added\b", r"\[insert", r"\bcitation needed\b", r"\?\?",
    r"\bexperimental[_ ]log\b", r"\bidea\.md\b", r"\bcitation[_ ]map\b", r"\boutline\.json\b",
    r"\.json\b", r"\.py\b", r"\bopen question\b", r"\bplanned (?:paragraph|subsection)s?\b",
]


def artifact_check(tex: str) -> List[Dict]:
    """Lines of the document body that look like LLM leftovers or repository references."""
    body, offset_lines = document_body(tex)
    hits = []
    for lineno, line in enumerate(body.splitlines(), start=offset_lines + 1):
        text = re.sub(r"(?<!\\)%.*", "", line)
        for pat in _ARTIFACTS:
            m = re.search(pat, text, re.I)
            if m:
                hits.append({"line": lineno, "match": m.group(0),
                             "context": re.sub(r"\s+", " ", text[max(0, m.start() - 60): m.end() + 40]).strip()})
                break
    return hits


def figure_pdf_text(figures_dir: str, *, include=None) -> str:
    """Text inside the figure PDFs (axis labels, annotations), via pdftotext if installed.
    The writer sees the figures, so numbers it reads off them count as sourced."""
    import glob
    import shutil
    import subprocess
    if not shutil.which("pdftotext"):
        return ""
    out = []
    for path in sorted(glob.glob(os.path.join(figures_dir, "*.pdf"))):
        if include is not None and os.path.basename(path) not in include:
            continue
        r = subprocess.run(["pdftotext", "-q", path, "-"], capture_output=True, text=True)
        out.append(r.stdout)
    return "\n".join(out)


def figure_captions(figures_info_path: str, *, include=None) -> str:
    """Captions plus each figure's optional 'verification' field (values for checking only)."""
    try:
        with open(figures_info_path) as f:
            return "\n".join(
                x.get("caption", "") + "\n" + x.get("verification", "")
                for x in json.load(f) if include is None or x.get("name") in include
            )
    except (OSError, ValueError):
        return ""


def format_report(findings: List[Dict], tex_path: str, sources: Dict[str, str],
                  artifacts: List[Dict] = ()) -> str:
    """Render the same Markdown for local files and hosted artifacts."""
    lines = [
        f"# Fact check: {tex_path}",
        "",
        "Numbers checked against the following materials",
        "",
        *[f"- {name}" for name in sources],
        "",
        (
            f"**{len(findings)} {'number' if len(findings) == 1 else 'numbers'} to review.** "
            "Check missing values, signs and units. "
            "Literature values may be absent from the author's materials. Verify them against the cited paper."
        ),
        "",
        "| line | number | context | review |",
        "|---|---|---|---|",
    ]
    for f in findings:
        ctx = f["context"].replace("|", "\\|")
        lines.append(f"| {f['line']} | {f['number']} | {ctx} | {f.get('review', '')} |")
    lines += ["", f"## Possible LLM leftovers or repository references: {len(artifacts)}", "",
              "| line | match | context |", "|---|---|---|"]
    for f in artifacts:
        ctx = f["context"].replace("|", "\\|")
        lines.append(f"| {f['line']} | {f['match']} | {ctx} |")
    return "\n".join(lines) + "\n"


def write_report(findings: List[Dict], tex_path: str, sources: Dict[str, str], out_path: str,
                 artifacts: List[Dict] = ()):
    report = format_report(findings, tex_path, sources, artifacts)
    with open(out_path, "w") as fh:
        fh.write(report)
