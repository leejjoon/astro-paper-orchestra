"""Research and review a bibliography without generating manuscript prose."""

import hashlib
import json
import re
import time
from pathlib import Path

import requests
import yaml

from citations.records import compatible_ids
from methods.literature_inputs import author_records, input_files, load_policy
from methods.literature_library import (
    Library,
    catalog_paper,
    check_exclusions,
    writer_files,
)
from utils import step_problems

from .workspace import WorkspaceError, require


def read_json(path):
    return json.loads(Path(path).read_text())


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def fingerprint(work):
    digest = hashlib.sha256(work.config["research_cutoff"].encode())
    for path in [Path(work.outline), *input_files(Path(work.materials))]:
        digest.update(str(path.relative_to(work.root)).encode())
        with path.open("rb") as handle:
            digest.update(hashlib.file_digest(handle, "sha256").digest())
    return digest.hexdigest()


def reading_list(work):
    return Path(work.lit_dir) / "reading_list.json"


class Catalog:
    """Record each request, including empty, truncated and failed searches."""

    def __init__(self, library, frozen=None, enrich_abstracts=None):
        self.library = library
        self.requests = []
        self.frozen = read_json(frozen) if frozen is not None else None
        if frozen is not None and not isinstance(self.frozen, dict):
            raise WorkspaceError("Expected a frozen catalog object.")
        self.backend = "fixture"
        self.last_request = {}
        self.unavailable = set()
        self.resolved = set()
        self.enrichment_problems = []
        self.providers = []
        if self.frozen is None:
            from utils.scholar_utils import (
                ADS_API_TOKEN,
                LIT_SEARCH_BACKEND,
                S2_API_KEY,
            )

            self.backend = LIT_SEARCH_BACKEND
            available = {"ads": ADS_API_TOKEN, "s2": S2_API_KEY}
        else:
            available = self.frozen.get("enrichment", {})
            if not isinstance(available, dict):
                raise WorkspaceError("Expected frozen enrichment pages by provider.")
            available = {name: True for name in available}
        if enrich_abstracts:
            self.providers = [
                name
                for name in ("ads", "s2")
                if enrich_abstracts in ("ads-first", name) and available.get(name)
            ]
            if not self.providers:
                raise WorkspaceError(
                    "No enrichment provider available. Check the selected credentials or frozen enrichment pages."
                )

    def page(self, backend, kind, query):
        if self.frozen is not None:
            pages = (
                self.frozen["enrichment"][backend] if kind == "enrichment" else self.frozen[kind]
            )
            page = pages[query]
            if not isinstance(page, list):
                raise ValueError("No result page")
            return page, False

        from utils.scholar_utils import CATALOG_DELAYS, catalog_records

        if backend in self.last_request:
            elapsed = time.monotonic() - self.last_request[backend]
            time.sleep(max(0, CATALOG_DELAYS[backend] - elapsed))
        self.last_request[backend] = time.monotonic()
        operation = "identifier" if kind == "enrichment" else kind
        return catalog_records(operation, query, backend=backend)

    def fetch(self, kind, query, *, backend=None, **context):
        backend = backend or self.backend
        problems = self.enrichment_problems if kind == "enrichment" else self.library.problems
        request = dict(
            origin=kind, query=query, backend=backend, cutoff=self.library.cutoff, **context
        )
        log = dict(request, keys=[])
        self.requests.append(log)
        try:
            page, truncated = self.page(backend, kind, query)
            records = [catalog_paper(item) for item in page if item]
            if any(not isinstance(p["abstract"], str) for p in records):
                raise ValueError("Invalid catalog abstract")
        except (
            requests.RequestException,
            LookupError,
            TypeError,
            AttributeError,
            ValueError,
        ) as exc:
            log["status"] = "failed"
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in (401, 403, 429):
                self.unavailable.add(backend)
            detail = f"HTTP {code}" if code else type(exc).__name__
            log["error"] = detail
            problem = f"{backend} {kind} failed for {query} ({detail})"
            problems.append(problem)
            if kind != "enrichment":
                step_problems.error("research", problem)
            return []
        log["status"] = "ok" if records else "no_matches"
        if truncated or len(records) != len(page):
            log["status"] = "incomplete"
            problems.append(f"Incomplete results for {query}")
        result = []
        for rank, paper in enumerate(records, 1):
            if (not paper["title"] and kind != "enrichment") or not paper["ids"]:
                log["status"] = "incomplete"
                problems.append(f"Unresolved candidate {rank} for {query}")
                continue
            reason = f"{backend} result {rank} for {query}"
            if kind == "citation":
                reason = f"Reference {rank} of {context['referrer']}"
            source = dict(request, rank=rank, identifiers=paper["ids"], reason=reason)
            result.append((paper, source))
        return result

    def enrich(self, paper):
        """Only copy the abstract. Never promote a lookup to a discovery or update identity."""
        refs = [ref for ref in paper["ids"] if ref.startswith("doi:")]
        if len(refs) != 1:
            return
        ref = refs[0]
        failed = []
        for provider in self.providers:
            if provider == self.backend and ref in self.resolved:
                # The author identifier lookup already returned this record without an abstract.
                continue
            if provider in self.unavailable:
                self.requests.append(
                    {
                        "origin": "enrichment",
                        "backend": provider,
                        "query": ref,
                        "keys": [paper["key"]],
                        "cutoff": self.library.cutoff,
                        "status": "skipped_unavailable",
                    }
                )
                failed.append(provider)
                continue
            results = self.fetch("enrichment", ref, backend=provider)
            log = self.requests[-1]
            log["keys"].append(paper["key"])
            if log["status"] == "failed":
                failed.append(provider)
                continue
            if log["status"] == "no_matches":
                continue
            if len(results) != 1 or log["status"] != "ok":
                log["status"] = "ambiguous"
                self.enrichment_problems.append(f"{provider} ambiguous abstract lookup for {ref}")
                break
            match, _ = results[0]
            dois = [i for i in match["ids"] if i.startswith("doi:")]
            if dois != [ref] or not compatible_ids(paper["ids"], match["ids"]):
                log["status"] = "conflict"
                self.enrichment_problems.append(f"{provider} conflicting identifiers for {ref}")
                break
            abstract = match["abstract"].strip()
            if not abstract:
                log["status"] = "no_abstract"
                continue
            paper["abstract"] = abstract
            paper["abstract_source"] = {
                "backend": provider,
                "query": ref,
                "identifiers": match["ids"],
                "frozen": self.frozen is not None,
            }
            break
        if failed:
            report = step_problems.warning if paper["abstract"].strip() else step_problems.error
            report("research", f"Abstract lookup unavailable for {ref} via {', '.join(failed)}")

    def lookup(self, ref):
        found = self.fetch("identifier", ref)
        log = self.requests[-1]
        if len(found) != 1 or ref not in found[0][0]["ids"] or log["status"] != "ok":
            status = "ambiguous" if found else "unresolved"
            if found:
                log["status"] = status
                log["candidates"] = [paper for paper, _ in found]
            self.library.problems.append(f"{status} identifier {ref}")
            return None
        self.resolved.add(ref)
        return found[0][0]

    def discover(self, kind, query, **context):
        for paper, source in self.fetch(kind, query, **context):
            key = self.library.add(paper, source)
            if key:
                self.requests[-1]["keys"].append(key)
            else:
                self.requests[-1]["status"] = "ambiguous"
                self.requests[-1].setdefault("candidates", []).append(paper)


