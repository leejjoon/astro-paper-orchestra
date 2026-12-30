"""Compatibility imports for callers of the original citation checker."""

from citations.bibliography import bib_bibcodes, corpus_doc_id, doi_id
from citations.checker import CitationChecker
from citations.corpus import PROMPT_VERSION, SUMMARY_PROMPT_VERSION, Corpus
from citations.evidence import (
    GOOD,
    MIN_QUOTE_WORDS,
    VERDICTS,
    _plain_numbers,
    annotate_evidence,
    check_quote,
    cited_clause,
    flag_numbers,
)
from citations.fixes import apply_fixes, propose_fixes
from citations.manuscript import cite_occurrences, draft_sections
from citations.publish import answer_payloads, publish, summary_payload
from citations.report import ORDER, Stats, write_report
from citations.summaries import WRITER_FIELDS, summarize, summary_prompt, writer_notes

__all__ = [
    "Corpus",
    "GOOD",
    "MIN_QUOTE_WORDS",
    "ORDER",
    "PROMPT_VERSION",
    "SUMMARY_PROMPT_VERSION",
    "Stats",
    "VERDICTS",
    "WRITER_FIELDS",
    "_plain_numbers",
    "annotate_evidence",
    "answer_payloads",
    "apply_fixes",
    "bib_bibcodes",
    "check_quote",
    "cite_occurrences",
    "cited_clause",
    "corpus_doc_id",
    "doi_id",
    "draft_sections",
    "flag_numbers",
    "propose_fixes",
    "publish",
    "run",
    "summarize",
    "summary_payload",
    "summary_prompt",
    "write_report",
    "writer_notes",
]


def run(tex, bib_text, corpus_root, model, cache_path, llm_call, *args, **kwargs):
    with Corpus(corpus_root) as corpus:
        checker = CitationChecker(corpus, llm_call, model, cache_path)
        return checker.check_rows(tex, bib_text, *args, **kwargs)
