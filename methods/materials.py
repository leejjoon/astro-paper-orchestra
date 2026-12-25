"""Offline, source-linked inventory of manuscript inputs. No inference or file access."""

import re
from decimal import Decimal, InvalidOperation

from utils.factcheck import _normalize_source

# Retain signs and small measurements. Values such as inventory IDs, equation
# numbers, list markers and figure filenames should not satisfy a measurement.
FILE = re.compile(r"(?<![\w.-])[\w.-]+\.(?:pdf|jpg|jpeg|png|eps|svg)(?![\w-])", re.IGNORECASE)
REFERENCE = re.compile(r"\b(eq(?:uation)?|fig(?:ure)?)\.?[\s~]*\(?(\d+[a-z]?)\)?", re.IGNORECASE)
NUMBER = re.compile(
    r"(?<![\w.])[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?(?![\d_])"
)
UNCERTAINTY = re.compile(
    r"±|\\pm\b|\+/-|\b(?:uncertaint\w*|error bars?|standard errors?|confidence intervals?|upper limits?)\b",
    re.IGNORECASE,
)
TODO = re.compile(r"\b(?:TODO|TBD|FIXME|unknown|missing)\b|\?\?", re.IGNORECASE)


def quantities(text):
    """Yield (exact numeric value, normalized spelling) for literal comparisons."""
    text = FILE.sub(" ", REFERENCE.sub(" ", text))
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)
    text = re.sub(r"\\(?:cite[pt]?|ref|eqref|label)\{[^{}]*\}", "", text)
    text = text.replace(r"\times", "×").replace(r"\pm", " ± ")
    text = _normalize_source(text.replace("±", " ± ").replace("+/-", " ± "))
    for match in NUMBER.finditer(text):
        token = match.group()
        try:
            value = Decimal(token.replace(",", ""))
        except InvalidOperation:
            continue
        yield value, token


def required_references(must_cite, must_cite_bib):
    for line, raw in enumerate(must_cite.splitlines(), 1):
        text = raw.partition("#")[0].strip()
        if text:
            fields = [part.strip() for part in text.split("|", 2)]
            yield {
                "source": "must_cite.txt",
                "line": line,
                "key": fields[0],
                "placement": fields[1]
                if len(fields) > 1 and fields[1] in ("intro", "body")
                else "intro",
                "note": fields[2] if len(fields) > 2 else "",
            }
    for line, text in enumerate(must_cite_bib.splitlines(), 1):
        entry = re.match(r"\s*@([a-z]+)\s*[{(]\s*([^,\s{}]+)\s*,", text, re.IGNORECASE)
        if entry and entry[1].lower() not in ("string", "comment", "preamble"):
            yield {"source": "must_cite.bib", "line": line, "key": entry[2]}


def inventory(
    *,
    idea,
    experimental_log,
    user_figures,
    must_cite="",
    must_cite_bib="",
    idea_name="idea.md",
    log_name="experimental_log.md",
):
    """Index passages with one-based line numbers. Authors correct the source files."""
    questions = []
    passages = []
    for source, text in ((idea_name, idea), (log_name, experimental_log)):
        heading = ""
        for line, raw in enumerate(text.splitlines(), 1):
            body = raw.strip()
            if not body:
                continue
            if re.match(r"^#+\s+", body):
                heading = body.lstrip("# ").strip()[:160]
                continue
            tags = []
            evidence = heading + " " + body
            if re.search(
                r"\b(aims?|goals?|objectives?|investigate|compare|test|questions?|purpose)\b",
                evidence,
                re.IGNORECASE,
            ):
                tags.append("objective")
            if re.search(
                r"\b(methods?|techniques?|analysis|fit|subtract|calibrat\w*|reduction|stacking|combine|procedure)\b",
                evidence,
                re.IGNORECASE,
            ):
                tags.append("method")
            values = [token for _, token in quantities(body)]
            if source == log_name or values:
                tags.append("results" if source == log_name else "quantities")
            passages.append(
                {
                    "source": source,
                    "line": line,
                    "heading": heading,
                    "text": body,
                    "tags": tags or ["note"],
                    "numbers": values,
                }
            )
            if TODO.search(body) or body.endswith("?"):
                questions.append(f"Resolve the open item at {source} line {line}.")
    for tag, question in (
        ("objective", "What research question does this study address?"),
        ("method", "How were the measurements or simulations made?"),
    ):
        if not any(tag in p["tags"] for p in passages):
            questions.append(question)
    if not any(p["numbers"] for p in passages if p["source"] == log_name):
        questions.append("Are quantitative results missing from the experimental log?")
    if not UNCERTAINTY.search(experimental_log) or re.search(
        r"\b(?:no|without|lack of)\b[^.\n]{0,80}\buncertaint\w*|uncertaint\w*[^.\n]{0,40}\b(?:unavailable|missing)\b",
        experimental_log,
        re.IGNORECASE,
    ):
        questions.append(
            "Are uncertainty estimates or upper limits available? Document any limitations."
        )
    figures = [{"name": f["name"], "caption": f.get("caption", "")} for f in user_figures]
    for figure in figures:
        if not figure["caption"].strip():
            questions.append(f"Supply a caption for {figure['name']}.")
    refs = list(required_references(must_cite, must_cite_bib))
    if not refs:
        questions.append("Are there required references to add before literature research?")
    return {
        "schemaVersion": 1,
        "passages": passages,
        "figures": figures,
        "requiredReferences": refs,
        "questions": questions,
    }


def render_inventory(report):
    """Indent source text as code so manuscript markup stays inert in Markdown."""
    lines = [
        "# Materials for author review",
        "",
        "Check these excerpts against the originals. Correct the source files and rerun the inventory before outlining.",
        "",
        "## Questions",
        "",
    ]
    if not report["questions"]:
        lines.append("No automatic questions. Check the source passages and their interpretation.")
    for question in report["questions"]:
        lines.extend("    " + line for line in question.splitlines())
    for title, entries in (
        ("Source passages", report["passages"]),
        ("Author figures", report["figures"]),
        ("Required references", report["requiredReferences"]),
    ):
        lines.extend(["", f"## {title}", ""])
        if not entries:
            lines.append("None supplied.")
        for item in entries:
            if "text" in item:
                lines.append(f"    {item['source']} L{item['line']} [{', '.join(item['tags'])}]")
                if item["heading"]:
                    lines.append("    " + item["heading"])
                lines.append("    " + item["text"])
                if item["numbers"]:
                    lines.append("    Numeric values  " + ", ".join(item["numbers"]))
            elif "caption" in item:
                lines.extend(
                    "    " + line for line in (item["name"] + "  " + item["caption"]).splitlines()
                )
            else:
                lines.append(
                    f"    {item['source']} L{item['line']}  {item['key']}  {item.get('placement', '')}  {item.get('note', '')}"
                )
            lines.append("")
    return "\n".join(lines) + "\n"