def markdown(data):
    lines = [
        "# Reading list",
        "",
        f"Mode **{data['mode']}** · Published before {data['cutoff']}",
        "",
        "Edit raw_materials/citation_policy.yaml and run review-literature to apply decisions.",
        "Citation permission does not establish evidence for a claim.",
    ]
    for label in ("problems", "changes"):
        if data[label]:
            lines.extend(["", "## " + label.title(), *["- " + item for item in data[label]]])
    lines.extend(["", "## Searches and lookups"])
    for lookup in data["requests"]:
        purpose = lookup.get("section") or lookup.get("referrer") or lookup["origin"]
        lines.append(f"- {lookup['status']} · {lookup['query']} · {lookup['backend']} · {purpose}")
    for key, p in sorted(data["papers"].items()):
        state = "eligible" if p["eligible"] else "withheld"
        lines.extend(
            [
                "",
                f"## {key} · {p['policy']} · {state}",
                "",
                f"**{p['title']}** ({p['year'] or 'undated'}) · {', '.join(p['authors']) or 'authors unknown'}",
                "",
                f"- Decision · {p['decision_reason']}",
                f"- Identifiers · {', '.join(p['ids']) or key}",
                f"- Local full text · {p['pdf'] or 'no PDF supplied'}",
                f"- Suggested sections · {', '.join(p['sections']) or 'unassigned'}",
            ]
        )
        lines.extend("- Review · " + issue for issue in p["issues"])
        lines.extend("- Author note · " + note for note in p["notes"])
        if source := p.get("abstract_source"):
            label = "frozen" if source["frozen"] else "live"
            lines.append(f"- Abstract · {source['backend']} ({label}) · {source['query']}")
        for s in p["sources"]:
            lines.append(
                " · ".join(filter(None, ["- " + s["origin"], s["reason"], s.get("section")]))
            )
            if s.get("question"):
                lines.append("  - " + s["question"])
        if p["abstract"]:
            lines.extend(["", p["abstract"]])
    return "\n".join(lines) + "\n"


