"""Adopt an existing manuscript's citation keys without rewriting its source."""

from pathlib import Path

from bibtexparser.customization import splitname
from bibtexparser.latexenc import latex_to_unicode

from citations.bibliography import bib_entry_texts, bib_identities, changed_references
from methods.literature_inputs import Policy, bib_entries, identifier
from methods.literature_library import Library, compatible_ids, title_id, writer_files

from .research import (
    check_citations,
    handoff_id,
    passage_file,
    prepare_library,
    read_json,
    reading_list,
    save_library,
    selection,
)
from .workspace import WorkspaceError, require


def _author_names(authors):
    """Compare ordered BibTeX names in both 'Given Family' and 'Family, Given' form."""
    names = []
    for author in authors:
        parts = splitname(latex_to_unicode(author), strict_mode=False)
        names.append(
            tuple(
                " ".join(parts.get(field, [])).casefold().replace(".", "")
                for field in ("von", "last", "jr", "first")
            )
        )
    return names


def _legacy_papers(work, bindings):
    citation_map = read_json(work.citation_map)
    if not isinstance(citation_map, dict):
        raise WorkspaceError("Expected a citation map keyed by BibTeX key.")
    bib = Path(work.lit_dir) / "references.bib"
    if not bib.is_file():
        bib = Path(work.latex) / "references.bib"
    require(bib, "Restore the previous bibliography before migrating.")
    text = bib.read_text()
    entries = bib_entry_texts(text)
    identities = bib_identities(text)
    extra_ids = {}
    for binding in bindings:
        key, _, raw = binding.partition("=")
        ref = identifier(raw)
        if key not in entries or not ref or key in extra_ids:
            raise WorkspaceError(f"Expected one --bind KEY=IDENTIFIER per existing key. Check {key!r}.")
        extra_ids[key] = ref

    library = Library({}, Policy(), "library-only", work.config["research_cutoff"])
    strings = {}
    for paper in bib_entries(bib, library.problems, strings=strings):
        key = paper["key"]
        if key not in identities or key in library.papers:
            raise WorkspaceError(f"Duplicate or unreadable BibTeX key {key} in {bib}.")
        row = citation_map.get(key, {})
        if not isinstance(row, dict) or row.get("citation_key", key) != key:
            raise WorkspaceError(f"Conflicting citation map key {key}.")
        for field in ("title", "abstract", "authors_note", "policy"):
            if row.get(field) is not None and not isinstance(row[field], str):
                raise WorkspaceError(f"Expected text in {key}.{field} in the citation map.")
        if row.get("title") and title_id(row) != title_id(paper):
            raise WorkspaceError(f"Conflicting titles for {key} in the citation map and bibliography.")
        if row.get("year") and paper["year"] and str(row["year"]) != paper["year"]:
            raise WorkspaceError(f"Conflicting years for {key}.")
        authors = row.get("authors", [])
        if not isinstance(authors, list) or any(
            not isinstance(name, str) or not name.strip() for name in authors
        ):
            raise WorkspaceError(f"Expected a list of authors for {key} in the citation map.")
        if authors and paper["authors"] and _author_names(authors) != _author_names(paper["authors"]):
            raise WorkspaceError(f"Conflicting authors for {key} in the citation map and bibliography.")
        if not paper["authors"]:
            paper["authors"] = authors
        ids = set(paper["ids"])
        for value in (row.get("doi"), row.get("bibcode"), row.get("arxiv"), extra_ids.get(key)):
            if not value:
                continue
            ref = identifier(str(value))
            if not ref or not compatible_ids([ref], ids):
                raise WorkspaceError(f"Conflicting identifier for {key}.")
            ids.add(ref)
        paper["ids"] = sorted(ids)
        paper["abstract"] = row.get("abstract") or paper["abstract"]
        source = {
            "origin": "legacy",
            "reason": f"Imported {key} from references.bib",
            "note": row.get("authors_note", ""),
        }
        matched = library.add(paper, source)
        if matched != key:
            raise WorkspaceError(f"Ambiguous legacy paper {key}. Check duplicate titles and identifiers.")
        saved = library.papers[key]
        saved["legacy_entry"] = {"fields": paper["entry"], "ids": paper["ids"], "text": entries[key]}
        if row.get("policy"):
            if row["policy"] not in {"must_cite", "may_cite", "excluded", "pending_review"}:
                raise WorkspaceError(f"Unknown legacy policy for {key}.")
            saved["explicit"] = row["policy"]
    if library.problems:
        raise WorkspaceError(" ".join(library.problems))
    missing = citation_map.keys() - library.papers.keys()
    if missing:
        raise WorkspaceError("Missing legacy bibliography entries for " + ", ".join(sorted(missing)))
    if not library.papers:
        raise WorkspaceError(f"No papers to migrate in {bib}.")
    return library.papers, strings


