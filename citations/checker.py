"""Check each citation using a full paper or summary-guided excerpts."""

import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .bibliography import bib_identities, corpus_doc_id
from .corpus import PROMPT_VERSION, Corpus
from .evidence import GOOD, annotate_evidence, reverify, verify
from .manuscript import cite_occurrences, probe_text
from .report import CheckResult, Stats
from .summaries import SUMMARY_SCHEMA

RULES = """Rules:
- Judge only the part of the sentence attributed to THIS paper. In a grouped citation \
(\\citep{A,B,C}) a paper need only support its share; say what that share is.
- "names_only": the citation only names or points to this paper, tool or dataset \
(e.g. "LBLRTM \\citep{X}", "the IAG atlas \\citep{Y}") and the sentence makes no claim \
about its content beyond what it is. Still quote the passage that shows the paper is that \
tool, dataset or work.
- "supported": the paper states or directly shows the attributed claim, and nothing in \
the paper qualifies it (e.g. a different code than the draft implies, a capability the \
paper says it lacks, something only proposed or planned, a number that differs).
- "partially_supported": part of the attributed claim is supported, or the paper says \
something weaker, narrower or different in a way an author should fix. Say exactly what.
- "not_supported": the paper does not say it (or contradicts it).
- Evidence: 1 to 4 quotes. Each quote must be copied character for character from the \
node text (you may drop markup like <sub>, * or _), at least 6 words long, and give the \
node_id it comes from. Never quote the reference list. For not_supported, quote the \
closest relevant passage if there is one, otherwise give no evidence. When a qualifying \
passage is the reason for partially_supported, quote it.
- Do not use knowledge from outside this paper's text."""

RESULT_SCHEMA = """{"claim_id": "...", "attributed_claim": "...", "verdict": "...", \
"explanation": "one or two sentences", "evidence": [{"node_id": "...", "quote": "..."}]}"""


def _claims_block(items: list[dict]) -> str:
    instructions = (
        "Return exactly one entry per claim_id. Copy each ID verbatim, without suffixes. "
        "For each ID, assess only the citation marked ⟦ ⟧ in its target sentence. "
        "Use the paragraph to resolve references. Other sentences and citations "
        "in it do not add claims to this ID."
    )
    return instructions + "\n\n" + "\n\n".join(
        f"claim_id: {o['claim_id']}\ncitation key: {o['key']} (the cited paper)\n"
        f"section of the draft: {o['section']}\n"
        f"target sentence: {o['sentence']}\n"
        f"paragraph for context only:\n{o['paragraph']}"
        for o in items
    )


def _full_prompt(doc_id: str, paper: str, items: list[dict], want_summary: bool) -> str:
    task = (
        "You are checking the citations in a draft astronomy paper against the full text "
        "of one cited paper. You read the whole paper. For each citation listed, decide what "
        "the draft attributes to this paper at that citation, and whether the paper supports it."
    )
    out = '{"results": [' + RESULT_SCHEMA + ", ...]" + (", " + SUMMARY_SCHEMA if want_summary else "") + "}"
    extra = (
        "\n\nAlso write a detailed summary of the paper for later checks of other "
        "citations: specific, with numbers, every point tied to the node_ids that state "
        "it. Be thorough in not_done, limitations and status: a later reader will rely "
        "on them to catch claims the paper does not make."
        if want_summary
        else ""
    )
    return (
        f"{task}\n\n{RULES}{extra}\n\nReturn JSON only: {out}\nwith one result for every "
        f"claim_id given.\n\n=== THE CITED PAPER ({doc_id}) ===\n{paper}\n=== END OF PAPER ===\n\n"
        f"=== CITATIONS TO CHECK ===\n{_claims_block(items)}"
    )


def _route_prompt(doc_id: str, summary: dict, sections: list[str], items: list[dict]) -> str:
    return (
        "You are routing a citation check. Below is a detailed summary of one cited paper (every "
        "point lists the node_ids that state it) and the list of its section headings. For each "
        "citation, pick the passages a checker must read: those that could SUPPORT the claim the "
        "draft attributes to this paper, and those that could QUALIFY OR CONTRADICT it (different "
        "code or data, something the paper does not do, a limitation, something only planned, a "
        "different number). Prefer whole sections when unsure.\n\n"
        'Return JSON only: {"routes": [{"claim_id": "...", "support_nodes": [...], '
        '"contrary_nodes": [...], "sections": ["<heading exactly as listed>", ...]}]}\n\n'
        f"=== SUMMARY OF {doc_id} ===\n{json.dumps(summary, ensure_ascii=False, indent=0)}\n\n"
        f"=== SECTION HEADINGS ===\n" + "\n".join(sections) + "\n\n"
        f"=== CITATIONS ===\n{_claims_block(items)}"
    )


