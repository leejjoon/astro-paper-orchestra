"""Trace individual outline bullets to the supplied evidence and surface review gaps."""

import re

from methods.evidence import measurement_context, quantities


class InvalidClaimLinks(ValueError):
    """A generated plan cannot be traced to the supplied sources."""


class ClaimIssue(ValueError):
    """Report a failed constraint without embedding any generated text."""

    def __init__(self, field, rule, message):
        super().__init__(message)
        self.field = field
        self.rule = rule


# Direct readers to check recurring unsupported details from astronomy trials.
# A matching phrase still requires author interpretation.
DETAILS = re.compile(
    r"\b(?:noise[- ]free|(?:read|photon|poisson|gaussian) noise|error bars?|line[- ]list|"
    r"equal brightness|synthetic detector background|no selection effects?|selection effects?:? none|"
    r"no (?:reduction|calibration)|(?:identical|same) spectral resolution)\b",
    re.IGNORECASE,
)


def claim_rows(plan):
    """Yield the bullet and its link together, rejecting ambiguous alignments."""
    for i, section in enumerate(plan["section_plan"], 1):
        for j, sub in enumerate(section["subsections"], 1):
            bullets = sub["content_bullets"]
            path = f"section_plan.{i - 1}.subsections.{j - 1}.claim_links"
            links = sub.get("claim_links")
            if not isinstance(links, list) or len(links) != len(bullets):
                raise ClaimIssue(path, "bullet_count_mismatch", "Expected one claim link per bullet.")
            for k, (text, link) in enumerate(zip(bullets, links), 1):
                field = f"{path}.{k - 1}"
                if not isinstance(link, dict) or link.get("kind") not in (
                    "source",
                    "derived",
                    "question",
                ):
                    raise ClaimIssue(field + ".kind", "invalid_kind", "Invalid claim kind.")
                ids = link.get("evidence_ids")
                if (
                    not isinstance(ids, list)
                    or not all(isinstance(x, str) for x in ids)
                    or len(ids) != len(set(ids))
                    or (not ids and link["kind"] != "question")
                ):
                    raise ClaimIssue(
                        field + ".evidence_ids",
                        "invalid_ids",
                        "Expected distinct evidence IDs for every claim.",
                    )
                if link["kind"] == "question" and not text.rstrip().endswith("?"):
                    raise ClaimIssue(
                        field, "question_mark", "Author questions must end with a question mark."
                    )
                yield f"outline: section {i}, subsection {j}, bullet {k}", text, link


def valid_links(plan, index=None):
    try:
        for _, _, link in claim_rows(plan):
            if index is not None and any(key not in index for key in link["evidence_ids"]):
                return False
        return True
    except ValueError:
        return False


def measurement_warnings(text, cited, measurements):
    """Require explicit, adjacent value, unit and method to disambiguate comparisons."""
    for item in measurements:
        if item["id"] not in cited:
            continue
        value = item["value"].replace("−", "-")
        unit = re.escape(item["unit"])
        method = re.escape(re.sub(r"^(?:a|an|the)\s+", "", item["method"], flags=re.IGNORECASE))
        # Case matters for physical units. Leave method capitalization flexible.
        amount = rf"(?<![\w.+-]){re.escape(value)}\s*{unit}(?![\w/])"
        name = rf"(?i:\b{method}(?!\w))"
        article = r"(?:(?:a|an|the)\s+)?"
        pattern = (
            rf"{amount}\s+for\s+{article}{name}|"
            rf"{amount}\s*\((?:(?i:method)\s*:\s*)?{article}{name}\s*\)|"
            rf"{name}\s*(?:[:=]|was|is|gave|yielded)\s*{amount}"
        )
        normalized = text.replace("−", "-")
        if not re.search(pattern, normalized):
            yield (
                f"Check {item['id']}. Expected {item['method']} with {item['value']} {item['unit']} "
                f"for {item['quantity']} at {item['source']} line {item['line']}."
            )
            continue
        if context := measurement_context(item):
            # Keep each method/value next to its own qualifiers in multi-row bullets.
            suffix = re.escape(context.replace("−", "-"))
            if not re.search(rf"(?:{pattern})[.,]?\s+{suffix}", normalized):
                yield f"Check sample, uncertainty and status for {item['id']}. Expected {context}"


def table_warnings(rows, passages):
    # A malformed header can affect many passages. Report its question once,
    # at the first affected bullet or at outline level if no bullet cites it.
    questions = {p["id"]: p["tableQuestion"] for p in passages if "tableQuestion" in p}
    if not questions:
        return
    pending = dict.fromkeys(questions.values())
    for where, _, link in rows:
        for key in link["evidence_ids"]:
            question = questions.get(key)
            if question in pending:
                yield where, question
                del pending[question]
    for question in pending:
        yield "outline: measurements", question


def claim_warnings(plan, report):
    try:
        rows = list(claim_rows(plan))
    except ValueError as exc:
        yield "outline: claim_links", str(exc)
        yield from table_warnings([], report["passages"])
        return
    yield from table_warnings(rows, report["passages"])
    entries = {r["id"]: r for field in ("passages", "measurements", "figures") for r in report[field]}
    figures = {row["name"]: row["id"] for row in report["figures"]}
    values = {}
    for key, row in entries.items():
        source = row.get("text", row.get("caption", row.get("value", "")))
        values[key] = {n for n, _ in quantities(source)}
    for row in report["measurements"]:
        # A passage citation alone cannot disambiguate two methods on the same line.
        values[row["id"]].update(n for n, _ in quantities(measurement_context(row)))
        values[row["passageId"]].difference_update(values[row["id"]])
    for where, text, link in rows:
        cited = set(link["evidence_ids"])
        for key in sorted(cited - entries.keys()):
            yield where, f"Unknown or stale evidence ID {key}. Check the current materials."
        for name, key in figures.items():
            if name in text and key not in cited:
                yield where, f"Link {name} to figure evidence {key}."
        if link["kind"] == "question":
            yield where, "Open question for the author. Resolve before drafting."
            continue
        if link["kind"] == "derived":
            yield where, "Verify the calculation and its cited inputs before drafting."
            continue
        supported = set()
        for key in cited & entries.keys():
            supported.update(values[key])
        passages = set(cited & entries.keys())
        passages.update(
            entries[key]["passageId"] for key in cited & entries.keys() if "passageId" in entries[key]
        )
        excerpts = "\n".join(
            entries[key].get("text", entries[key].get("caption", "")) for key in passages
        ).casefold()
        for detail in dict.fromkeys(DETAILS.findall(text)):
            if detail.casefold() not in excerpts:
                yield where, f"Check the phrase ‘{detail}’. It is absent from the cited passages."
        for value, token in quantities(text):
            if value not in supported:
                yield (
                    where,
                    f"Value {token} lacks matching linked evidence. Cite its measurement or source.",
                )
        for message in measurement_warnings(text, cited, report["measurements"]):
            yield where, message
