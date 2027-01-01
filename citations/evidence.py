"""Verify quoted passages and annotate claims with evidence locations and numerical discrepancies."""

import html
import re
import unicodedata

from .corpus import Corpus
from .manuscript import draft_sections, sentence_spans

VERDICTS = ("supported", "partially_supported", "not_supported", "names_only")
GOOD = ("supported", "names_only")
MIN_QUOTE_WORDS = 6


def _norm(s: str, tag: str = "") -> str:
    """tag="" joins inline markup (H<sub>2</sub>O -> h2o); tag=" " keeps table cells apart;
    tag="fn" also drops footnote markers (unsupervised<sup>1</sup> deep -> unsupervised deep)."""
    if tag == "fn":
        s, tag = re.sub(r"<sup>[\s\d,*\u2020\u2021\u00a7]+</sup>", "", s or ""), ""
    s = html.unescape(re.sub(r"<[^>]+>", tag, s or ""))
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"[*_`]", "", s)
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"\$|\\[a-zA-Z]+|[{}]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def check_quote(corpus: Corpus, doc_id: str, node_id: str, quote: str) -> tuple[bool, str]:
    text = corpus.node_text(doc_id, node_id)
    if text is None:
        return False, "node does not exist"
    variants = [(_norm(quote, tag), tag) for tag in ("", " ", "fn")]
    if all(len(q.split()) < MIN_QUOTE_WORDS for q, _ in variants):
        return False, f"quote shorter than {MIN_QUOTE_WORDS} words"
    variants = [(q, tag) for q, tag in variants if len(q.split()) >= MIN_QUOTE_WORDS]
    if any(q in _norm(text, tag) for q, tag in variants):
        return True, ""
    for nid, text in corpus.all_texts(doc_id):
        if any(q in _norm(text, tag) for q, tag in variants):
            return False, f"quote found in node {nid}, not {node_id}"
    return False, "quote not found in the paper"


def reverify(corpus: Corpus, doc_id: str, res: dict) -> dict | None:
    """Re-check a cached verdict's quotes against the current index. A quote that moved to
    another node (the paper was re-converted) gets the new node_id; if a verified quote can
    no longer be found, return None so the citation is read again."""
    evidence = []
    for e in res.get("evidence") or []:
        ok, why = check_quote(corpus, doc_id, e["node_id"], e.get("quote", ""))
        m = re.match(r"quote found in node (\S+), not", why)
        if not ok and m:
            e = {**e, "node_id": m.group(1)}
            ok, why = True, ""
        if e.get("quote_ok") and not ok:
            return None
        evidence.append({**e, "quote_ok": ok, "problem": why})
    out = {**res, "evidence": evidence}
    mv = res.get("model_verdict", res.get("verdict"))
    if mv in ("supported", "partially_supported", "names_only"):  # same rule as verify
        out["verdict"] = mv if evidence and all(e["quote_ok"] for e in evidence) else "quote_not_found"
    return out


def verify(corpus: Corpus, doc_id: str, r: dict) -> dict:
    verdict = r.get("verdict") if r.get("verdict") in VERDICTS else "needs_full_read"
    evidence = []
    for e in r.get("evidence") or []:
        ok, why = check_quote(corpus, doc_id, str(e.get("node_id", "")), str(e.get("quote", "")))
        evidence.append(
            {
                "node_id": str(e.get("node_id", "")),
                "quote": e.get("quote", ""),
                "quote_ok": ok,
                "problem": why,
            }
        )
    model_verdict = verdict
    if verdict in ("supported", "partially_supported", "names_only"):
        if not evidence or not all(e["quote_ok"] for e in evidence):
            verdict = "quote_not_found"
    return {
        "verdict": verdict,
        "model_verdict": model_verdict,
        "attributed_claim": r.get("attributed_claim", ""),
        "explanation": r.get("explanation", ""),
        "evidence": evidence,
    }


_NUM = re.compile(r"(?<![\w.\\])(\d+(?:\.\d+)?)")


def _plain_numbers(text: str) -> set:
    """Numbers in text, LaTeX markup removed: '45{,}000' -> 45000; years and single digits skipped."""
    t = re.sub(r"\\(?:label|ref|eqref|[cC]ref|cite\w*)\*?(?:\[[^\]]*\])*\{[^}]*\}", " ", text)
    t = re.sub(r"\\(?:mathrm|text|rm|mathit)\{([^}]*)\}", r"\1", t)
    t = t.replace("{,}", "").replace("{}", "")
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    return {
        m for m in _NUM.findall(t) if not re.fullmatch(r"(19|20)\d\d", m) and len(m.replace(".", "")) >= 2
    }


