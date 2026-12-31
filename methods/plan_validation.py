"""Local checks for staged plans. The field role determines what can supply a fact."""

import re

from methods.claims import ClaimIssue, claim_rows

SURVEYS = ("2MASS", "2MRS", "2dF", "2dFGRS", "6dF", "6dFGS", "4MOST")
LINE_CONTEXTS = (
    "neutral hydrogen", "hydrogen", "H I", "HI", "line", "emission", "absorption",
    "intensity mapping", "cosmology", "tomography", "reionization", "signal", "power spectrum",
)
SEARCH_TERM = re.compile(
    rf"(?<![\w.+−-])(?:{'|'.join(SURVEYS)}|"
    r"(?:H\s*I|neutral\s+hydrogen)[\s-]+21(?:\s*|-)cm|"
    rf"21(?:\s*|-)cm(?=[\s-]+(?:{'|'.join(LINE_CONTEXTS)})\b))\b",
    re.IGNORECASE,
)
# A technique or observable can contain a result word. Require a complete
# topic so the exception cannot authorize a claim about a specific target.
TOPIC = re.compile(
    r"(?:direct detection of (?:exo)?planets|observed scaling relations?)(?: through cutoff)?", re.I,
)
RESULT = re.compile(
    r"\b(?:we|our|this study|found|finds?|shows?|showed|shown|reveals?|revealed|"
    r"detect(?:s|ed)|detections?(?![\s-]+(?:limits?|methods?|thresholds?|completeness|"
    r"efficiency|bias|algorithms?|sensitivity)\b)|confirm(?:s|ed|ation)?|measures?|measured|"
    r"demonstrates?|demonstrated|proves?|proved|observed|exhibits?|yielded|yields|"
    r"appears?|appeared|established|indicates?|indicated|implies|implied|"
    r"is|are|was|were|has|have)\b", re.IGNORECASE,
)


def text_issue(text, *, search=False, cutoff=None):
    """Check free text only. Numeric assertions must come from linked source cards."""
    phrase = " ".join(text.split())
    if cutoff:
        phrase = re.sub(
            r"(?<![\w.+−-])" + re.escape(cutoff) + r"(?![\w+−-]|\.\d)", "cutoff", phrase
        )
    if search:
        if RESULT.search(phrase) and not TOPIC.fullmatch(phrase):
            return "unexpected_number" if re.search(r"\d", phrase) else "search_assertion"
        phrase = SEARCH_TERM.sub("term ", phrase)
    if any(c.isnumeric() for c in phrase):
        return "unexpected_number"
    return None


def search_concepts(plan):
    """Project the published search fields without rewriting or splitting their wording."""
    research = plan["intro_related_work_plan"]
    yield from research["introduction_strategy"]["search_directions"]
    for topic in research["related_work_strategy"]["subsections"]:
        yield topic["subsection_title"]
        yield from topic["limitation_search_queries"]


def staged_plan_issue(plan, cards, cutoff):
    """Validate the assembled plan against the exact records sent for placement."""
    for concept in search_concepts(plan):
        if issue := text_issue(concept, search=True, cutoff=cutoff):
            return "search_concepts", issue

    research = plan["intro_related_work_plan"]
    intro = research["introduction_strategy"]
    questions = [intro["hook_hypothesis"], intro["problem_gap_hypothesis"]]
    questions.extend(
        topic["limitation_hypothesis"] for topic in research["related_work_strategy"]["subsections"]
    )
    for question in questions:
        if not question.rstrip().endswith("?"):
            return "research_questions", "question_mark"
        if issue := text_issue(question, cutoff=cutoff):
            return "research_questions", issue

    # Each card starts with its passage ID or figure ID. The assembler may
    # concatenate cards, but may never swap measurements or drop evidence.
    remaining = {ids[0]: (text, ids) for text, ids in cards.values()}
    try:
        for _, bullet, link in claim_rows(plan):
            ids = link["evidence_ids"]
            if link["kind"] == "question":
                if ids or text_issue(bullet):
                    return "claim_links", "invalid_question"
                continue
            if link["kind"] != "source":
                return "claim_links", "unlinked_assertion"
            parts = []
            pos = 0
            while pos < len(ids):
                card = remaining.pop(ids[pos], None)
                if card is None:
                    return "claim_links", "unexpected_evidence"
                text, expected = card
                if ids[pos:pos + len(expected)] != expected:
                    return "claim_links", "mismatched_evidence"
                parts.append(text)
                pos += len(expected)
            if bullet != " ".join(parts):
                return "claim_links", "changed_assertion"
    except ClaimIssue as exc:
        return exc.field, exc.rule
    if remaining:
        return "claim_links", "missing_evidence"
    return None