def discover(catalog, outline, query, follow):
    from methods.literature_tasks import search_tasks

    tasks = search_tasks(outline)
    tasks.extend(
        {"section": "Introduction", "focus": q, "context": "Author request"} for q in query
    )
    for task in tasks:
        catalog.discover("search", task["focus"], section=task["section"], question=task["context"])
    for key in follow:
        paper = catalog.library.papers.get(key)
        if not paper or not paper["ids"]:
            raise WorkspaceError(f"Cannot follow {key}. Supply a library identifier.")
        ids = dict(i.split(":", 1) for i in paper["ids"])
        order = ("ads", "doi", "arxiv") if catalog.backend == "ads" else ("doi", "arxiv", "s2")
        ref = next((f"{k}:{ids[k]}" for k in order if k in ids), paper["ids"][0])
        catalog.discover("citation", ref, referrer=key)


def legacy_workspace(work):
    return (
        not reading_list(work).exists()
        and "research" not in work.load_state()
        and Path(work.citation_map).is_file()
        and any(input_files(Path(work.materials)))
    )


MIGRATION_HINT = (
    "Existing citation map without a reading list. Preview key migration with "
    "migrate-literature --workdir WORK, then repeat with --apply after review."
)


def research(
    work, *, mode=None, follow=(), query=(), frozen=None, review=False, enrich_abstracts=None
):
    require(work.outline, "Run outline first.")
    path = reading_list(work)
    if legacy_workspace(work):
        raise WorkspaceError(MIGRATION_HINT)
    if review:
        require(path, "Run research first.")
    previous = read_json(path) if path.exists() else {}
    data = prepare_library(
        work, previous, mode=mode, follow=follow, query=query, frozen=frozen,
        review=review, enrich_abstracts=enrich_abstracts,
    )
    save_library(work, data)


