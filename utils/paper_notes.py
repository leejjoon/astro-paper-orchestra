"""Stage B of design/01: what the writer gets for each library paper beyond its abstract.

- Papers without a full text in the corpus are marked: cite only for what the work is.
- Papers that can be cited in the sections `write` produces (the body: not the Introduction,
  which comes from `literature`) get their claim-free summary's guard points (status, not_done,
  limitations, data_and_codes) as paraphrase, and up to 8 verbatim passages those points cite.
  The body papers are every must_cite.txt line (`intro` ones too: drafts cite those in the body
  as well) and the citation_candidates of every section_plan subsection outside the Introduction.
- Every other paper keeps its abstract only, as before.

Claim-free summaries come from `run_steps.py summaries`; a body paper with full text but
without one is an error, never a silent fallback to the abstract.
"""
from typing import Dict, Iterable, List, Optional, Set, Tuple

from citations import Corpus
from citations.bibliography import bib_identities, corpus_doc_id
from citations.records import identifier
from citations.summaries import writer_notes


def _documents(keys, identities):
    return {k: corpus_doc_id(identities[k].bibcode) if k in identities else None for k in keys}


def library_docs(keys: Iterable[str], bib_text: str) -> Dict[str, Optional[str]]:
    """Map citation keys to existing ADS or DOI corpus locations."""
    return _documents(keys, bib_identities(bib_text))


def body_keys(outline: Dict, must_cite_text: str, docs: Dict[str, Optional[str]], *, identities=None) -> Set[str]:
    keys: Set[str] = set()
    for section in outline.get("section_plan", []):
        if "introduction" in section.get("section_title", "").lower():
            continue
        for sub in section.get("subsections", []):
            keys.update(k for k in sub.get("citation_candidates") or [] if k in docs)
    required = {
        line.partition("|")[0].strip() for line in must_cite_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    refs = {identifier(value) for value in required}
    # Older workspaces may list a corpus location directly.
    locations = {corpus_doc_id(value) for value in required}
    locations.update(corpus_doc_id(ref[4:]) for ref in refs if ref and ref.startswith("ads:"))
    for key, doc in docs.items():
        record = (identities or {}).get(key)
        if (doc and doc in locations) or (record and refs.intersection(record.identifiers)):
            keys.add(key)
    return keys


def build(citation_map: Dict, bib_text: str, outline: Dict, must_cite_text: str,
          corpus: "Corpus", max_passages: int = 8) -> Tuple[Dict[str, Dict], List[str], Set[str]]:
    """({key: {"fulltext": bool, "notes": dict|None}}, body keys lacking a claim-free summary,
    body keys)."""
    identities = bib_identities(bib_text)
    docs = _documents(citation_map, identities)
    body = body_keys(outline, must_cite_text, docs, identities=identities)
    out, missing = {}, []
    for k, d in docs.items():
        full = bool(d and corpus.has(d))
        notes = None
        if full and k in body:
            notes = writer_notes(corpus, d, max_passages=max_passages)
            if notes is None:
                missing.append(k)
        out[k] = {"fulltext": full, "notes": notes}
    return out, sorted(missing), body
