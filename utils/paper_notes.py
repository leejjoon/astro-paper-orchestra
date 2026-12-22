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
from citations.bibliography import bib_bibcodes, corpus_doc_id
from citations.summaries import writer_notes


def library_docs(keys: Iterable[str], bib_text: str) -> Dict[str, Optional[str]]:
    """citation key -> corpus doc_id (None when the bib entry has no ADS bibcode)."""
    bib = bib_bibcodes(bib_text)
    return {k: corpus_doc_id(bib.get(k)) for k in keys}


def body_keys(outline: Dict, must_cite_text: str, docs: Dict[str, Optional[str]]) -> Set[str]:
    keys: Set[str] = set()
    for section in outline.get("section_plan", []):
        if "introduction" in section.get("section_title", "").lower():
            continue
        for sub in section.get("subsections", []):
            keys.update(k for k in sub.get("citation_candidates") or [] if k in docs)
    by_doc = {d: k for k, d in docs.items() if d}
    for line in must_cite_text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 2 and not line.lstrip().startswith("#"):
            d = corpus_doc_id(parts[0])
            if d in by_doc:
                keys.add(by_doc[d])
    return keys


def build(citation_map: Dict, bib_text: str, outline: Dict, must_cite_text: str,
          corpus: "Corpus", max_passages: int = 8) -> Tuple[Dict[str, Dict], List[str], Set[str]]:
    """({key: {"fulltext": bool, "notes": dict|None}}, body keys lacking a claim-free summary,
    body keys)."""
    docs = library_docs(citation_map.keys(), bib_text)
    body = body_keys(outline, must_cite_text, docs)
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