def prepare_library(
    work, previous, *, mode=None, follow=(), query=(), frozen=None, review=False,
    enrich_abstracts=None, migrate=False,
):
    """Reconcile author records and policy without changing workspace files."""
    mode = mode or previous.get("mode", "assisted")
    if mode == "library-only" and (follow or query):
        raise WorkspaceError("Library-only mode does not allow discovery.")
    cutoff = work.config["research_cutoff"]
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", cutoff or ""):
        raise WorkspaceError("Expected a research cutoff in YYYY-MM format.")
    stamp = fingerprint(work)
    outline = read_json(work.outline)
    if review and previous["outline"] != outline:
        raise WorkspaceError("Outline changed. Run research again.")
    folder = Path(work.materials)
    try:
        policy = load_policy(folder)
        library = Library(previous.get("papers", {}), policy, mode, cutoff, review=review)
        catalog = None if review else Catalog(library, frozen, enrich_abstracts)

        def lookup(ref):
            if review:
                for p in previous["papers"].values():
                    if ref in p["ids"]:
                        return {
                            k: p[k]
                            for k in (
                                "ids",
                                "title",
                                "authors",
                                "year",
                                "date",
                                "abstract",
                                "venue",
                                "key",
                            )
                        }
                message = f"Unresolved identifier {ref}."
                library.problems.append(message if migrate else message + " Run research to look it up.")
                return None
            return catalog.lookup(ref)

        for paper in author_records(folder, lookup, library.problems):
            section = {"intro": "Introduction", "body": "Body"}.get(
                paper.get("placement"), paper.get("placement", "")
            )
            key = library.add(
                paper,
                {
                    "origin": "author",
                    "reason": paper["source"],
                    "identifiers": paper["ids"],
                    "section": section,
                    "note": paper.get("note", ""),
                },
            )
            if key and catalog:
                for request in catalog.requests:
                    if request["query"] in paper["ids"] and key not in request["keys"]:
                        request["keys"].append(key)
        before_search = len(library.problems)
        if not review and mode != "library-only":
            check_exclusions(policy, library.papers, library.problems, before_discovery=True)
            discover(catalog, outline, query, follow)
        search_problems = (
            previous["search_problems"] if review else library.problems[before_search:]
        )
        before_selection = len(library.problems)
        library.select(enrich=catalog.enrich if catalog and catalog.providers else None)
        if catalog:
            search_problems.extend(catalog.enrichment_problems)
        library.problems[before_search:before_selection] = search_problems
        if migrate and library.problems:
            raise ValueError(
                "Resolve library conflicts before migration. For a missing catalog ID, "
                "verify its paper and pass --bind KEY=IDENTIFIER. " + " ".join(library.problems)
            )
        library.problems = list(dict.fromkeys(library.problems + library.evidence_warnings))
    except (ValueError, yaml.YAMLError) as exc:
        raise WorkspaceError(f"Check the library inputs. {exc}") from exc

    return {
        "mode": mode,
        "cutoff": cutoff,
        "fingerprint": stamp,
        "outline": outline,
        "requests": previous["requests"] if review else catalog.requests,
        "papers": library.papers,
        "legacy_strings": previous.get("legacy_strings", {}),
        "problems": library.problems,
        "changes": library.changes,
        "search_problems": search_problems,
    }


def save_library(work, data, *, migrate=False):
    path = reading_list(work)
    papers = data["papers"]
    citation_map, bib = writer_files(data)
    if data["fingerprint"] != fingerprint(work):
        raise WorkspaceError("Library inputs changed during discovery. Run research again.")
    if migrate:
        work.backup("migrate-literature", [work.lit_dir, work.state_path])
    else:
        work.backup("research", [work.lit_dir])
    path.parent.mkdir(exist_ok=True)
    for name, text in (
        ("citation_map.json", dump(citation_map)),
        ("references.bib", bib),
        ("reading_list.md", markdown(data)),
        (path.name, dump(data)),
    ):
        target = path.parent / name
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(text)
        temp.replace(target)
    work.mark("research", mode=data["mode"], eligible=len(citation_map), papers=len(papers))
    print(
        f"{len(citation_map)} of {len(papers)} papers eligible. "
        f"Review decisions and any problems in {path.with_suffix('.md')}"
    )


def selection(work):
    """Prevent stale or manually expanded writer inputs from bypassing author decisions."""
    path = reading_list(work)
    if not path.exists():
        if legacy_workspace(work):
            raise WorkspaceError(MIGRATION_HINT)
        if "research" in work.load_state() or any(input_files(Path(work.materials))):
            raise WorkspaceError("Run research before writing or refining with a library.")
        return None
    data = read_json(path)
    if data["fingerprint"] != fingerprint(work):
        raise WorkspaceError("Library inputs changed. Run research or review-literature first.")
    # Reading lists created before exclusion validation could contain a
    # warning and still export the very reference the author meant to block.
    try:
        check_exclusions(load_policy(Path(work.materials)), data["papers"])
    except (ValueError, yaml.YAMLError) as exc:
        raise WorkspaceError(f"Check the library inputs. {exc}") from exc
    allowed, bib = writer_files(data)
    require(work.citation_map, "Run review-literature to rebuild the citation map.")
    require(path.parent / "references.bib", "Run review-literature to rebuild the bibliography.")
    if (
        allowed != read_json(work.citation_map)
        or bib != (path.parent / "references.bib").read_text()
    ):
        raise WorkspaceError("Generated library changed. Run review-literature to rebuild it.")
    return allowed