def _validate(work, previous, data, allowed, bib):
    for key, old in previous.items():
        current = data["papers"][key]
        if (
            title_id(old) != title_id(current)
            or old["year"] != current["year"]
            or (old["authors"] and _author_names(old["authors"]) != _author_names(current["authors"]))
        ):
            raise WorkspaceError(f"Resolve the conflicting author entry for {key} before migration.")
        if (
            old.get("explicit") in ("excluded", "pending_review", "must_cite")
            and old["explicit"] != current["policy"]
        ) or "conflicting policies" in current["issues"]:
            raise WorkspaceError(f"Resolve conflicting decisions for {key} before migration.")

    approved = bib_identities(bib)
    for path in dict.fromkeys(map(Path, (work.template, work.draft, work.latest_draft()))):
        if not path.is_file():
            continue
        used = check_citations(path.read_text(), allowed)
        if not used:
            continue
        refs = path.with_name("references.bib")
        require(refs, f"Restore the bibliography used by {path}.")
        changed = changed_references(used, bib_identities(refs.read_text()), approved)
        if changed:
            raise WorkspaceError(
                f"Resolve conflicting entries in {refs} for " + ", ".join(sorted(changed))
            )


def migrate_literature(work, *, apply=False, bind=()):
    """Preview by default. Adoption reuses offline review and never calls a provider."""
    if reading_list(work).exists():
        selection(work)
        print("Reading list already exists. Nothing changed. Use review-literature for edits.")
        return
    if "research" in work.load_state():
        raise WorkspaceError("Restore the missing reading list from history before continuing.")
    require(work.outline, "Restore the manuscript outline before migrating.")
    require(work.citation_map, "No previous citation map. Run research for a new workspace.")
    try:
        previous, strings = _legacy_papers(work, bind)
        prior = {
            "mode": "library-only",
            "outline": read_json(work.outline),
            "papers": previous,
            "legacy_strings": strings,
            "requests": [],
            "search_problems": [],
        }
        data = prepare_library(work, prior, review=True, migrate=True)
        allowed, bib = writer_files(data)
    except (OSError, ValueError) as exc:
        raise WorkspaceError(f"Cannot migrate the library. {exc}") from exc

    for key, paper in sorted(data["papers"].items()):
        ids = ", ".join(paper["ids"]) or "BibTeX only"
        decision = "eligible" if key in allowed else "withheld"
        aliases = [alias for alias in paper["aliases"] if alias != key]
        label = f"{key} (also {', '.join(aliases)})" if aliases else key
        print(f"{label}  {ids}  {paper['policy']} ({decision})  {paper['title']}")
        for issue in paper["issues"]:
            print(f"  {issue}")
    for problem in data["problems"]:
        print(problem)
    _validate(work, previous, data, allowed, bib)
    if not apply:
        print("Preview only. Check the keys and decisions, then repeat with --apply.")
        return

    grounded = passage_file(work).exists()
    binding = None if grounded else handoff_id(work, allowed)
    save_library(work, data, migrate=True)
    work.mark("literature", model="legacy import", selection=binding, opening=None)
    if grounded:
        print(
            "Passages present. Rerun literature --claims FILE to verify the opening before writing or refining."
        )
    else:
        print("Preserved the existing manuscript. Review its claims with review-draft.")
