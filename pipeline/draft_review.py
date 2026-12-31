"""Assemble an offline review of the current draft without accepting or editing claims."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from citations.bibliography import bib_identities, changed_references, corpus_doc_id
from citations.corpus import PROMPT_VERSION
from citations.evidence import GOOD
from citations.manuscript import cite_occurrences, is_claim
from citations.report import ORDER

from . import drafting, verification
from .workspace import WorkspaceError, require

REVISE = ("partially_supported", "not_supported")


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkspaceError(f"Cannot read {path}. {exc}") from exc
    if not isinstance(data, dict):
        raise WorkspaceError(f"Expected a JSON object in {path}.")
    return data


def _opening(work, path, allowed, changed, gaps):
    """Only show links for an intact opening with the current selection and sources."""
    from .research import handoff_id, passage_file

    report_path = Path(work.lit_dir) / "literature_claims.json"
    if not report_path.exists():
        gaps.append("No opening evidence report. Check the Introduction and Related Work manually.")
        return []
    report = _read(report_path)
    if not report.get("ready"):
        gaps.append("The proposed opening was withheld. Review literature_claims.md before using it.")
        gaps.extend(report.get("issues", []))
        for claim in report.get("claims", []):
            gaps.extend(f"Withheld proposal · {claim['text']} · {issue}" for issue in claim["issues"])
        return []

    state = work.load_state().get("literature", {})
    try:
        if (
            allowed is None
            or not passage_file(work).exists()
            or state.get("selection") != handoff_id(work, allowed)
            or state.get("opening") != drafting.opening_id(work)
        ):
            raise WorkspaceError("Opening evidence changed. Rerun literature with the reviewed claims.")
        drafting.check_opening(work, path)
        if any(
            report["passages"][ref]["key"] in changed
            for claim in report["claims"]
            for ref in claim["evidence_ids"]
        ):
            raise WorkspaceError("Opening references changed. Check the draft bibliography before using the passages.")
    except (WorkspaceError, OSError, ValueError) as exc:
        gaps.append(str(exc))
        return []
    # A refined draft can have a different preamble. Never reuse template line numbers.
    return [
        {
            "section": row["section"],
            "kind": row["kind"],
            "text": row["text"],
            "passages": [{"id": ref, **report["passages"][ref]} for ref in row["evidence_ids"]],
        }
        for row in report["claims"]
    ]


def _library(work, path, occurrences, gaps):
    from .research import selection

    try:
        allowed = selection(work)
    except (WorkspaceError, OSError, ValueError) as exc:
        gaps.append(f"Cannot verify the paper selection. {exc}")
        allowed = None
    else:
        if allowed is None:
            gaps.append("No reviewed reading list. Check permission to cite each paper.")
        else:
            used = {row["key"] for row in occurrences}
            cited = {row["key"] for row in occurrences if is_claim(row)}
            for key in sorted(used - allowed.keys()):
                gaps.append(f"{key} is outside the approved selection. Review the reading list.")
            for key, entry in allowed.items():
                if entry["policy"] == "must_cite" and key not in cited:
                    gaps.append(f"{key} is required. Find a supported claim or revise the policy.")
    bib = path.with_name("references.bib")
    if not bib.is_file():
        gaps.append(f"Missing draft bibliography at {bib}.")
    identities = bib_identities(bib.read_text()) if bib.is_file() else {}
    selected = bib_identities(work.library_bib()) if allowed is not None else {}
    changed = changed_references(allowed or {}, identities, selected)
    return allowed, identities, changed


def _saved_rows(path, gaps):
    rows = defaultdict(list)
    if not path.is_file():
        gaps.append("No citation report is available for this draft.")
        return rows
    report = _read(path)
    if report.get("prompt_version") != PROMPT_VERSION:
        gaps.append("The citation prompt changed. Old verdicts are excluded.")
        return rows
    if not isinstance(report.get("rows"), list):
        raise WorkspaceError(f"Missing citation rows in {path}.")
    for row in report["rows"]:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("claim_id"), str)
            or not isinstance(row.get("explanation", ""), str)
            or not isinstance(row.get("evidence", []), list)
            or not all(isinstance(q, dict) for q in row.get("evidence", []))
            or not isinstance(row.get("numbers_not_in_paper", []), list)
            or not all(isinstance(n, str) for n in row.get("numbers_not_in_paper", []))
        ):
            raise WorkspaceError(f"Malformed citation row in {path}.")
        rows[row["claim_id"]].append(row)
    return rows


def _apply_verdict(result, item, rows, author_notes):
    """An occurrence must match exactly, even for reports covering a subset of keys."""
    if len(rows) != 1:
        return
    row = rows[0]
    if row.get("doc_id") != result["doc_id"] or any(row.get(k) != v for k, v in item.items()):
        result["explanation"] = "Citation context or paper changed."
        return
    verdict = row.get("verdict")
    if verdict not in ORDER:
        return
    if verdict == "author_checked":
        note = author_notes.get(item["key"])
        if not note or not row.get("explanation", "").endswith(": " + note):
            result["explanation"] = "Author confirmation changed. Review citecheck_author_checked.json."
            return
    quotes = row.get("evidence") or []
    verified = [q for q in quotes if q.get("quote_ok") is True and q.get("quote") and q.get("node_id")]
    if verdict in (*GOOD, "partially_supported") and (
        not result["doc_id"] or not verified or len(verified) != len(quotes)
    ):
        verdict = "quote_not_found"
    result.update(
        verdict=verdict,
        explanation=row.get("explanation", ""),
        evidence=verified,
        read=row.get("read", ""),
        numbers_not_in_paper=row.get("numbers_not_in_paper", []),
    )


def _citations(work, occurrences, report_path, allowed, identities, changed, gaps):
    if not occurrences:
        return []
    saved = _saved_rows(report_path, gaps)
    author_notes = verification._author_checked(work)
    results = []
    for item in occurrences:
        key = item["key"]
        identity = identities.get(key)
        if identity and identity.entry_hash:
            # Include the fallback identity in the exact saved-row comparison.
            item = {**item, "entry_hash": identity.entry_hash}
        entry = {} if key in changed else (allowed or {}).get(key, {})
        result = {
            **{k: item[k] for k in ("line", "key", "claim_id", "sentence", "section")},
            "doc_id": corpus_doc_id(identity.bibcode) if identity else None,
            "policy": entry.get("policy"),
            "title": entry.get("title"),
            "authors_note": entry.get("authors_note"),
            "verdict": "unchecked",
            "explanation": "",
            "evidence": [],
            "numbers_not_in_paper": [],
        }
        rows = saved.get(item["claim_id"], [])
        if not identity:
            gaps.append(f"Line {item['line']} · {key} is missing or duplicated in references.bib.")
        elif key in changed:
            gaps.append(f"Line {item['line']} · {key} differs from the approved bibliography.")
        elif len(rows) > 1:
            result["explanation"] = "Multiple saved verdicts have this claim ID."
        elif rows and "paper_binding" in rows[0] and rows[0]["paper_binding"] != identity.binding:
            result["explanation"] = "Bibliographic identity changed. Rerun citecheck."
        elif not rows and saved:
            result["explanation"] = "This citation has no matching verdict in the saved report."
        else:
            _apply_verdict(result, item, rows, author_notes)
        results.append(result)
    return results


def _status(row):
    if row["verdict"] in REVISE:
        return "review"
    if row["verdict"] == "author_checked":
        return "author_checked"
    if row["verdict"] not in GOOD:
        return "incomplete"
    return "review" if row["numbers_not_in_paper"] else "supported"


def _summary(counts):
    return " · ".join(
        f"{label} ({counts[key]})"
        for key, label in (
            ("measurements", "Numerical warnings"),
            ("review", "Citations to review"),
            ("incomplete", "Incomplete citations"),
            ("gaps", "Evidence gaps"),
            ("artifacts", "Possible leftovers"),
        )
    )


def markdown(data):
    counts = data["counts"]
    lines = [
        "# Draft evidence review",
        "",
        f"Draft · {data['draft']}",
        "",
        f"**{_summary(counts)}**",
        "",
        (
            "Check who made each measurement. A number on a cited line may belong to the author. "
            "A verified quotation can still refer to a different sample."
        ),
    ]

    def literal(text):
        lines.append("")
        lines.extend("    " + s for s in text.splitlines())
        lines.append("")

    lines += ["", "## Missing evidence and permissions", ""]
    lines.extend("- " + s for s in data["gaps"])
    if counts["incomplete"]:
        lines.append("- Run citecheck on the current draft after resolving missing texts or references.")
    if not counts["gaps"] and not counts["incomplete"]:
        lines.append("No gaps detected in the available records.")
    if data["artifacts"]:
        lines += ["", "## Possible draft leftovers", ""]
    for item in data["artifacts"]:
        lines.append(f"- Line {item['line']} · Inspect possible placeholder or repository reference.")
        literal(item["context"])

    lines += ["", "## Measurements", "", "Compared against", ""]
    lines.extend("- " + source for source in data["sources"])
    if not data["measurements"]:
        lines += ["", "No numerical discrepancies found."]
    for row in data["measurements"]:
        keys = ", ".join(row["citation_keys"])
        route = f"confirm ownership · {keys}" if keys else "check author records or add a source"
        lines += [
            "",
            f"**Line {row['line']} · {row['number']}** · {route}",
            "",
            row["review"],
        ]
        literal(row["context"])

    lines += ["", "## Literature claims"]
    if data["cite_report"]:
        lines += ["", f"Saved review · {data['cite_report']}"]
    if not data["citations"]:
        lines += ["", "No citation commands found in the draft."]
    for status, label in [
        ("review", "Check support or numbers"),
        ("incomplete", "Missing or unverified evidence"),
        ("author_checked", "Vouched for by the author"),
        ("supported", "Supported or named only"),
    ]:
        if not counts[status]:
            continue
        lines += ["", f"### {label} ({counts[status]})"]
        for row in data["citations"]:
            if row["status"] != status:
                continue
            lines += ["", f"**Line {row['line']} · {row['key']}** · {row['verdict']}"]
            if row.get("read"):
                lines[-1] += f" · {row['read']} read"
            if row["policy"]:
                lines += ["", f"{row['policy']} · {row['title']}"]
            if row["authors_note"]:
                literal(row["authors_note"])
            literal(row["sentence"])
            if row["explanation"]:
                lines.append(" ".join(row["explanation"].splitlines()))
            if row["numbers_not_in_paper"]:
                lines += [
                    "",
                    "Numbers absent from the paper · " + ", ".join(row["numbers_not_in_paper"]),
                ]
            for quote in row["evidence"]:
                location = quote.get("section") or "Paper"
                page = f" · page {quote['page']}" if quote.get("page") else ""
                lines += ["", f"{location} · {quote['node_id']}{page}"]
                literal(quote["quote"])

    if data["opening"]:
        lines += ["", "## Opening claims and source passages"]
    for claim in data["opening"]:
        lines += ["", f"**{claim['section']} · {claim['kind']}**"]
        literal(claim["text"])
        for passage in claim["passages"]:
            lines.append(f"{passage['key'] or 'Author'} · {passage['location']} · {passage['id']}")
            literal(passage["text"])
    return "\n".join(lines).rstrip() + "\n"


def review(work, *, tex=None, sources=None, cite_report=None):
    draft, text, materials, numbers, artifacts = verification.numerical_review(work, tex, sources)
    path = Path(draft)
    stem = path.with_suffix("")
    report_path = Path(cite_report) if cite_report else Path(f"{stem}_citecheck.json")
    if cite_report:
        require(report_path, "Supply an existing citecheck JSON report.")
    gaps = []
    occurrences = cite_occurrences(text, include_nocite=True)
    allowed, identities, changed = _library(work, path, occurrences, gaps)
    opening = _opening(work, path, allowed, changed, gaps)
    claims = list(filter(is_claim, occurrences))
    citations = _citations(work, claims, report_path, allowed, identities, changed, gaps)
    by_line = defaultdict(list)
    for row in citations:
        row["status"] = _status(row)
        by_line[row["line"]].append(row["key"])
    for item in numbers:
        item["citation_keys"] = by_line[item["line"]]
        # The standalone check advises running citecheck. Show its actual findings here.
        item["review"] = item.pop("issue")
    counts = Counter(row["status"] for row in citations)
    data = {
        "draft": draft,
        "cite_report": str(report_path) if report_path.is_file() else None,
        "sources": list(materials),
        "counts": {
            "measurements": len(numbers),
            "artifacts": len(artifacts),
            "gaps": len(gaps),
            **{k: counts[k] for k in ("review", "incomplete", "author_checked", "supported")},
        },
        "gaps": gaps,
        "measurements": numbers,
        "citations": citations,
        "opening": opening,
        "artifacts": artifacts,
    }
    md = Path(f"{stem}_review.md")
    js = Path(f"{stem}_review.json")
    work.backup("review-draft", [str(md), str(js)])
    md.write_text(markdown(data), encoding="utf-8")
    js.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(_summary(data["counts"]))
    print(f"Review {md}\n       {js}")
