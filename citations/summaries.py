"""Generate independent paper summaries and select passages for the writer."""

from collections.abc import Callable

from .corpus import Corpus

SUMMARY_SCHEMA = """"summary": {
  "scope": [POINT, ...],            what the paper is about and what it sets out to do
  "data_and_codes": [POINT, ...],   instruments, data sets, codes, line lists, versions it uses
  "methods": [POINT, ...],
  "results": [POINT, ...],          main results, with the numbers the paper gives
  "comparisons": [POINT, ...],      what it compares with what, and the outcome
  "not_done": [POINT, ...],         what it explicitly does NOT do, fit, compare or claim
  "limitations": [POINT, ...],      limitations and caveats the authors state
  "status": [POINT, ...],           anything only proposed, planned or future (e.g. "will be implemented")
  "section_map": [{"section": "<heading as shown>", "about": "..."}]
}
where POINT = {"text": "a specific statement, with numbers where the paper gives them", "node_ids": ["...", ...]}"""


WRITER_FIELDS = ("status", "not_done", "limitations", "data_and_codes")


def summary_prompt(doc_id: str, paper: str) -> str:
    """A summary written from the paper alone, with no draft's claims in view."""
    return (
        "You are summarizing one astronomy paper. You read the whole paper. The summary will be "
        "given to a writer who may cite this paper, and used to check what drafts attribute to it. "
        "Be specific, with the numbers the paper gives, and tie every point to the node_ids that "
        "state it. Be thorough in not_done, limitations and status: the writer relies on them to "
        "avoid attributing to this paper what it does not do, does not claim or only plans. In "
        "data_and_codes give the exact versions, instruments and values the paper itself uses.\n"
        "- Use only this paper's text, never outside knowledge. Never use the reference list.\n\n"
        f"Return JSON only: {{{SUMMARY_SCHEMA}}}\n\n"
        f"=== THE PAPER ({doc_id}) ===\n{paper}\n=== END OF PAPER ==="
    )


def summarize(corpus: "Corpus", doc_id: str, llm_call: Callable[[str], dict | None], model: str) -> dict:
    """Write and save a claim-free summary of one paper. Raises ValueError if the model gives
    none, so a paper never silently goes without one."""
    parsed = llm_call(summary_prompt(doc_id, corpus.paper_text(doc_id))) or {}
    summary = parsed.get("summary") if isinstance(parsed, dict) else None
    if not isinstance(summary, dict) or not any(summary.get(f) for f in ("scope", "methods", "results")):
        raise ValueError(f"{doc_id}: the model returned no usable summary")
    corpus.save_summary(doc_id, summary, model, claim_free=True)
    return corpus.claim_free_summary(doc_id)


def writer_notes(
    corpus: "Corpus", doc_id: str, max_passages: int = 8, passage_chars: int = 800
) -> dict | None:
    """What the writer gets for a paper beyond its abstract, from its claim-free summary:
    the points under WRITER_FIELDS (paraphrase), and up to `max_passages` verbatim passages
    those points cite. Passages are taken one point at a time, cycling through the fields in
    WRITER_FIELDS order, each point giving its first node not yet taken. None without a
    claim-free summary."""
    s = corpus.claim_free_summary(doc_id)
    if not s:
        return None
    summ = s["summary"]
    points = {
        f: [p for p in summ.get(f) or [] if isinstance(p, dict) and p.get("text")] for f in WRITER_FIELDS
    }
    text = {nid: tx for nid, _, _, tx in corpus.nodes(doc_id)}
    picked: list[str] = []
    queues = {f: list(points[f]) for f in WRITER_FIELDS}
    while len(picked) < max_passages and any(queues.values()):
        for f in WRITER_FIELDS:
            if len(picked) >= max_passages or not queues[f]:
                continue
            p = queues[f].pop(0)
            nid = next((n for n in p.get("node_ids") or [] if n in text and n not in picked), None)
            if nid:
                picked.append(nid)
    passages = []
    for nid in picked:
        tx = " ".join(text[nid].split())
        passages.append(
            {"node_id": nid, "text": tx if len(tx) <= passage_chars else tx[: passage_chars - 1] + "…"}
        )
    return {"points": points, "passages": passages}
