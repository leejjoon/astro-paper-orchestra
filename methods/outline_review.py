"""Advisory outline checks. Compare proposed text with the supplied records only."""

import re
from collections import Counter

from methods.evidence import FILE, METADATA, MISSING, REFERENCE, quantities
from methods.literature_tasks import search_tasks

NOVELTY = re.compile(
    r"\b(?:first (?:ever |systematic )?(?:study|comparison|detection|measurement|demonstration)|"
    r"for the first time|first to\b|no (?:prior|previous|systematic|published|earlier)\b|"
    r"never (?:been )?(?:studied|measured|compared|reported)|"
    r"(?:has|have) not been (?:systematically )?(?:studied|evaluated|compared|reported))",
    re.IGNORECASE,
)
TEX_REF = re.compile(r"\\(?:eqref|ref|autoref)\{([^{}]+)\}")
LABEL = re.compile(r"\\label\{([^{}]+)\}")
DISCOVERY = re.compile(
    r"\b(?:(?<!no )confirmed (?:discovery|detections?|signals?|(?:exo)?planets?)|"
    r"(?:discovery|confirmation) of (?:a |an |the )?(?:new )?(?:exo)?planet|"
    r"(?:our|the target's) (?:detected |confirmed )?(?:exo)?planet|"
    r"(?:our |the )?target (?:hosts|is known to|has (?:an? )?(?:exo)?planet))\b",
    re.IGNORECASE,
)
FIELD_QUESTION = re.compile(r"(?:what|which) (?:was |is )?(?:the )?(.+?)(?: (?:was |is )?used)?")


def body_headings(template):
    """Recognize plain TeX section titles without expanding macros."""
    titles = re.findall(r"(?m)^[ \t]*\\section\*?[ \t]*(?:\[[^]\n]*\])?\{([^{}\n]+)\}", template)
    body = [t.strip() for t in titles if t.strip().casefold() not in {"introduction", "related work"}]
    if re.search(r"(?m)^[ \t]*\\begin\{abstract\}", template):
        body.insert(0, "Abstract")
    return body


def reviewable_sections(plan):
    """Local model responses and hand-edited plans may lack required section content."""

    def nonempty_list(items):
        return isinstance(items, list) and bool(items)

    def title_or_bullet(text):
        return isinstance(text, str) and bool(text.strip())

    sections = plan.get("section_plan") if isinstance(plan, dict) else None
    return nonempty_list(sections) and all(
        isinstance(section, dict)
        and title_or_bullet(section.get("section_title"))
        and nonempty_list(section.get("subsections"))
        and all(
            isinstance(sub, dict)
            and nonempty_list(sub.get("content_bullets"))
            and all(title_or_bullet(b) for b in sub["content_bullets"])
            for sub in section["subsections"]
        )
        for section in sections
    )


def bullets(plan):
    for i, section in enumerate(plan.get("section_plan") or [], 1):
        for j, sub in enumerate(section.get("subsections") or [], 1):
            for k, text in enumerate(sub.get("content_bullets") or [], 1):
                yield f"section {i}, subsection {j}, bullet {k}", text


def section_warnings(plan, headings):
    def key(title):
        return re.sub(r"^\s*\d+[.:]?\s+", "", title).strip().casefold()

    labels = [s.get("section_title", "") for s in plan.get("section_plan") or []]
    planned = Counter(key(title) for title in labels)
    expected = {key(title) for title in headings}
    missing = [title for title in headings if key(title) not in planned]
    if missing:
        yield (
            "outline: section_plan",
            "Check missing or renamed template sections: " + ", ".join(missing),
        )
    duplicates = [title for title, count in planned.items() if count > 1]
    if duplicates:
        yield "outline: section_plan", "Repeated sections: " + ", ".join(duplicates)
    extra = [title for title in labels if key(title) not in expected]
    if headings and extra:
        yield "outline: section_plan", "Unexpected sections: " + ", ".join(extra)
    if (
        headings
        and not (missing or extra or duplicates)
        and list(map(key, labels)) != list(map(key, headings))
    ):
        yield "outline: section_plan", "Compare section order with the template."


def reference_ids(text):
    return {
        ("eq" if m[1].lower().startswith("eq") else "fig", m[2].lower())
        for m in REFERENCE.finditer(text)
    }


