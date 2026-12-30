"""Merge literature observations, apply author decisions and produce the writer's library."""

import hashlib
import re
from datetime import date

import bibtexparser
from bibtexparser.bibdatabase import BibDatabase

from .literature_inputs import identifier

MONTHS = {
    spelling: index
    for index, name in enumerate((
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    ), 1)
    for spelling in (name, name[:3], str(index), f"{index:02d}")
}
MONTHS["sept"] = 9


def _saved_catalog_publication(old):
    """Recover fallback fields from reading lists predating separate catalog dates."""
    if "catalog_publication" in old:
        return old["catalog_publication"]
    entry = old.get("entry") or {}
    # A saved year can also have been inferred from an author's date.
    if entry.get("date"):
        return {}
    return {"year": "" if entry.get("year") else old["year"], "date": old.get("date", "")}


def _resolve_publication(paper):
    """Rebuild effective fields from the current BibTeX and retained catalog observation."""
    entry = paper.get("entry") or {}
    catalog = paper.get("catalog_publication", {})
    explicit = entry.get("date", "")
    year = entry.get("year") or explicit[:4]
    fallback = catalog.get("date", "")
    # Catalogs may report online publication before the printed issue.
    # Only borrow a month for the same year when the author supplied none.
    if not year:
        year = catalog.get("year") or fallback[:4]
        if "month" not in entry:
            explicit = fallback
    elif "month" not in entry and (not explicit or explicit == year) and fallback.startswith(year + "-"):
        explicit = fallback
    paper["year"] = year
    paper["date"] = explicit


