"""Link individual opening sentences to a closed set of author and reference passages."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from methods.materials import inventory

SECTIONS = ("Introduction", "Related Work")
REVIEW_ROLES = {"alternative", "limitation", "gap"}
NEGATIVE = re.compile(
    r"\b(cannot|can't|not|never|no|without|unable|insufficient|lack\w*)\b", re.IGNORECASE
)
UNCERTAIN = re.compile(r"\b(can|may|might|could|possible|potential\w*|suggest\w*)\b", re.IGNORECASE)
COMMON_WORDS = {
    "this",
    "that",
    "these",
    "with",
    "from",
    "have",
    "were",
    "their",
    "using",
    "paper",
    "study",
    "cannot",
    "both",
    "same",
}
# Match only a reciprocal second. In particular, ms⁻¹ is not m s⁻¹.
VELOCITY = re.compile(
    r"(?<=\d)\s*(?P<length>[ck]?m)"
    r"(?:\s*/\s*s|(?:\s+|\s*·\s*)s(?:⁻¹|\^?[−-]1))(?![\w^⁻])"
)
# Keep signs, written precision, dotted software versions and units together.
LITERAL = re.compile(
    r"(?<![\w.])(?:v(?=\d))?[+-]?(?:\d+(?:\.\d+)*|\.\d+)(?:e[+-]?\d+)?"
    r"(?:\s*(?:[ck]?m/s(?![\w^⁻])|ppm\b|percent\b|%))?(?!\d)",
    re.IGNORECASE,
)
ESCAPE = {ord(c): "\\" + c for c in "%&#_{}$"}
ESCAPE.update({ord("~"): r"\textasciitilde{}", ord("^"): r"\textasciicircum{}"})


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Passage(Record):
    id: str = Field(pattern=r"^ref-[a-zA-Z0-9_-]+$")
    key: str = Field(min_length=1)
    location: str = Field(min_length=1)
    text: str = Field(min_length=1)
    role: Literal["context", "method", "result", "alternative", "limitation", "gap"]


class Collection(Record):
    passages: list[Passage] = Field(min_length=1)


class Sentence(Record):
    text: str = Field(min_length=1)
    kind: Literal["author", "literature"]
    evidence_ids: list[str]


class Opening(Record):
    introduction: list[Sentence] = Field(min_length=1)
    related_work: list[Sentence] = Field(min_length=1)


def evidence(packet, papers, idea, log, idea_name, log_name):
    """Selection and placement control what the model and reviewer can see."""
    sources = {}
    seen = set()
    for passage in Collection.model_validate(packet).passages:
        if passage.id in seen:
            raise ValueError(f"Duplicate passage ID {passage.id}")
        seen.add(passage.id)
        if passage.key in papers:
            sources[passage.id] = passage.model_dump(exclude={"id"})
    report = inventory(
        idea=idea, experimental_log=log, user_figures=[], idea_name=idea_name, log_name=log_name
    )
    for p in report["passages"]:
        sources[p["id"]] = {
            "key": None,
            "role": "author",
            "text": p["text"],
            "location": f"{p['source']} line {p['line']}",
        }
    return sources


def velocity_notation(text):
    """Use the same spelling for comparison and for pdfLaTeX output."""
    return VELOCITY.sub(r" \g<length>/s", text)


def literals(text):
    normalized = velocity_notation(text).replace("−", "-")
    return {
        re.sub(r"\s+", "", m.group()).lower().replace("percent", "%")
        for m in LITERAL.finditer(normalized)
    }


def content_words(text):
    return set(re.findall(r"\w{4,}", text.casefold())) - COMMON_WORDS


def negative_evidence(text, excerpt):
    """Keep a warning if the claim draws on a negated part of a longer passage."""
    if not NEGATIVE.search(excerpt):
        return False
    if NEGATIVE.search(text):
        # "Can locate ... without ..." still reverses "cannot locate ...".
        denied = re.findall(r"\b(?:cannot|can't|can not)\s+(\w+)", excerpt.casefold())
        asserted = re.findall(r"\bcan\s+(\w+)", text.casefold())
        return bool(set(denied).intersection(asserted) - {"be", "have"})

    def terms(statement):
        return content_words(statement) | literals(statement)

    positive, negative = set(), set()
    for statement in re.split(r"(?<=[.!?;])\s+", excerpt):
        target = negative if NEGATIVE.search(statement) else positive
        target.update(terms(statement))
    claim = terms(text)
    # Do not silently choose the positive reading when evidence is ambiguous.
    return not (claim & (positive - negative)) or bool(claim & (negative - positive))


def evaluate(sentence, sources):
    """Check attribution and literal overlap. Entailment still needs a human reader."""
    text, ids = sentence.text, sentence.evidence_ids
    issues = []
    if not ids:
        issues.append("No passage supplied.")
    if len(set(ids)) != len(ids):
        issues.append("Repeated passage ID.")
    if "\\" in text or "\n" in text or "\r" in text or not text.endswith((".", "!", "?")):
        issues.append("Supply one plain sentence with final punctuation and no LaTeX.")
    if re.search(r"[.!?]\s+(?=[A-Z])", text):
        issues.append("Split the text into individual sentences.")
    if sentence.kind == "literature" and re.search(
        r"\b(we|our|ours|this study|this work)\b", text, re.IGNORECASE
    ):
        issues.append("Separate the author's work from the cited paper.")
    grouped = {}
    words = content_words(text)
    for ref in ids:
        if ref not in sources:
            issues.append(f"Unknown or ineligible passage {ref}.")
            continue
        source = sources[ref]
        key = source["key"]
        if (key is None) != (sentence.kind == "author"):
            issues.append(f"Wrong source type for {ref}. Separate author and literature claims.")
        excerpt = source["text"]
        if not words.intersection(content_words(excerpt)):
            issues.append(f"Check relevance. No shared content term with {ref}.")
        if key and negative_evidence(text, excerpt):
            issues.append(f"Check the negative statement in {ref}.")
        if (
            source["role"] == "alternative"
            and UNCERTAIN.search(excerpt)
            and not UNCERTAIN.search(text)
        ):
            issues.append(f"Preserve the uncertainty of the alternative in {ref}.")
        grouped.setdefault(key, []).append(source["text"])
    for key, excerpts in grouped.items():
        label = key or "Author record"
        missing = literals(text) - set().union(*(literals(p) for p in excerpts))
        if missing:
            issues.append(f"{label} lacks these values or versions ({', '.join(sorted(missing))}).")
    return [key for key in grouped if key], issues


def section_spans(template):
    """Match the two pairs of sentinels shared by the bundled templates."""
    spans = {}
    end = 0
    for section in SECTIONS:
        markers = list(
            re.finditer(rf"(?m)^[ \t]*%+[ \t]+{section.upper()}[ \t]+%+[ \t]*$", template)
        )
        if len(markers) != 2 or markers[0].start() < end:
            raise ValueError(f"Expected two ordered {section} markers in the template.")
        spans[section] = (markers[0].end(), markers[1].start())
        end = markers[1].end()
    return spans


def render(template, draft, sources, papers):
    """Citations and source lines are constructed locally, never supplied by the writer."""
    opening = Opening.model_validate(draft)
    spans = section_spans(template)
    rows, issues, used = [], [], set()
    output, offset = "", 0
    for section, sentences in zip(SECTIONS, (opening.introduction, opening.related_work)):
        start, end = spans[section]
        output += template[offset:start] + "\n"
        offset = end
        for sentence in sentences:
            keys, warnings = evaluate(sentence, sources)
            row = {
                **sentence.model_dump(),
                "section": section,
                "keys": keys,
                "issues": warnings,
                "line": None,
            }
            rows.append(row)
            if warnings:
                continue
            used.update(sentence.evidence_ids)
            cite = r" \citep{" + ",".join(keys) + "}" if keys else ""
            row["line"] = output.count("\n") + 1
            body = velocity_notation(sentence.text[:-1]).translate(ESCAPE)
            output += body + cite + sentence.text[-1] + "\n"
    output += template[offset:]
    if not any(
        row["section"] == "Related Work" and row["keys"] and not row["issues"] for row in rows
    ):
        issues.append("Related Work needs a claim linked to an eligible reference passage.")
    for ref, source in sources.items():
        if ref not in used and source["role"] in REVIEW_ROLES:
            issues.append(f"Missing {source['role']} from {ref} ({source['key']}).")
    cited = {sources[ref]["key"] for ref in used}
    for key, paper in papers.items():
        if paper["policy"] == "must_cite" and key not in cited:
            issues.append(f"Required paper {key} needs a supported claim or a revised policy.")
    ready = not issues and all(not row["issues"] for row in rows)
    if not ready:
        for row in rows:
            row["line"] = None
    return output if ready else None, {
        "ready": ready,
        "issues": issues,
        "claims": rows,
        "passages": sources,
    }


def markdown(report):
    lines = ["# Introduction and Related Work evidence", ""]
    if report["ready"]:
        lines.append("Check each passage against the proposed wording before writing the body.")
    else:
        lines.append("Resolve the flagged items and rerun literature. This candidate was withheld.")
    lines += [
        "",
        "The checks verify links and literal values. Scientific interpretation needs review.",
    ]
    lines.extend("- " + issue for issue in report["issues"])
    for n, row in enumerate(report["claims"], 1):
        line = f" · template.tex line {row['line']}" if row["line"] else ""
        lines.extend(["", f"## {n}. {row['section']} · {row['kind']}{line}", "", row["text"], ""])
        for ref in row["evidence_ids"]:
            if ref in report["passages"]:
                p = report["passages"][ref]
                lines.append(f"- {ref} · {p['key'] or 'Author'} · {p['location']} · {p['role']}")
                lines.extend("  > " + s for s in p["text"].splitlines())
        lines.extend("- **Review** · " + issue for issue in row["issues"])
    return "\n".join(lines) + "\n"
