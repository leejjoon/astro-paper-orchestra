"""Render machine-readable and author-facing citation reports."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .corpus import PROMPT_VERSION


class Stats:
    def __init__(self):
        self.calls = {"full": 0, "route": 0, "routed": 0}
        self.prompt_chars = {"full": 0, "route": 0, "routed": 0}
        self.seconds = 0.0


@dataclass
class CheckResult:
    rows: list[dict]
    model: str
    mode: str
    stats: Stats
    prompt_version: str | None = PROMPT_VERSION

    def write_report(
        self, path, *, tex_path="draft.tex", published=None, fixes=None, base_url="http://127.0.0.1:8000"
    ):
        """Write a Markdown report and its JSON sibling. Return counts by verdict."""
        return write_report(
            self.rows,
            published or {},
            str(tex_path),
            path,
            Path(path).with_suffix(".json"),
            self.model,
            base_url,
            self.mode,
            self.stats,
            fixes,
            prompt_version=self.prompt_version,
        )


ORDER = [
    "not_supported",
    "quote_not_found",
    "model_gave_no_verdict",
    "needs_full_read",
    "partially_supported",
    "no_fulltext",
    "author_checked",
    "supported",
    "names_only",
]


def _evidence_md(rows: list[dict], published: dict[str, dict], base_url: str) -> list[str]:
    L = [
        "",
        "## Supporting evidence",
        "",
        "For each citation: the draft sentence, then each quote from the cited paper with the section, "
        "paragraph id (papertrail node) and page it comes from. Quotes marked ✗ were not found in the "
        "paper's text. Grouped by draft section, in draft order.",
        "",
    ]
    last_sec = None
    for r in sorted(
        rows, key=lambda r: int(r["line"]) if str(r["line"]).isdigit() else 0
    ):  # stable: draft order
        if r["verdict"] in ("author_checked", "no_fulltext"):
            continue
        sec = r.get("draft_section") or "(before first section)"
        if sec != last_sec:
            L += [f"### {sec}", ""]
            last_sec = sec
        pub = published.get(r.get("doc_id") or "", {})
        link = f" · [papertrail]({base_url}/#answer={pub['id']})" if pub.get("id") else ""
        sent = re.sub(
            r"\\(?:sub)*section\*?\{(?:[^{}]|\{[^{}]*\})*\}|\\label\{[^}]*\}", "", r.get("sentence", "")
        )
        sent = re.sub(r"\s+", " ", sent).strip().replace("⟦", "**").replace("⟧", "**")
        L += [f"**{r['key']}** — line {r['line']} — *{r['verdict']}*{link}", "", f"> {sent}", ""]
        ev = r.get("evidence") or []
        if not ev:
            L += ["- (no quote given)", ""]
        for e in ev:
            where = ", ".join(
                x
                for x in (
                    f"§ {e['section']}" if e.get("section") else "",
                    f"node `{e.get('node_id')}`",
                    e.get("block_type") if e.get("block_type") not in (None, "", "paragraph") else "",
                    f"p. {e['page']}" if e.get("page") else "",
                )
                if x
            )
            mark = "" if e.get("quote_ok") else f" ✗ ({e.get('problem') or 'not found'})"
            L.append(f"- {where}{mark}: “{e.get('quote', '')}”")
        L.append("")
    return L


def write_report(
    rows: list[dict],
    published: dict[str, dict],
    tex_path: str,
    out_md: str,
    out_json: str,
    model: str,
    base_url: str,
    mode: str,
    stats: Stats,
    fixes: list[dict] | None = None,
    *,
    prompt_version: str | None = PROMPT_VERSION,
):
    with open(out_json, "w") as f:
        json.dump(
            {
                "tex": tex_path,
                "model": model,
                "prompt_version": prompt_version,
                "mode": mode,
                "stats": {
                    "calls": stats.calls,
                    "prompt_chars": stats.prompt_chars,
                    "seconds": round(stats.seconds),
                },
                "published": published,
                "rows": rows,
                "fixes": fixes or [],
            },
            f,
            indent=1,
            ensure_ascii=False,
        )
    counts = {v: sum(r["verdict"] == v for r in rows) for v in ORDER}
    reads = {k: sum(r.get("read") == k for r in rows) for k in ("full", "routed", "routed→full")}

    def cell(s):
        return (s or "").replace("|", "\\|").replace("\n", " ")

    L = [
        f"# Citation check: {os.path.basename(tex_path)}",
        "",
        f"Model: {model}. Mode: {mode}. Reads this run: "
        + ", ".join(f"{k} {v}" for k, v in reads.items() if v)
        + f" (cached: {sum(bool(r.get('cached')) for r in rows)}). Quotes were checked against "
        "the paper's text by script. Open a paper's link to see each verdict with clickable "
        "quotes in the papertrail reader (`papertrail serve --corpus <corpus>`). "
        "Routed reads are for re-checks; run a full read (`--mode full --fresh`) before submission.",
        "",
        "| verdict | count |",
        "|---|---|",
    ] + [f"| {v} | {c} |" for v, c in counts.items() if c]
    if fixes:
        L += [
            "",
            "## Proposed fixes",
            "",
            "Apply with `run_steps.py citefix --workdir <dir> --apply <id> ...`. Each proposal was "
            "re-checked with a full read of the cited paper.",
            "",
            "| id | line | key | kind | status | old → new |",
            "|---|---|---|---|---|---|",
        ]
        for f in fixes:
            L.append(
                f"| `{f['id']}` | {f['line']} | {f['key']} | {f['kind']} | {f['status']} | "
                f"{cell(f['old'])} → **{cell(f['new'])}** |"
            )
    numbered = [r for r in rows if r.get("numbers_not_in_paper")]
    if numbered:
        L += [
            "",
            "## Numbers not in the cited paper",
            "",
            "Numbers next to a citation that occur nowhere in the cited paper's text. Often this "
            "work's own value put inside a citation; sometimes only a different notation. Check "
            "each: state our own values as ours, and cite the paper only for what it says.",
            "",
            "| line | key | verdict | numbers | sentence |",
            "|---|---|---|---|---|",
        ]
        for r in sorted(numbered, key=lambda r: int(r["line"]) if str(r["line"]).isdigit() else 0):
            sent = re.sub(r"\s+", " ", r.get("sentence", "")).replace("⟦", "**").replace("⟧", "**")
            L.append(
                f"| {r['line']} | {r['key']} | {r['verdict']} | {', '.join(r['numbers_not_in_paper'])} "
                f"| {cell(sent)} |"
            )
    L += [
        "",
        "## All citations",
        "",
        "| line | key | verdict | read | what the draft attributes | explanation | open |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(
        rows, key=lambda r: (ORDER.index(r["verdict"]) if r["verdict"] in ORDER else 0, r["line"])
    ):
        pub = published.get(r.get("doc_id") or "", {})
        link = f"[answer]({base_url}/#answer={pub['id']})" if pub.get("id") else ""
        L.append(
            f"| {r['line']} | {r['key']} | **{r['verdict']}** | {r.get('read', '')} | "
            f"{cell(r['attributed_claim'])} | {cell(r['explanation'])} | {link} |"
        )
    L += _evidence_md(rows, published, base_url)
    with open(out_md, "w") as f:
        f.write("\n".join(L) + "\n")
    return counts


def rewrite_report(path, tex_path, tex, corpus, base_url, model, mode):
    """Refresh evidence locations without making model calls or publishing answers."""
    from .evidence import annotate_evidence

    prev = json.loads(path.read_text())
    rows = prev["rows"]
    annotate_evidence(rows, corpus, tex)
    stats = Stats()
    saved = prev.get("stats", {})
    for field in ("calls", "prompt_chars", "seconds"):
        if field in saved:
            setattr(stats, field, saved[field])
    result = CheckResult(
        rows, prev.get("model", model), prev.get("mode", mode), stats, prev.get("prompt_version")
    )
    result.write_report(
        path.with_suffix(".md"),
        tex_path=tex_path,
        published=prev.get("published"),
        base_url=base_url,
        fixes=prev.get("fixes"),
    )
    print(f">> Report rewritten from {path} (no reads, nothing published).")
    return result