def publication_issue(paper, cutoff):
    """Check the supplied date components without rewriting the author's BibTeX."""
    year = paper["year"]
    explicit = paper.get("date", "")
    entry = paper.get("entry") or {}
    month = None
    if "month" in entry:
        token = entry["month"].strip().casefold()
        month = MONTHS.get(token.removesuffix(".") if token[:1].isalpha() else token)
        if month is None:
            return "invalid publication month"
    if explicit:
        match = re.fullmatch(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?", explicit)
        if not match:
            return "invalid publication date"
        explicit_year, explicit_month, day = match.groups()
        try:
            parsed = date(int(explicit_year), int(explicit_month or 1), int(day or 1))
        except ValueError:
            return "invalid publication date"
        if explicit_year != year or (explicit_month and month and month != parsed.month):
            return "conflicting publication dates"
        if explicit_month:
            month = parsed.month
    if not year:
        return "missing publication date"
    if not re.fullmatch(r"[0-9]{4}", year) or year == "0000":
        return "invalid publication year"
    if year == cutoff[:4] and month is None:
        return "unknown publication month in cutoff year"
    if year > cutoff[:4] or (month and f"{year}-{month:02d}" >= cutoff):
        return "cutoff conflict"
    return None


def catalog_paper(item):
    external = item.get("externalIds") or {}
    ids = {
        identifier(str(v))
        for v in (
            item.get("doi"),
            item.get("bibcode"),
            item.get("arxiv"),
            external.get("DOI"),
            external.get("ArXiv"),
        )
    }
    if item.get("paperId"):
        ids.add("s2:" + item["paperId"])
    publication = {"year": str(item.get("year") or ""), "date": item.get("publicationDate") or ""}
    return {
        "ids": sorted(ids - {None}),
        "title": (item.get("title") or "").strip(),
        **publication,
        "catalog_publication": publication,
        "authors": [author["name"] for author in item.get("authors") or [] if author.get("name")],
        "abstract": item.get("abstract") or "",
        "venue": item.get("venue") or "",
    }


def title_id(paper):
    return re.sub(r"[\W_]+", "", paper["title"].casefold())


def compatible_ids(a, b):
    for prefix in ("doi:", "ads:", "arxiv:", "s2:"):
        left = {i for i in a if i.startswith(prefix)}
        right = {i for i in b if i.startswith(prefix)}
        if left and right and left.isdisjoint(right):
            return False
    return True


def unique_add(items, value):
    if value and value not in items:
        items.append(value)


def generated_key(paper):
    base = paper["ids"][0] if paper["ids"] else title_id(paper) + paper["year"]
    return "ref" + hashlib.sha256(base.encode()).hexdigest()[:12]


def automatic_selection(queries, title, abstract):
    """Require evidence for one current search. Never pool unrelated queries."""
    if not queries:
        return "pending_review", "No current topic search returned this paper."
    if not abstract.strip():
        return "pending_review", "No abstract available to assess this search result."

    def tokens(text):
        return set(re.findall(r"\w{4,}", text))

    title_words, abstract_words = tokens(title), tokens(abstract)
    summary = {word.casefold() for word in abstract_words}
    combined = summary | {word.casefold() for word in title_words}
    misses = []
    for query in queries:
        words = tokens(query)
        terms = {w.casefold() for w in words} - {"with", "from", "that", "this", "using", "what"}
        if not terms:
            misses.append(f"“{query}” has no usable terms of four or more characters.")
            continue
        # Mixed-case searches often name an instrument or survey explicitly.
        # A generic phrase in another field should not substitute for that name.
        names = {w for w in words if w.isupper() and w.casefold() in terms}
        if names and not query.isupper():
            repeated = names & title_words & abstract_words
            if repeated:
                match = ", ".join(sorted(repeated))
                return (
                    "may_cite",
                    f"Automatic selection for “{query}”. {match} in title and abstract.",
                )
            expected = ", ".join(sorted(names))
            misses.append(
                f"“{query}” needs an exact match in both title and abstract ({expected})."
            )
            continue

        shared = terms & combined
        in_abstract = terms & summary
        matches = ", ".join(sorted(shared)) or "none"
        detail = (
            f"“{query}” matched {len(shared)}/{len(terms)} terms ({matches}), "
            f"{len(in_abstract)} in the abstract."
        )
        if len(in_abstract) >= 2 and 2 * len(shared) > len(terms):
            return "may_cite", "Automatic selection. " + detail
        misses.append(detail + " Need a majority overall and at least two in the abstract.")
    return "pending_review", "Insufficient search evidence. " + " ".join(misses)


def check_exclusions(policy, papers, problems=(), *, before_discovery=False):
    """Only catalog identifiers and generated keys can first appear in a search."""
    known = {name for p in papers.values() for name in p["aliases"] + p["ids"]}
    for name, rule in policy.papers.items():
        if rule.policy != "excluded" or name in known:
            continue
        if before_discovery and (
            name.startswith(("doi:", "arxiv:", "ads:", "s2:"))
            or re.fullmatch(r"ref[0-9a-f]{12}", name)
        ):
            continue
        raise ValueError(
            f"Unresolved exclusion key {name}. Check the reading list and citation_policy.yaml. "
            + " ".join(problems)
        )


class Library:
    def __init__(self, previous, policy, mode, cutoff, *, review=False):
        self.previous = previous
        self.policy = policy
        self.mode = mode
        self.cutoff = cutoff
        self.problems = []
        self.evidence_warnings = []
        self.papers = {}
        self.changes = []
        self.active = set()
        # Preserve identities and past discoveries, but recompute author membership and
        # current decisions from the input files. Previously excluded identities stay known.
        for key, old in previous.items():
            self.papers[key] = {
                **old,
                "catalog_publication": _saved_catalog_publication(old),
                "author": False,
                "required": False,
                "placement": "",
                "pdf": "",
                "sources": [s for s in old["sources"] if s["origin"] != "author"],
                "issues": [i for i in old["issues"] if review and i == "ambiguous identity"],
                "aliases": old["aliases"].copy(),
                "current_search": old["current_search"] if review else [],
            }

    def _author_matches(self, paper, matches, direct):
        """Resolve a previous BibTeX key without rebinding its evidence to a new work."""
        requested = paper["key"]
        ids = set(paper["ids"])
        owners = [k for k, p in self.papers.items() if requested in p["aliases"]]
        if not owners:
            # A fresh key and different identifier distinguish a replacement
            # from a retired entry even if their titles coincide.
            if ids and not direct:
                matches = [
                    k for k in matches
                    if k in self.active or not self.papers[k].get("entry")
                    or compatible_ids(ids, self.papers[k]["ids"])
                ]
            return matches, direct

        owner = owners[0]
        old = self.papers[owner]
        hint = "Verify the identifiers or give the replacement a fresh BibTeX key and review its policy."
        if len(owners) != 1 or not compatible_ids(ids, old["ids"]):
            raise ValueError(f"Conflicting identifiers for {requested}. {hint}")
        if direct or owner in self.active or not old.get("entry"):
            return matches, direct
        if matches and matches != owners:
            raise ValueError(
                f"Conflicting citation key {requested}. Title matches {', '.join(matches)}. "
                "Check the reading list and use the existing key for the same paper."
            )
        # Without a shared strong ID, allow one title or year correction on
        # an otherwise stable record. Do not restore an ID the author removed.
        title_changed = title_id(old) != title_id(paper)
        old_year = old["entry"].get("year") or old["entry"].get("date", "")[:4]
        year_changed = old_year != paper["year"]
        if not old_year and paper["year"] == old["year"]:
            # The author supplied the year already established by the catalog.
            year_changed = False
        if old["ids"] and (title_changed or year_changed):
            raise ValueError(f"No shared identifier for {requested}. {hint}")
        if title_changed or year_changed:
            if old["authors"] != paper["authors"] or (
                title_changed and (year_changed or not old["year"] or not old["authors"])
            ):
                raise ValueError(f"Conflicting citation key {requested}. {hint}")
            # Only the corrected entry may supply its abstract and date.
            for field in ("abstract", "date"):
                old[field] = paper.get(field, "")
            old["catalog_publication"] = {}
            old.pop("abstract_source", None)
            return owners, True
        return matches, direct

    def add(self, paper, source):
        if not paper["year"] and paper.get("date"):
            paper = {**paper, "year": paper["date"][:4]}
        ids = set(paper["ids"])
        matches = [k for k, p in self.papers.items() if ids.intersection(p["ids"])]
        direct = bool(matches)
        if not direct:
            matches = [k for k, p in self.papers.items() if title_id(p) == title_id(paper)]
        requested = paper.get("key")
        if requested and source["origin"] == "author" and paper.get("entry"):
            matches, direct = self._author_matches(paper, matches, direct)
        if len(matches) > 1 or any(
            not compatible_ids(ids, self.papers[k]["ids"])
            or (
                not direct
                and paper["year"]
                and self.papers[k]["year"]
                and paper["year"] != self.papers[k]["year"]
            )
            for k in matches
        ):
            self.problems.append(
                f"Ambiguous identity for {paper['title']} ({', '.join(sorted(ids))})"
            )
            for k in matches:
                unique_add(self.papers[k]["issues"], "ambiguous identity")
            return None
        if matches:
            key = matches[0]
        else:
            key = requested or generated_key(paper)
            if any(key in other["aliases"] for other in self.papers.values()):
                raise ValueError(f"Conflicting citation key {key}. Resolve the author inputs.")
            self.papers[key] = {
                **paper,
                "catalog_publication": paper.get("catalog_publication", {}),
                "key": key,
                "aliases": [key],
                "sources": [],
                "issues": [],
                "author": False,
                "required": False,
                "placement": "",
                "pdf": "",
                "current_search": [],
            }
        self.active.add(key)
        current = self.papers[key]
        if observed := paper.get("catalog_publication"):
            saved = current.get("catalog_publication", {})
            if observed["date"] or (observed["year"] and not saved.get("date")):
                current["catalog_publication"] = observed
        if requested:
            if any(requested in p["aliases"] and k != key for k, p in self.papers.items()):
                raise ValueError(f"Conflicting citation key {requested}")
            unique_add(current["aliases"], requested)
        current["ids"] = sorted(set(current["ids"]) | ids)
        unique_add(current["sources"], source)
        if source["origin"] == "search":
            unique_add(current["current_search"], source["query"])
        if source["origin"] == "author":
            if not current["author"]:
                if paper.get("abstract", "").strip() and paper["abstract"] != current["abstract"]:
                    current.pop("abstract_source", None)
                    current["abstract"] = paper["abstract"]
                for field in ("title", "entry", "authors", "venue"):
                    if paper.get(field):
                        current[field] = paper[field]
            current["author"] = True
            current["required"] |= paper.get("required", False)
            if paper.get("placement"):
                current["placement"] = paper["placement"]
            if paper.get("pdf"):
                current["pdf"] = paper["pdf"]
        if not current["abstract"].strip() and paper.get("abstract", "").strip():
            current["abstract"] = paper["abstract"]
        for name in ("venue", "authors"):
            if not current.get(name) and paper.get(name):
                current[name] = paper[name]
        # The next catalog result can match by title and year in this same run.
        _resolve_publication(current)
        return key

    def select(self, enrich=None):
        check_exclusions(self.policy, self.papers, self.problems)
        unused = set(self.policy.papers)
        for key, p in self.papers.items():
            old = self.previous.get(key, {})
            # A migrated bibliography remains a local source on later reviews.
            if any(s["origin"] == "legacy" for s in p["sources"]):
                p["author"] = True
            names = set(p["aliases"] + p["ids"])
            unused -= names
            rules = [self.policy.papers[n] for n in sorted(names) if n in self.policy.papers]
            decisions = {r.policy for r in rules if r.policy}
            if len(decisions) > 1:
                p["issues"].append("conflicting policies")
            # Keep an explicit author decision even when a subsequent search omits a paper.
            explicit = min(decisions) if decisions else old.get("explicit")
            p["explicit"] = explicit
            if p["required"] and explicit and explicit != "must_cite":
                p["issues"].append("conflicting mandatory reference and policy")
            p["sections"] = list(
                dict.fromkeys(
                    [sec for rule in rules for sec in rule.sections]
                    + [s["section"] for s in p["sources"] if s.get("section")]
                )
            )
            notes = [s["note"] for s in p["sources"] if s.get("note")]
            notes.extend(rule.note for rule in rules if rule.note)
            p["notes"] = list(dict.fromkeys(notes))
            if not p["author"] and (self.mode == "library-only" or not p["sources"]):
                p["issues"].append("outside current author library")
            _resolve_publication(p)
            if issue := publication_issue(p, self.cutoff):
                p["issues"].append(issue)
            excluded = explicit == "excluded" or (
                not explicit
                and p["author"]
                and not p["required"]
                and self.policy.default == "excluded"
            )
            if (
                enrich
                and key in self.active
                and not p["issues"]
                and not p["abstract"].strip()
                and not excluded
            ):
                enrich(p)
            if p["required"]:
                default = "must_cite"
                reason = "Required by the author library"
            elif p["author"]:
                default = self.policy.default
                reason = "Author library default"
            elif self.mode == "automatic":
                default, reason = automatic_selection(
                    p["current_search"], p["title"], p["abstract"]
                )
            else:
                default = "pending_review"
                reason = "Awaiting author review"
            p["policy"] = explicit or default
            p["decision_reason"] = "Explicit author decision" if explicit else reason
            p["eligible"] = p["policy"] in ("must_cite", "may_cite") and not p["issues"]
            if p["required"] or p["policy"] == "must_cite":
                if not p["eligible"]:
                    self.problems.append(f"{key}: mandatory citation blocked")
                elif not p["abstract"] and not p["pdf"]:
                    self.evidence_warnings.append(f"{key}: mandatory citation needs supporting evidence")
            if old:
                for field in (
                    "title",
                    "year",
                    "policy",
                    "eligible",
                    "issues",
                    "aliases",
                    "sections",
                    "notes",
                    "abstract_source",
                ):
                    if old.get(field) != p.get(field):
                        self.changes.append(f"{key} {field}: {old.get(field)} → {p.get(field)}")
            else:
                self.changes.append(f"{key} added ({p['policy']})")
        for name in sorted(unused):
            self.problems.append(f"Unresolved policy key {name}")


def writer_files(data):
    papers = data["papers"]
    database = BibDatabase()
    # Imported entries retain their original macro references across reviews.
    database.strings.update(data.get("legacy_strings", {}))
    preserved = []
    citation_map = {}
    for key, p in sorted(papers.items()):
        if not p["eligible"]:
            continue
        ids = dict(i.split(":", 1) for i in p["ids"])
        entry = dict(p.get("entry") or {})
        if not entry:
            entry = {"ENTRYTYPE": "article", "title": p["title"], "year": p["year"]}
            if p["authors"]:
                entry["author"] = " and ".join(p["authors"])
            if p["venue"]:
                entry["journal"] = p["venue"]
        entry["ID"] = key
        if "doi" in ids:
            entry.setdefault("doi", ids["doi"])
        if "ads" in ids:
            entry.setdefault("adsurl", "https://ui.adsabs.harvard.edu/abs/" + ids["ads"])
        if "arxiv" in ids:
            entry.setdefault("eprint", ids["arxiv"])
            entry.setdefault("archiveprefix", "arXiv")
        original = p.get("legacy_entry")
        if original and original["fields"] == p["entry"] and original["ids"] == p["ids"]:
            # Identifier-free keys use the byte-level identity of the entry.
            preserved.append(original["text"])
        else:
            database.entries.append(entry)
        citation_map[key] = {
            "citation_key": key,
            "title": p["title"],
            "authors": p["authors"],
            "year": int(p["year"]),
            "venue": p["venue"],
            "abstract": p["abstract"],
            "policy": p["policy"],
            "sections": p["sections"],
            "placement": p["placement"],
            "authors_note": "\n".join(p["notes"]),
        }
        if "abstract_source" in p:
            citation_map[key]["abstract_source"] = p["abstract_source"]
    bib = bibtexparser.dumps(database)
    if preserved:
        bib += "\n\n".join(preserved) + "\n"
    return citation_map, bib
