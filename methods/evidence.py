"""Build a reproducible evidence index from the author's records, without inference."""

import hashlib
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from utils.factcheck import _normalize_source

# Retain signs and small measurements. Values such as inventory IDs, equation
# numbers, list markers and figure filenames should not satisfy a measurement.
FILE = re.compile(r"(?<![\w.-])[\w.-]+\.(?:pdf|jpg|jpeg|png|eps|svg)(?![\w-])", re.IGNORECASE)
REFERENCE = re.compile(r"\b(eq(?:uation)?|fig(?:ure)?)\.?[\s~]*\(?(\d+[a-z]?)\)?", re.IGNORECASE)
NUMBER = re.compile(
    r"(?<![\w.])[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?(?![\d_])"
)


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


# Prefer an author table. For prose, recognize only the explicit
# "the <quantity> was <value> <unit> for <method>" comparison form.
COLUMNS = ("quantity", "method", "value", "unit")
EXTENDED_COLUMNS = COLUMNS + ("sample", "uncertainty", "convention", "status")
MISSING = re.compile(r"(?:\?+|unknown|missing|TBD|TODO|FIXME|N/A)\.?", re.IGNORECASE)
# A line introducing a list can end in a colon. Only inspect inline values.
METADATA = re.compile(r"([A-Za-z][\w -]{0,60}):\s*(\S.*)")
COMPARISON = re.compile(r"\bthe (?P<quantity>[\w -]{1,80}?) (?:was|is) (?=[+\-−.\d])", re.IGNORECASE)
PAIR = re.compile(
    r"(?P<value>[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s+"
    r"(?P<unit>[\w%µ/^-]+) for (?P<method>[\w -]{1,80}?)(?= and [+\-−.\d]|[.,;]|$)",
    re.IGNORECASE,
)


def evidence_id(kind, *fields):
    data = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()
    return kind + "-" + hashlib.sha256(data).hexdigest()[:12]


def comparison_values(text):
    for match in COMPARISON.finditer(text):
        pos = match.end()
        while pair := PAIR.match(text, pos):
            yield {"quantity": match["quantity"], **pair.groupdict()}
            if text[pair.end() : pair.end() + 5].lower() != " and ":
                break
            pos = pair.end() + 5


def table_values(text):
    if "|" not in text:
        return ()
    return tuple(x.strip() for x in text.removeprefix("|").removesuffix("|").split("|"))


def table_header(cells):
    """Identify measurement headers even when the author omitted some columns."""
    names = tuple(c.casefold() for c in cells)
    if len(set(COLUMNS).intersection(names[:4])) >= 3:
        return names
    return None


def header_question(names, source, line):
    if names in (COLUMNS, EXTENDED_COLUMNS):
        return None
    expected = EXTENDED_COLUMNS if len(names) > len(COLUMNS) else COLUMNS
    missing = [name for name in expected if name not in names]
    detail = f"Missing columns include {', '.join(missing)}. " if missing else ""
    return (
        f"Check the measurement header at {source} line {line}. {detail}"
        "Use Quantity, Method, Value, Unit, optionally followed by "
        "Sample, Uncertainty, Convention, Status in that order."
    )


def measurement_context(item):
    if "sample" not in item:
        return ""
    return (
        f"Sample {item['sample']}. Uncertainty {item['uncertainty']} {item['unit']} "
        f"({item['convention']}). Status {item['status']}."
    )


def invalid_fields(row):
    for name, value in row.items():
        if (
            not value
            or MISSING.fullmatch(value)
            or value.endswith("?")
            or (name == "unit" and re.search(r"\?|\sor\s", value, re.IGNORECASE))
            or (name in ("value", "uncertainty") and not NUMBER.fullmatch(value.replace("−", "-")))
            or (name == "uncertainty" and value.startswith(("-", "−")))
        ):
            yield name


def index_evidence(passages, figures, log_name, *, line_questions=None):
    """Source roles, headings and line contents bind IDs to evidence across edits."""
    seen = Counter()
    if line_questions is None:
        line_questions = {}
    measurements = []
    next_row = None
    columns = None
    header_issue = None
    for passage in passages:
        is_log = passage["source"] == log_name
        text = passage["text"]
        key = ("log" if is_log else "idea", passage["heading"], text)
        seen[key] += 1
        pid = passage["id"] = evidence_id("p", *key, seen[key])
        if not is_log:
            continue
        line = passage["line"]
        cells = table_values(text)
        if header := table_header(cells):
            columns = header
            next_row = line + 1
            header_issue = header_question(header, log_name, line)
            if header_issue:
                passage["tableQuestion"] = line_questions[log_name, line] = header_issue
            continue
        if next_row == line and cells:
            next_row += 1
            if all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                continue
            if header_issue:
                # Keep the raw cells and one inventory question for the whole table.
                passage["tableQuestion"] = header_issue
                continue
            row = dict(zip(columns, cells))
            problems = list(invalid_fields(row)) if len(cells) == len(columns) else ["column count"]
            if problems:
                passage["tableQuestion"] = line_questions[log_name, line] = (
                    f"Confirm the {', '.join(problems)} at {log_name} line {line}."
                )
                continue
            values = [row]
        else:
            values = comparison_values(text)
        for i, item in enumerate(values):
            measurements.append(
                {
                    "id": evidence_id("m", pid, i),
                    "passageId": pid,
                    "source": log_name,
                    "line": line,
                    **item,
                }
            )
    for figure in figures:
        figure["id"] = evidence_id("f", figure["name"], figure["caption"])
    return measurements


def evidence_index(report):
    """Compact coordinates for prompts and reviews. Keep bibliography notes private."""
    index = {}
    for passage in report["passages"]:
        index[passage["id"]] = {"source": passage["source"], "line": passage["line"]}
    for item in report["measurements"]:
        index[item["id"]] = {k: v for k, v in item.items() if k != "id"}
    for figure in report["figures"]:
        index[figure["id"]] = {"figure": figure["name"]}
    return index