def interpretation_warnings(plan, idea, log):
    """Surface leading language and compare explicit author fields with the plan."""
    def words(text):
        return " ".join(re.findall(r"\w+", text.casefold()))

    supplied = set()
    missing = {}
    for number, line in enumerate(log.splitlines(), 1):
        if field := METADATA.fullmatch(line.strip()):
            if MISSING.fullmatch(field[2]):
                missing[words(field[1])] = number
            else:
                supplied.add(words(field[1]))
    # A value in one observing run cannot answer a gap in another.
    supplied.difference_update(missing)

    def check(where, text):
        if text and DISCOVERY.search(text):
            yield "outline: " + where, "Check for an assumed discovery or unsupported target property."

    for i, section in enumerate(plan["section_plan"], 1):
        yield from check(f"section {i} title", section["section_title"])
        for j, sub in enumerate(section["subsections"], 1):
            yield from check(f"section {i}, subsection {j} title", sub.get("subsection_title"))
    questions = set()
    body = []
    for location, text in bullets(plan):
        yield from check(location, text)
        if not text.rstrip().endswith("?"):
            body.append(text.casefold())
            continue
        key = words(text)
        if key in questions:
            yield "outline: " + location, "Repeated author question."
        questions.add(key)
        if (match := FIELD_QUESTION.fullmatch(key)) and match[1] in supplied:
            yield "outline: " + location, f"Check the supplied {match[1]} before asking again."
    for name, number in missing.items():
        if not any(f" {name} " in f" {q} " for q in questions):
            yield "outline: questions", f"Ask about the missing {name} on log line {number}."

    research = plan.get("intro_related_work_plan") or {}
    intro = research.get("introduction_strategy") or {}
    for field in ("hook_hypothesis", "problem_gap_hypothesis"):
        yield from check(field, intro.get(field))
    related = research.get("related_work_strategy") or {}
    yield from check("related work overview", related.get("overview"))
    for i, part in enumerate(related.get("subsections", []), 1):
        for field in (
            "subsection_title", "limitation_hypothesis", "sota_investigation_mission",
            "methodology_cluster", "bridge_to_our_method",
        ):
            yield from check(f"related work {i} {field}", part.get(field))
    coverage = {"body": body}
    try:
        tasks = search_tasks(plan)
    except ValueError as exc:
        yield "outline: searches", str(exc)
    else:
        coverage["searches"] = []
        for i, task in enumerate(tasks, 1):
            yield from check(f"search {i}", task["focus"])
            coverage["searches"].append(task["focus"].casefold())
    for line, text in enumerate(idea.splitlines(), 1):
        label, _, topic = text.partition(":")
        topic = topic.strip().casefold()
        if label.strip().casefold() == "alternative" and topic:
            for where, texts in coverage.items():
                if not any(topic in value for value in texts):
                    yield "outline: " + where, f"Check coverage of the alternative on idea line {line}."


def evidence_warnings(
    plan, figures, idea, experimental_log, *, check_files=True, log_name="experimental_log.md"
):
    yield from interpretation_warnings(plan, idea, experimental_log)
    captions = "\n".join(f.get("caption", "") for f in figures)
    evidence = f"{idea}\n{experimental_log}\n{captions}"
    known = {value for value, _ in quantities(evidence)}
    source_refs = reference_ids(evidence)
    labels = set(LABEL.findall(evidence))
    files = {f["name"] for f in figures}
    multipart = [name for name in files if " " in name]
    reported = set()
    for location, text in bullets(plan):
        where = "outline: " + location
        for match in FILE.finditer(text) if check_files else ():
            filename = match.group()
            if filename not in files and not any(
                text.endswith(name, 0, match.end()) for name in multipart
            ):
                yield where, f"Unregistered figure file {filename}."
        for kind, number in sorted(reference_ids(text) - source_refs):
            label = "equation" if kind == "eq" else "figure"
            yield where, f"Check {label} {number}. No matching source reference."
        for ref in sorted(set(TEX_REF.findall(text)) - labels):
            yield where, f"Check TeX reference {ref}. No matching source label."
        for value, token in quantities(text):
            if value not in known and value not in reported:
                yield (
                    where,
                    f"Value {token} absent from source records. Check units or document the derivation.",
                )
            reported.add(value)
        if NOVELTY.search(text):
            yield where, "Verify the novelty claim against the literature."
    # Only compare experimental-log values against section bullets. Dates in
    # search queries and citation hints cannot substantiate a measurement.
    missing = {}
    for line, text in enumerate(experimental_log.splitlines(), 1):
        if text.lstrip().startswith("#"):
            continue
        for value, token in quantities(text):
            if value not in reported:
                missing.setdefault(value, f"{token} (line {line})")
    if missing:
        yield (
            "outline: measurements",
            f"Check omitted {log_name} values: " + ", ".join(missing.values()),
        )

    research = plan.get("intro_related_work_plan") or {}
    intro = research.get("introduction_strategy") or {}
    related = research.get("related_work_strategy") or {}
    for field in ("hook_hypothesis", "problem_gap_hypothesis"):
        if NOVELTY.search(intro.get(field, "")):
            yield "outline: " + field, "Verify the novelty claim against the literature."
    for i, part in enumerate([related, *related.get("subsections", [])]):
        if any(
            NOVELTY.search(part.get(field, ""))
            for field in (
                "overview",
                "limitation_hypothesis",
                "bridge_to_our_method",
                "sota_investigation_mission",
                "methodology_cluster",
            )
        ):
            yield f"outline: related work {i}", "Verify the novelty claim against the literature."
