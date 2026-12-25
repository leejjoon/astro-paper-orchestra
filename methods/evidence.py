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


# Prefer a four-column author table. For prose, recognize only the explicit
# "the <quantity> was <value> <unit> for <method>" comparison form.
COLUMNS = ("quantity", "method", "value", "unit")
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
    return tuple(x.strip() for x in text.strip("|").split("|"))


def index_evidence(passages, figures, log_name):
    """Source roles, headings and line contents bind IDs to evidence across edits."""
    seen = Counter()
    measurements = []
    next_row = None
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
        if tuple(c.casefold() for c in cells) == COLUMNS:
            next_row = line + 1
            continue
        if next_row == line and len(cells) == 4:
            next_row += 1
            if not all(cells) or not NUMBER.fullmatch(cells[2].replace("−", "-")):
                continue
            values = [dict(zip(COLUMNS, cells))]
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
