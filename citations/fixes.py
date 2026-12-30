"""Propose, recheck and selectively apply manuscript edits."""

import hashlib
from collections.abc import Callable

from .evidence import GOOD
from .manuscript import probe_text

FIX_PROMPT = """A citation in a draft astronomy paper is not fully supported by the cited paper. \
Propose the smallest edit to the draft that makes the citation accurate. You may only:
  "narrow": weaken or narrow the sentence so it claims no more than the evidence shows;
  "move_citation": move the citation to the part of the sentence the paper does support;
  "drop_citation": remove this citation from the sentence (if other citations or the \
draft's own results carry the claim).
Never add a statement about the cited paper that is not in the verified quotes below. Keep \
the author's style and LaTeX. "old" must be copied exactly from the paragraph and must be \
long enough to occur only once (usually the whole sentence or clause); "new" replaces it.

Return JSON only: {"kind": "narrow|move_citation|drop_citation", "old": "...", "new": "...", \
"rationale": "one sentence"}"""


def propose_fixes(
    rows: list[dict], tex: str, llm_call, recheck: Callable[[str, str], list[dict]], log=print
) -> list[dict]:
    """For each flagged row: a proposed edit, re-checked with a full read of the new sentence."""
    fixes = []
    for r in rows:
        if r["verdict"] not in ("not_supported", "partially_supported", "quote_not_found"):
            continue
        quotes = (
            "\n".join(f'- [{e["node_id"]}] "{e["quote"]}"' for e in r["evidence"] if e["quote_ok"])
            or "(none)"
        )
        prompt = (
            f"{FIX_PROMPT}\n\nCitation key: {r['key']}\nVerdict: {r['verdict']}\n"
            f"What the draft attributes: {r['attributed_claim']}\nWhy: {r['explanation']}\n"
            f"Verified quotes from the cited paper:\n{quotes}\n\n"
            f"Paragraph (the citation is inside ⟦ ⟧):\n{r['paragraph']}"
        )
        p = llm_call(prompt) or {}
        fid = hashlib.sha1(f"{r['claim_id']}|{p.get('old')}".encode()).hexdigest()[:8]
        fix = {
            "id": fid,
            "line": r["line"],
            "key": r["key"],
            "verdict": r["verdict"],
            "kind": p.get("kind"),
            "old": p.get("old") or "",
            "new": p.get("new") or "",
            "rationale": p.get("rationale", ""),
            "status": "",
            "recheck": [],
        }
        if fix["kind"] not in ("narrow", "move_citation", "drop_citation") or not fix["old"]:
            fix["status"] = "no usable proposal"
        elif tex.count(fix["old"]) != 1:
            fix["status"] = f"'old' occurs {tex.count(fix['old'])} times in the draft"
        else:
            new_tex = tex.replace(fix["old"], fix["new"])
            probe = max(probe_text(fix["new"]).split("\x00"), key=len)[:60]
            log(f"   re-checking proposed fix {fid} ({r['key']}, line {r['line']})")
            checked = recheck(new_tex, probe)
            fix["recheck"] = [
                {"key": c["key"], "verdict": c["verdict"], "explanation": c["explanation"]} for c in checked
            ]
            if not checked and fix["kind"] == "drop_citation" and "\\cite" not in fix["new"]:
                fix["status"] = "passes (no citation left in the sentence)"
            else:
                fix["status"] = (
                    "passes"
                    if checked and all(c["verdict"] in GOOD for c in checked)
                    else "does not pass the re-check"
                )
        fixes.append(fix)
    return fixes


def apply_fixes(tex: str, fixes: list[dict], ids: list[str]) -> tuple[str, list[str]]:
    done = []
    for f in fixes:
        if f["id"] in ids:
            if tex.count(f["old"]) != 1:
                raise ValueError(f"fix {f['id']}: 'old' no longer occurs exactly once")
            tex = tex.replace(f["old"], f["new"])
            done.append(f["id"])
    missing = set(ids) - set(done)
    if missing:
        raise ValueError(f"unknown fix ids: {sorted(missing)}")
    return tex, done
