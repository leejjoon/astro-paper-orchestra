"""Publish evidence and summaries to the Papertrail reader."""

import json
import subprocess

from .corpus import Corpus


def answer_payloads(rows: list[dict]) -> dict[str, dict]:
    """One papertrail answer payload per cited paper (results = its citations)."""
    out: dict[str, dict] = {}
    for r in rows:
        if not r.get("doc_id") or r["verdict"] == "no_fulltext":
            continue
        cites, marks = [], []
        for e in r["evidence"]:
            if e["quote_ok"]:
                n = len(cites) + 1
                cites.append({"id": n, "doc_id": r["doc_id"], "node_id": e["node_id"]})
                marks.append(f'> "{e["quote"]}" [{n}]')
        answer = (
            f"**{r['verdict'].replace('_', ' ')}** (model said: {r.get('model_verdict', r['verdict'])}; "
            f"read: {r.get('read') or '-'})\n\n"
            f"**Draft, line {r['line']}:** {r['attributed_claim']}\n\n{r['explanation']}\n\n"
            + "\n\n".join(marks)
        )
        bad = [e for e in r["evidence"] if not e["quote_ok"]]
        if bad:
            answer += "\n\nQuotes that could not be verified: " + "; ".join(
                f"node {e['node_id']}: {e['problem']}" for e in bad
            )
        res = {"question": f"{r['key']} at line {r['line']}", "answer": answer, "citations": cites}
        out.setdefault(r["doc_id"], {"results": []})["results"].append(res)
    return out


def summary_payload(corpus: Corpus, doc_id: str) -> dict | None:
    s = corpus.summary(doc_id)
    if not s:
        return None
    cites, parts = [], []
    for field, points in s["summary"].items():
        if not isinstance(points, list) or not points or field == "section_map":
            continue
        parts.append(f"**{field.replace('_', ' ')}**")
        for p in points:
            if not isinstance(p, dict):
                continue
            marks = []
            for nid in p.get("node_ids") or []:
                cites.append({"id": len(cites) + 1, "doc_id": doc_id, "node_id": nid})
                marks.append(f"[{len(cites)}]")
            parts.append(f"- {p.get('text', '')} {' '.join(marks)}")
    return {
        "results": [
            {
                "question": f"Summary of {doc_id} (for citation checks)",
                "answer": "\n".join(parts),
                "citations": cites,
            }
        ]
    }


def publish(
    payloads: dict[str, dict],
    corpus_root: str,
    papertrail_python: str,
    helper: str,
    tmp_path: str,
    title_prefix: str = "Citation check",
) -> dict[str, dict]:
    with open(tmp_path, "w") as f:
        json.dump(payloads, f, ensure_ascii=False)
    r = subprocess.run(
        [papertrail_python, "-I", helper, corpus_root, tmp_path, title_prefix], capture_output=True, text=True
    )
    if r.returncode != 0:
        raise RuntimeError(f"papertrail publish failed: {r.stderr[-2000:]}")
    lines = r.stdout.strip().splitlines()
    if not lines:
        raise RuntimeError("Papertrail returned no publication receipt.")
    receipt = json.loads(lines[-1])
    if not isinstance(receipt, dict) or not all(
        isinstance(value, dict) and value.get("id") for value in receipt.values()
    ):
        raise RuntimeError("Invalid Papertrail publication receipt.")
    return receipt


def publish_results(rows, corpus, papertrail_python, helper, stem):
    """Store answers and return links independently of summary publication."""
    return publish(
        answer_payloads(rows), corpus.root, papertrail_python, helper, stem + "_citecheck_payloads.json"
    )


def publish_summaries(rows, corpus, papertrail_python, helper, stem):
    """Publish each available paper summary once."""
    from pathlib import Path

    directory = Path(corpus.summary_dir)
    summaries = {}
    for doc in {r["doc_id"] for r in rows if r.get("doc_id") and r["verdict"] != "no_fulltext"}:
        if not (directory / f"{doc}.published").exists():
            payload = summary_payload(corpus, doc)
            if payload:
                summaries[doc] = payload
    if summaries:
        done = publish(
            summaries, corpus.root, papertrail_python, helper, stem + "_summary_payloads.json", "Summary"
        )
        for doc, value in done.items():
            (directory / f"{doc}.published").write_text(value["id"] + "\n")
