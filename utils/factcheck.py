"""Flag missing values and conflicting signs or units in a LaTeX draft.

This is a deterministic check, not an LLM review: every number in the .tex body is
compared, by value, with every number in the sources (idea, experimental log, figure
captions, and any extra files such as JSON reports). Numbers found nowhere are
reported with their line and context, for a human to check. Small bare integers (0-10),
and numbers inside \\ref, \\cite, \\label, \\includegraphics options and similar
commands are skipped.
"""

import json
import os
import re
from typing import Dict, Iterable, List, Set, Tuple

_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:[eE]([-+]?\d+))?(?![\d_])")
# Match only a reciprocal second. In particular, ms⁻¹ is not m s⁻¹.
_VELOCITY_UNIT = (
    r"(?P<length>[ck]?m)"
    r"(?:\s*/\s*s|(?:\s+|\s*·\s*)s(?:⁻¹|\^?[−-]1))(?![\w^⁻])"
)
_VELOCITY = re.compile(r"(?<=\d)\s*" + _VELOCITY_UNIT)
_FRACTION_UNIT = r"ppm\b|percent\b|%"
_UNIT = re.compile(rf"[^\S\r\n]*([ck]?m/s(?![\w^⁻])|{_FRACTION_UNIT})", re.IGNORECASE)
# Join a Markdown value to its next cell only if the entire cell is a known unit.
_UNIT_CELL = re.compile(
    rf"(?<=\d)[ \t]*\|[ \t]*(?=(?:{_VELOCITY_UNIT}|{_FRACTION_UNIT})[ \t]*(?:\||$))",
    re.MULTILINE | re.IGNORECASE,
)
_CITATION = re.compile(r"\\(?:cite[tp]?|citealt|citealp|citeauthor|citeyear)\*?(?:\[[^\]]*\])*\{")


def velocity_notation(text):
    """Use the same spelling for comparison and for pdfLaTeX output."""
    return _VELOCITY.sub(r" \g<length>/s", text)


def _normalize_signs(text):
    # Preserve explicit unary signs before discarding TeX groups and spacing.
    # Some sources use an attached en dash for minus. A spaced dash after
    # a label ("Run A – 7.3") or between numbers is a separator.
    text = text.replace("+/-", "±")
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
    text = re.sub(r"\\(ref|eqref|cite[tp]?|citealt|citeyear|label|url|href|bibliography\w*|uat|"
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


def _numbers(text: str) -> Iterable[Tuple[float, str, int]]:
    for m in _NUM.finditer(text):
        whole, frac, exp = m.group(1), m.group(2) or "", m.group(3)
        literal = whole.replace(",", "") + frac
        try:
            value = float(literal + (f"e{exp}" if exp else ""))
        except ValueError:
            continue
        yield value, m.group(0), m.start()


def _measurement(text, pos, literal):
    match = _UNIT.match(text, pos + len(literal))
    unit = match.group(1).lower().replace("percent", "%") if match else ""
    sign = pos - 1
    if sign < 0 or text[sign] != "-":
        return False, unit
    # Exclude ranges and identifiers such as 12-18 and Kepler-452.
    return sign == 0 or (not text[sign - 1].isalnum() and text[sign - 1] != "-"), unit


def _source_index(texts):
    values = {}
    for t in texts:
        # A Markdown list marker is separate from the sign of its first value.
        raw = re.sub(r"(?m)^[ \t]*-[ \t]+", "", t)
        raw = _unwrap_units(_normalize_signs(raw)).replace(r"\%", "%").replace(r"\,", " ").replace("~", " ")
        raw = _UNIT_CELL.sub(" ", raw.replace("$", " "))
        text = _normalize_source(velocity_notation(raw))
        for v, literal, pos in _numbers(text):
            values.setdefault(round(v, 12), set()).add(_measurement(text, pos, literal))
    return values


def source_values(texts: Iterable[str]) -> Set[float]:
    return set(_source_index(texts))


def _conflict(known, negative, unit):
    if not known:
        return "Value absent from supplied materials"
    # Compare signs within the matching unit. An unrelated occurrence of
    # the same magnitude cannot supply the missing sign for this unit.
    units = {u for _, u in known if u}
    if unit and units and unit not in units:
        return "Unit differs from " + ", ".join(sorted(units))
    signs = {sign for sign, u in known if not unit or not units or u == unit}
    if negative not in signs:
        return "Sign differs from supplied materials"
    return None


def check(tex: str, sources: Dict[str, str], *, detailed=False) -> List[Dict]:
    known = _source_index(sources.values())
    body = tex.split("\\begin{document}", 1)[-1].split("\\bibliography", 1)[0]
    offset_lines = tex[: len(tex) - len(tex.split("\\begin{document}", 1)[-1])].count("\n")
    findings = []
    for lineno, line in enumerate(body.splitlines(), start=offset_lines + 1):
        norm = velocity_notation(_normalize_tex(_unwrap_units(_normalize_signs(line))))
        cited = _CITATION.search(re.sub(r"(?<!\\)%.*", "", line))
        for value, literal, pos in _numbers(norm):
            negative, unit = _measurement(norm, pos, literal)
            if not unit and value.is_integer() and 0 <= value <= 10:
                continue
            issue = _conflict(known.get(round(value, 12)), negative, unit)
            if not issue:
                continue
            context = norm[max(0, pos - 60): pos + 40].strip()
            row = {"line": lineno, "number": literal, "context": re.sub(r"\s+", " ", context)}
            if detailed:
                if negative:
                    row["number"] = "-" + literal
                row["issue"] = issue
                row["review"] = issue
                if cited:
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
    body = tex.split("\\begin{document}", 1)[-1]
    offset_lines = tex[: len(tex) - len(body)].count("\n")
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


def figure_pdf_text(figures_dir: str) -> str:
    """Text inside the figure PDFs (axis labels, annotations), via pdftotext if installed.
    The writer sees the figures, so numbers it reads off them count as sourced."""
    import glob
    import shutil
    import subprocess
    if not shutil.which("pdftotext"):
        return ""
    out = []
    for path in sorted(glob.glob(os.path.join(figures_dir, "*.pdf"))):
        r = subprocess.run(["pdftotext", "-q", path, "-"], capture_output=True, text=True)
        out.append(r.stdout)
    return "\n".join(out)


def figure_captions(figures_info_path: str) -> str:
    """Captions plus each figure's optional 'verification' field (values for checking only)."""
    try:
        with open(figures_info_path) as f:
            return "\n".join(x.get("caption", "") + "\n" + x.get("verification", "") for x in json.load(f))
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
            f"**{len(findings)} numbers to review.** Check missing values, signs and units. "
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