def cited_clause(sentence: str) -> str:
    """The part of a citing sentence that speaks about the cited paper: the citation's own
    bracket note, the clause before it (back to ';', '(' or a 'whose'/'which') and a few
    words after it (up to ';' or ')'). `sentence` marks the citation with ⟦ ⟧."""
    if "⟦" not in sentence or "⟧" not in sentence:
        return sentence
    i, j = sentence.index("⟦"), sentence.index("⟧")
    note = " ".join(re.findall(r"\[([^\]]*)\]", sentence[i + 1 : j]))
    before, after = sentence[:i], sentence[j + 1 :]
    b = max(before.rfind(";"), before.rfind("("), before.rfind(", whose"), before.rfind(" which"))
    pre = before[b + 1 :] if b >= 0 else before
    m = re.search(r"[;)]|, (?:while|whereas|and we|we)\b", after)
    post = after[: m.start()] if m else after
    return " ".join([note, " ".join(pre.split()[-25:]), " ".join(post.split()[:15])])


def flag_numbers(rows: list[dict], corpus: Corpus) -> int:
    """Set row["numbers_not_in_paper"]: numbers in the cited clause that occur nowhere in the
    cited paper's full text. A hint for review, not a verdict: the clause may also hold this
    work's own results. Rows without full text are skipped. Returns how many rows are flagged."""
    paper_nums: dict[str, set] = {}
    flagged = 0
    for r in rows:
        doc = r.get("doc_id")
        if not doc or not corpus.has(doc):
            continue
        if doc not in paper_nums:
            text = " ".join(n[3] for n in corpus.nodes(doc))
            # any digit run counts on the paper's side ("v3.1", "R=40000"), so only real absences flag
            paper_nums[doc] = set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(\d),(\d{3})", r"\1\2", text)))
        miss = sorted(_plain_numbers(cited_clause(r.get("sentence", ""))) - paper_nums[doc])
        if miss:
            r["numbers_not_in_paper"] = miss
            flagged += 1
        else:
            r.pop("numbers_not_in_paper", None)
    return flagged


def annotate_verbatim(evidence: dict, node_text: str | None) -> None:
    """Bind literal excerpts for export and complete sentences for numerical review."""
    evidence.pop("literal_quote", None)
    evidence.pop("verbatim_sentence", None)
    quote = evidence.get("quote")
    if evidence.get("quote_ok") is not True or not node_text or not isinstance(quote, str):
        return
    # check_quote tolerates markup, case differences and fragments. Those
    # transformations can change units or remove a condition on a measurement.
    text = " ".join(node_text.split())
    quote = " ".join(quote.split())
    if not quote:
        return
    if quote in text:
        evidence["literal_quote"] = quote
    if not quote.endswith((".", "!", "?")):
        quote += "."
    spans = sentence_spans(text)
    # Keep the general citation splitter permissive. For numerical review,
    # "134 mag. in simulations" must not end a claim at the abbreviation,
    # even when the saved quote includes the rest of the node.
    ends = {
        end for _, end in spans
        if end == len(text) or (text[end] == " " and text[end + 1:end + 2].isupper())
    }
    for start, end in spans:
        if start == end or end not in ends or (start and start not in ends):
            continue
        if text[start] == " ":
            start += 1
        if start + len(quote) in ends and text.startswith(quote, start):
            evidence["verbatim_sentence"] = text[start:end]
            return


def annotate_evidence(rows: list[dict], corpus: Corpus, tex: str) -> None:
    """Add the draft section to each row and the cited paper's section/page to each evidence quote."""
    secs = draft_sections(tex)
    meta_cache: dict[str, dict] = {}
    for r in rows:
        line = int(r["line"]) if str(r.get("line", "")).isdigit() else 0
        r["draft_section"] = next((s for l, s in reversed(secs) if l <= line), "")
        doc = r.get("doc_id")
        if not doc:
            for e in r.get("evidence", []):
                annotate_verbatim(e, None)
            continue
        if doc not in meta_cache:
            meta_cache[doc] = corpus.node_meta(doc)
        for e in r.get("evidence", []):
            m = meta_cache[doc].get(e.get("node_id"), {})
            annotate_verbatim(e, corpus.node_text(doc, e.get("node_id")) if m else None)
            e["section"], e["block_type"], e["page"] = (
                m.get("section", ""),
                m.get("block_type", ""),
                m.get("page"),
            )
    flag_numbers(rows, corpus)