def _routed_prompt(doc_id: str, excerpt: str, items: list[dict]) -> str:
    task = (
        "You are checking the citations in a draft astronomy paper against EXCERPTS of one "
        "cited paper: the passages most likely to support or qualify each claim, plus every "
        "passage on its scope limits, things not done, limitations and status. If the "
        'excerpts are not enough to decide, give the verdict "needs_full_read" (the whole '
        "paper will then be read)."
    )
    return (
        f'{task}\n\n{RULES}\n\nReturn JSON only: {{"results": [{RESULT_SCHEMA}, ...]}} with one '
        f"result for every claim_id given.\n\n=== EXCERPTS OF THE CITED PAPER ({doc_id}) ===\n"
        f"{excerpt}\n=== END OF EXCERPTS ===\n\n=== CITATIONS TO CHECK ===\n{_claims_block(items)}"
    )


_GUARD_FIELDS = ("not_done", "limitations", "status", "data_and_codes")


def _guard_nodes(summary: dict) -> set:
    out = set()
    for f in _GUARD_FIELDS:
        for p in summary.get(f) or []:
            if isinstance(p, dict):
                out.update(p.get("node_ids") or [])
    return out


class _VerdictCache:
    """Reuse only verifiable results at the requested reading depth."""

    def __init__(self, path, model, occurrences):
        self.path = Path(path)
        self.model = model
        self.entries = json.loads(self.path.read_text()) if self.path.exists() else {}
        # Older versions assigned the same claim ID to identical commands on one
        # line. Detect those before filtering, preserving unaffected cache entries.
        self.counts = Counter((o["line"], o["cite"], o["key"]) for o in occurrences)

    def _key(self, claim):
        fields = [
            PROMPT_VERSION,
            claim["section"],
            claim["paragraph"],
            claim["prev_sentence"],
            claim["sentence"],
            claim["key"],
            claim["doc_id"],
            self.model,
        ]
        return hashlib.sha1(json.dumps(fields).encode()).hexdigest()

    def lookup(self, claim, corpus, mode):
        key = self._key(claim)
        entry = self.entries.get(key)
        if not entry:
            return None
        if "paper_binding" in entry and entry["paper_binding"] != claim.get("paper_binding"):
            return None
        if mode == "full" and entry.get("read") not in ("full", "routed→full"):
            return None
        identity = (claim.get("line"), claim.get("cite"), claim["key"])
        if self.counts[identity] > 1 and not entry.get("distinct_occurrences"):
            return None
        result = reverify(corpus, claim["doc_id"], entry)
        if result is not None:
            self.entries[key] = result
            return {k: v for k, v in result.items() if k != "distinct_occurrences"}
        return None

    def store(self, claim, verdict):
        self.entries[self._key(claim)] = {
            **verdict, "distinct_occurrences": True, "paper_binding": claim.get("paper_binding"),
        }

    def save(self):
        with self.path.open("w") as f:
            json.dump(self.entries, f, indent=1, ensure_ascii=False)


def _missing_paper(claim, author_checked):
    if claim["key"] in author_checked:
        verdict = "author_checked"
        reason = "No full text; the authors take responsibility: " + author_checked[claim["key"]]
    else:
        verdict = "no_fulltext"
        reason = "No full text in the reference corpus (not an ADS paper, or not downloaded)."
    return {
        **claim,
        "verdict": verdict,
        "read": "",
        "attributed_claim": "",
        "explanation": reason,
        "evidence": [],
    }


