"""Resolve BibTeX entries to publisher, ADS and Papertrail identifiers."""

import re


def doi_id(doi: str) -> str:
    """Corpus id for a paper with no ADS bibcode: 'doi-' + the DOI with '/' as '_'."""
    return "doi-" + doi.strip().replace("/", "_")


def corpus_doc_id(bibcode: str | None) -> str | None:
    """The corpus doc id for a bibcode or DOI id: papertrail ids use '+' for '&' (A&A -> A+A)."""
    return bibcode.replace("&", "+") if bibcode else None


def _entries(bib_text: str):
    for entry in re.split(r"\n(?=[ \t]*@)", bib_text):
        match = re.match(r"\s*@\w+\{([^,]+),", entry)
        if not match:
            continue
        key = match.group(1).strip()
        ads = re.search(r'adsurl\s*=\s*[{"][^}"]*/abs/([^}"/]+)', entry, re.I)
        field = re.search(r'\bdoi\s*=\s*[{"]([^}"]+)', entry, re.I)
        doi_match = re.search(r"10\.\d+/.+?(?=\s*,|\s|10\.\d{4,9}/|$)", field.group(1)) if field else None
        doi = doi_match.group() if doi_match else None
        bibcode = ads.group(1).replace("%26", "&") if ads else doi_id(doi) if doi else None
        yield key, {"key": key, "bibcode": bibcode, "doi": doi}


def bib_bibcodes(bib_text: str) -> dict[str, str | None]:
    return {key: record["bibcode"] for key, record in _entries(bib_text)}


def bib_papers(keys, bib_text: str) -> list[dict]:
    entries = dict(_entries(bib_text))
    return [entries.get(k, {"key": k, "bibcode": None, "doi": None}) for k in sorted(keys)]
