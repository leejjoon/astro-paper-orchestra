"""Resolve BibTeX entries to publisher, ADS and Papertrail identifiers."""

import hashlib
import json
from dataclasses import dataclass, field

from .records import compatible_ids, doi_value, parse_bibtex


@dataclass(frozen=True)
class PaperIdentity:
    bibcode: str | None = field(compare=False)
    entry_hash: str | None
    identifiers: tuple[str, ...]
    binding: str


def doi_id(doi: str) -> str:
    """Corpus id for a paper with no ADS bibcode: 'doi-' + the DOI with '/' as '_'."""
    return "doi-" + doi.strip().replace("/", "_")


def corpus_doc_id(bibcode: str | None) -> str | None:
    """The corpus doc id for a bibcode or DOI id: papertrail ids use '+' for '&' (A&A -> A+A)."""
    return bibcode.replace("&", "+") if bibcode else None


def _location(entry):
    # Keep the original DOI spelling and historical ADS URL precedence.
    # A standalone bibcode must not move a DOI-backed paper to a new cache.
    ids = dict(ref.split(":", 1) for ref in entry.ids)
    raw = entry.fields.get("doi", "")
    doi = doi_value(raw)
    # Legacy readers recognized /abs/ paths but fell back to the DOI for
    # fragment links (/#abs/). Both forms now participate in ID checks.
    if doi and "/abs/" not in entry.fields.get("adsurl", "").lower():
        return doi_id(doi_value(raw, corpus=True)), doi
    return ids.get("ads"), doi


def bib_entry_texts(bib_text: str) -> dict[str, str]:
    return {key: record.text for key, record in parse_bibtex(bib_text, strict=False).items()}


def _located_entries(bib_text):
    """A lossy legacy path must not supply evidence to two different works."""
    locations = {}
    owners = {}
    for key, entry in parse_bibtex(bib_text, strict=False).items():
        bibcode, doi = _location(entry)
        doc = corpus_doc_id(bibcode)
        if doc:
            owners.setdefault(doc, set()).update(entry.ids)
        locations[key] = (entry, bibcode, doi)
    ambiguous = {doc for doc, ids in owners.items() if not compatible_ids(ids)}
    return {key: row for key, row in locations.items() if corpus_doc_id(row[1]) not in ambiguous}


def bib_identities(bib_text: str) -> dict[str, PaperIdentity]:
    """Compare all canonical IDs, preserving exact-entry checks without a corpus ID."""
    identities = {}
    for key, (entry, bibcode, _) in _located_entries(bib_text).items():
        digest = None if bibcode else hashlib.sha256(entry.text.encode()).hexdigest()
        # A custom string can change the work even if the raw entry stays
        # identical. Keep the old entry_hash for matching historical reports.
        metadata = entry.ids if bibcode else entry.fields
        binding = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
        identities[key] = PaperIdentity(bibcode, digest, entry.ids, binding)
    return identities


def changed_references(keys, actual, approved):
    """A missing or ambiguous entry cannot establish a match."""
    return {key for key in keys if key not in actual or actual[key] != approved.get(key)}


def bib_bibcodes(bib_text: str) -> dict[str, str | None]:
    return {key: identity.bibcode for key, identity in bib_identities(bib_text).items()}


def bib_papers(keys, bib_text: str) -> list[dict]:
    entries = _located_entries(bib_text)
    papers = []
    for key in sorted(keys):
        _, bibcode, doi = entries.get(key, (None, None, None))
        papers.append({"key": key, "bibcode": bibcode, "doi": doi})
    return papers
