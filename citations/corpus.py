"""Read the Papertrail SQLite index and store summaries tied to the indexed text."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

# Earlier reports could reuse a verdict after the surrounding paragraph changed.
PROMPT_VERSION = "citecheck-v4"


SUMMARY_PROMPT_VERSION = "summary-v1"


class Corpus:
    def __init__(self, corpus_root: str):
        self.root = corpus_root
        self.db = sqlite3.connect(f"file:{os.path.join(corpus_root, 'data', 'kb.sqlite')}?mode=ro", uri=True)
        self.summary_dir = os.path.join(corpus_root, "summaries")

    def has(self, doc_id: str) -> bool:
        r = self.db.execute("SELECT has_fulltext FROM docs WHERE doc_id=?", (doc_id,)).fetchone()
        return bool(r and r[0])

    def nodes(self, doc_id: str) -> list[tuple[str, str, str, str]]:
        return self.db.execute(
            "SELECT node_id, block_type, coalesce(parent_title,''), text FROM nodes "
            "WHERE doc_id=? AND kind='leaf' AND block_type != 'reference' ORDER BY id",
            (doc_id,),
        ).fetchall()

    def node_meta(self, doc_id: str) -> dict[str, dict]:
        """node_id -> {section, block_type, page (1-based, None for EPUB)} for every node of a paper."""
        rows = self.db.execute(
            "SELECT node_id, block_type, coalesce(parent_title,''), page FROM nodes WHERE doc_id=?", (doc_id,)
        ).fetchall()
        return {
            n: {
                "section": s.strip("*").strip(),
                "block_type": b,
                "page": (pg + 1) if isinstance(pg, int) else None,
            }
            for n, b, s, pg in rows
        }

    def node_ids(self, doc_id: str) -> set:
        return {n[0] for n in self.nodes(doc_id)}

    def paper_text(self, doc_id: str, only: set | None = None) -> str:
        lines, last, skipped = [], None, False
        for nid, bt, parent, text in self.nodes(doc_id):
            if only is not None and nid not in only:
                skipped = True
                continue
            if parent != last or skipped:
                lines.append(f"\n## {parent}" + (" (excerpt)" if only is not None else ""))
                last, skipped = parent, False
            lines.append(f"[{nid}] ({bt}) {text}")
        return "\n".join(lines)

    def expand(self, doc_id: str, picks: set, sections: set, around: int = 2) -> set:
        """Picked nodes plus `around` neighbours in the same section, and whole picked sections."""
        nodes = self.nodes(doc_id)
        keep = set()
        for i, (nid, _, parent, _) in enumerate(nodes):
            if parent in sections:
                keep.add(nid)
            if nid in picks:
                for j in range(max(0, i - around), min(len(nodes), i + around + 1)):
                    if nodes[j][2] == parent:
                        keep.add(nodes[j][0])
        return keep

    def fingerprint(self, doc_id: str) -> str:
        h = hashlib.sha1()
        for nid, _, _, text in self.nodes(doc_id):
            h.update(f"{nid}\x00{text}\x00".encode())
        return h.hexdigest()[:16]

    # summaries
    def summary(self, doc_id: str) -> dict | None:
        """The saved summary, or None if there is none or the paper's text has changed since
        (e.g. it was re-converted), because its node_ids would then point at the wrong text."""
        path = os.path.join(self.summary_dir, f"{doc_id}.json")
        if not os.path.exists(path):
            return None
        s = json.loads(Path(path).read_text())
        return s if s.get("index_fingerprint") == self.fingerprint(doc_id) else None

    def claim_free_summary(self, doc_id: str) -> dict | None:
        """The saved summary only if it was written without any draft's claims in view
        (`summarize`); citecheck's own summaries are written while judging a draft."""
        s = self.summary(doc_id)
        return s if s and s.get("claim_free") else None

    def save_summary(self, doc_id: str, summary: dict, model: str, claim_free: bool = False) -> None:
        os.makedirs(self.summary_dir, exist_ok=True)
        valid = self.node_ids(doc_id)
        for field, points in summary.items():
            if isinstance(points, list):
                for p in points:
                    if isinstance(p, dict) and "node_ids" in p:
                        p["node_ids"] = [n for n in p.get("node_ids") or [] if n in valid]
        with open(os.path.join(self.summary_dir, f"{doc_id}.json"), "w") as f:
            json.dump(
                {
                    "doc_id": doc_id,
                    "model": model,
                    "prompt_version": SUMMARY_PROMPT_VERSION if claim_free else PROMPT_VERSION,
                    "claim_free": claim_free,
                    "index_fingerprint": self.fingerprint(doc_id),
                    "summary": summary,
                },
                f,
                indent=1,
                ensure_ascii=False,
            )

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def node_text(self, doc_id, node_id):
        row = self.db.execute(
            "SELECT text FROM nodes WHERE doc_id=? AND node_id=?", (doc_id, node_id)
        ).fetchone()
        return row[0] if row else None

    def all_texts(self, doc_id):
        return self.db.execute("SELECT node_id, text FROM nodes WHERE doc_id=?", (doc_id,))