def passage_file(work):
    return Path(work.materials) / "literature_passages.json"


def handoff_id(work, allowed):
    if allowed is None:
        return None
    inputs = [allowed, read_json(work.outline)]
    if passage_file(work).exists():
        inputs.extend(Path(p).read_text() for p in (passage_file(work), work.idea, work.log))
    return hashlib.sha256(dump(inputs).encode()).hexdigest()


def check_citations(text, allowed, *, final=False):
    from citations.manuscript import cite_occurrences, is_claim

    occurrences = cite_occurrences(text, include_nocite=True)
    used = {item["key"] for item in occurrences}
    unknown = used - allowed.keys()
    if unknown:
        raise WorkspaceError("Citations outside the selection: " + ", ".join(sorted(unknown)))
    if final:
        cited = {item["key"] for item in occurrences if is_claim(item)}
        for key, paper in allowed.items():
            if paper["policy"] == "must_cite" and key not in cited:
                step_problems.warning(
                    "write: unmet mandatory citation",
                    f"{key}: review evidence before adding this citation.",
                )
    return used


def grounded_opening(work, agent, outline, papers, claims):
    from pydantic import ValidationError

    from methods import literature_claims as grounding

    folder = Path(work.lit_dir)
    context = agent.context_files
    try:
        sources = grounding.evidence(
            read_json(passage_file(work)),
            papers,
            context["idea.md"],
            context["experimental_log.md"],
            work.config["idea_filename"],
            work.config["experimental_log_filename"],
        )
        grounding.reviewed_sections(context["template.tex"])
        draft = read_json(claims) if claims else agent.draft_claims(outline, sources, papers)
        latex, review = grounding.render(context["template.tex"], draft, sources, papers)
    except ValidationError as exc:
        first = exc.errors(include_input=False)[0]
        raise WorkspaceError(
            f"Invalid literature input at {first['loc']} ({first['msg']})."
        ) from exc
    except (OSError, ValueError) as exc:
        raise WorkspaceError(f"Check the literature passages and claims. {exc}") from exc
    (folder / "literature_draft.json").write_text(dump(draft))
    (folder / "literature_claims.json").write_text(dump(review))
    (folder / "literature_claims.md").write_text(grounding.markdown(review))
    if latex is None:
        step_problems.error(
            "literature",
            "Candidate withheld. Review literature_claims.md and revise literature_draft.json.",
        )
    return latex


def write_introduction(work, agent, allowed, claims=None):
    """Use the reviewed map for both section suggestions and the Introduction prompt."""
    from methods.agents.literature_review_agent import PaperData

    outline = read_json(work.outline)
    registry = {}
    for key, entry in allowed.items():
        sections = list(entry["sections"])
        for section in outline.get("section_plan", []):
            if section["section_title"] in sections:
                sections.extend(
                    f"{section['section_title']} - {sub['subsection_title']}"
                    for sub in section["subsections"]
                )
        if not sections and entry["placement"] != "body":
            sections.append("Introduction")
        registry[key] = PaperData(
            citation_key=key,
            title=entry["title"],
            year=entry["year"],
            venue=entry["venue"],
            abstract=entry["abstract"],
            authors=entry["authors"],
            citation_count=0,
            found_in_section=sections[0] if sections else "must_cite",
            found_in_sections=sections,
            seed_section=entry["placement"] or None,
            reason=entry["authors_note"],
            policy=entry["policy"],
        )
    outline = agent._inject_citations_into_outline(outline, registry)
    papers = [p for p in registry.values() if p.seed_section != "body"]
    check_citations(agent.context_files["template.tex"], allowed)
    if passage_file(work).exists():
        eligible = {p.citation_key: allowed[p.citation_key] for p in papers}
        latex = grounded_opening(work, agent, outline, eligible, claims)
        if latex is None:
            return False
    else:
        latex = agent._synthesize_content(outline, papers, work.config["research_cutoff"])
    if not latex:
        raise WorkspaceError("The Introduction writer returned no text.")
    check_citations(latex, allowed)
    Path(work.lit_outline).write_text(dump(outline))
    (Path(work.lit_dir) / "updated_template.tex").write_text(latex)
    return True