@dataclass
class CitationChecker:
    """Check LaTeX against an open corpus using a prompt-to-dict model function."""

    corpus: Corpus
    llm: Callable[[str], dict | None]
    model: str
    cache_path: str | Path

    def check(
        self,
        tex: str,
        bib: str,
        *,
        mode="full",
        keys=None,
        extra_claims=None,
        fresh=False,
        author_checked=None,
        log=print,
        stats=None,
        sentence_filter=None,
    ) -> CheckResult:
        """Return verdicts with evidence, optionally accumulating stats across rechecks."""
        stats = stats or Stats()
        rows = self.check_rows(
            tex,
            bib,
            mode=mode,
            keys=keys,
            extra_claims=extra_claims,
            sentence_filter=sentence_filter,
            use_cache=not fresh,
            log=log,
            stats=stats,
            author_checked=author_checked,
        )
        annotate_evidence(rows, self.corpus, tex)
        return CheckResult(rows, self.model, mode, stats)

    def check_rows(
        self,
        tex,
        bib_text,
        mode="auto",
        keys=None,
        extra_claims=None,
        sentence_filter=None,
        use_cache=True,
        log=print,
        stats=None,
        author_checked=None,
    ):
        """Return raw verdicts for legacy reports and proposed-edit rechecks."""
        if mode not in ("full", "routed", "auto"):
            raise ValueError(f"Unknown reading mode: {mode}")
        stats = stats or Stats()
        t0 = time.monotonic()
        claims = cite_occurrences(tex)
        cache = _VerdictCache(self.cache_path, self.model, claims)
        claims.extend(extra_claims or [])
        if keys:
            claims = [o for o in claims if o["key"] in keys]
        if sentence_filter:
            probe = probe_text(sentence_filter)
            claims = [o for o in claims if probe in probe_text(o["sentence"])]

        identities = bib_identities(bib_text)
        by_doc = {}
        rows = []
        for claim in claims:
            identity = identities.get(claim["key"])
            bib = claim.get("bibcode") or (identity.bibcode if identity else None)
            doc_id = corpus_doc_id(bib)
            claim = {**claim, "bibcode": bib, "doc_id": doc_id}
            if identity:
                claim["paper_binding"] = identity.binding
            if identity and identity.entry_hash:
                claim["entry_hash"] = identity.entry_hash
            if not doc_id or not self.corpus.has(doc_id):
                rows.append(_missing_paper(claim, author_checked or {}))
                continue
            cached = cache.lookup(claim, self.corpus, mode) if use_cache else None
            if cached is not None:
                rows.append({**claim, **cached, "cached": True})
            else:
                by_doc.setdefault(doc_id, []).append(claim)

        for doc_id, items in by_doc.items():
            results = self._read_paper(doc_id, items, mode, stats, log)
            for claim in items:
                verdict = results.get(claim["claim_id"])
                if verdict:
                    cache.store(claim, verdict)
                else:
                    verdict = {
                        "verdict": "model_gave_no_verdict",
                        "read": "",
                        "attributed_claim": "",
                        "explanation": "The model returned no verdict for this citation; rerun "
                        "or check by hand.",
                        "evidence": [],
                    }
                rows.append({**claim, **verdict})
            cache.save()

        stats.seconds += time.monotonic() - t0
        assert len(rows) == len(claims), "every citation must get a row"
        return rows

    def _ask(self, kind, prompt, stats):
        stats.calls[kind] += 1
        stats.prompt_chars[kind] += len(prompt)
        return self.llm(prompt) or {}

    def _excerpts(self, doc_id, summary, items, stats):
        sections = list(dict.fromkeys(n[2] for n in self.corpus.nodes(doc_id)))
        routes = self._ask("route", _route_prompt(doc_id, summary, sections, items), stats)
        picks, selected = _guard_nodes(summary), set()
        for route in routes.get("routes") or []:
            if isinstance(route, dict):
                picks.update(route.get("support_nodes") or [])
                picks.update(route.get("contrary_nodes") or [])
                selected.update(route.get("sections") or [])
        keep = self.corpus.expand(doc_id, picks, selected)
        return self.corpus.paper_text(doc_id, only=keep)

    def _read_paper(self, doc_id, items, mode, stats, log):
        saved = self.corpus.summary(doc_id)
        summary = (saved or {}).get("summary")
        results = {}
        read = "full"
        if mode in ("routed", "auto") and summary:
            log(f"   routed read of {doc_id} for {len(items)} citation(s)")
            excerpt = self._excerpts(doc_id, summary, items, stats)
            reply = self._ask("routed", _routed_prompt(doc_id, excerpt, items), stats)
            for row in reply.get("results") or []:
                if isinstance(row, dict):
                    verdict = verify(self.corpus, doc_id, row)
                    if verdict["verdict"] in GOOD:
                        results[row.get("claim_id")] = {**verdict, "read": "routed"}
            items = [o for o in items if o["claim_id"] not in results]
            if not items:
                return results
            read = "routed→full"
            log(f"   escalating {len(items)} citation(s) of {doc_id} to a full read")
        else:
            log(f"   full read of {doc_id} for {len(items)} citation(s)")

        prompt = _full_prompt(doc_id, self.corpus.paper_text(doc_id), items, saved is None)
        reply = self._ask("full", prompt, stats)
        if saved is None and isinstance(reply.get("summary"), dict):
            self.corpus.save_summary(doc_id, reply["summary"], self.model)
        pending = {o["claim_id"] for o in items}
        for row in reply.get("results") or []:
            if isinstance(row, dict) and row.get("claim_id") in pending:
                results[row["claim_id"]] = {**verify(self.corpus, doc_id, row), "read": read}
        return results
