"""Run numerical checks, full-text acquisition and citation checks in a workspace."""

import json
import os
import os.path as osp
import shutil
import time
from pathlib import Path

from citations import CitationChecker, Corpus
from citations.bibliography import corpus_doc_id
from citations.fixes import propose_fixes as propose_edits
from citations.publish import publish_results, publish_summaries
from citations.report import rewrite_report
from citations.summaries import WRITER_FIELDS, summarize

from .runner import report
from .workspace import REPO_DIR, Workspace, WorkspaceError, require


def numerical_review(work, tex, sources):
    """Read the same draft and source set for both local review commands."""
    from utils.factcheck import (
        artifact_check,
        check,
        figure_captions,
        figure_pdf_text,
    )

    from .figure_sources import panel_observations, panel_text
    from .figures import review_inputs

    work.load_config()
    tex_path = osp.abspath(tex) if tex else work.latest_draft()
    require(tex_path, "Nothing to check yet; run `write` first or pass --tex.")
    extra = sources or []
    sources = {}
    for path in [work.idea, work.log] + [osp.abspath(x) for x in extra]:
        require(path, "Source file not found.")
        with open(path, encoding="utf-8", errors="replace") as f:
            sources[path] = f.read()
    folder = Path(tex_path).parent / "figures"
    current = set()
    plot_sources = {}
    measurements = []
    for entry, panels, warnings in review_inputs(work, folder):
        name = entry["name"]
        if warnings:
            for warning in warnings:
                print(f"Skipping figure evidence for {name}. {warning}")
            continue
        current.add(name)
        for label, panel in panels.items():
            source = f"Plotted values for {name} ({label})"
            plot_sources[source] = panel_text(panel)
            measurements.extend(panel_observations(panel, source))
    # Refinement rounds carry historical notes and images. Only the current
    # registration can supply evidence, including for plots without a values file.
    sources["figure captions and verification notes (figures/info.json)"] = figure_captions(
        work.figures_info, include=current
    )
    sources["text inside the figure PDFs"] = figure_pdf_text(str(folder), include=current)
    with open(tex_path, encoding="utf-8") as f:
        tex = f.read()
    findings = check(tex, sources, detailed=True, measurements=measurements)
    sources.update(plot_sources)
    artifacts = artifact_check(tex)
    return tex_path, tex, sources, findings, artifacts


def factcheck(work: Workspace, *, tex=None, sources=None, show=30):
    from utils.factcheck import write_report

    tex_path, _, sources, findings, artifacts = numerical_review(work, tex, sources)
    out = osp.splitext(tex_path)[0] + "_factcheck.md"
    write_report(findings, tex_path, sources, out, artifacts)
    for x in artifacts:
        print(f"   LEFTOVER l.{x['line']:<5} {x['match']!r}: {x['context'][:90]}")
    print(
        f"{len(artifacts)} possible LLM leftovers; "
        f"{len(findings)} numbers in {tex_path} need review."
    )
    for x in findings[:show]:
        print(f"   l.{x['line']:<5} {x['number']:>12}   {x['context'][:90]}  {x['review']}")
    if len(findings) > show:
        print(f"   ... ({len(findings) - show} more)")
    print(f"Report: {out}")


def summaries(work: Workspace, *, model=None, corpus=None, keys=None, force=False, workers=4):
    """Claim-free summaries (design/01 stage B): one full read per library paper, written from
    the paper alone, saved in the corpus where citecheck and `write --paper-notes` use them."""
    from concurrent.futures import ThreadPoolExecutor

    from utils import paper_notes, step_problems
    from utils.llm_backend_utils import call_llm_with_text_prompt

    cfg = work.load_config()
    model = model or cfg.get("citecheck_model") or cfg["writer_model"]
    with Corpus(work.corpus_root(corpus)) as library:
        docs = paper_notes.library_docs(
            json.loads(Path(work.citation_map).read_text()).keys(), work.library_bib()
        )
        keys = keys or sorted(docs)
        unknown = [k for k in keys if k not in docs]
        if unknown:
            raise WorkspaceError(f"Not in the library: {', '.join(unknown)}")
        todo = [
            (k, docs[k])
            for k in keys
            if docs[k] and library.has(docs[k]) and (force or not library.claim_free_summary(docs[k]))
        ]
        skipped = len([k for k in keys if not (docs[k] and library.has(docs[k]))])
    print(
        f">> {len(todo)} claim-free summaries to write with {model} "
        f"({skipped} without full text; {len(keys) - skipped - len(todo)} already done)."
    )

    def llm(prompt):
        return call_llm_with_text_prompt(
            prompt, model, generation_configs={"temperature": 0.0}, check_parsed_response_not_none=False
        ).get("parsed_response")

    def one(item):
        k, d = item
        try:
            with Corpus(library.root) as worker_corpus:
                s = summarize(worker_corpus, d, llm, model)
            n = sum(len(s["summary"].get(f) or []) for f in WRITER_FIELDS)
            print(f"   ok      {k}: {n} guard points")
            return None
        except Exception as e:
            print(f"   FAILED  {k}: {e}")
            return k

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        failed = [k for k in ex.map(one, todo) if k]
    if failed:
        step_problems.error("summaries", f"{len(failed)} paper(s) got no summary: {', '.join(failed)}")
    report(t0, [library.summary_dir])


def _author_checked(work):
    """<workdir>/citecheck_author_checked.json: {citation key: note} for papers without a
    full text that the authors vouch for (e.g. the original reference for a named method)."""
    path = osp.join(work.root, "citecheck_author_checked.json")
    return json.loads(Path(path).read_text()) if osp.exists(path) else {}


def citecheck(
    work: Workspace,
    *,
    model=None,
    tex=None,
    corpus=None,
    papertrail_python=None,
    keys=None,
    extra_claims=None,
    label=None,
    no_publish=False,
    report_only=False,
    mode="auto",
    fresh=False,
    cache=None,
    propose_fixes=False,
):
    cfg = work.config
    model = model or cfg.get("citecheck_model") or cfg["writer_model"]
    tex_path = osp.abspath(tex) if tex else work.latest_draft()
    require(tex_path, "Nothing to check yet; run `write` first or pass --tex.")
    tex = Path(tex_path).read_text(encoding="utf-8")
    # A retry must not replace a complete report, even with the same label.
    stem = osp.splitext(tex_path)[0] + (f"_{label}" if label else "")
    if keys:
        stem += "_partial"
    report_path = Path(stem + "_citecheck.json")
    if report_only:
        require(
            report_path,
            "Run citecheck with these keys first or omit --keys to refresh the complete report."
            if keys else "Run citecheck first or check the report label.",
        )
    base_url = os.environ.get("WEBAPP_BASE_URL", "http://127.0.0.1:8000")
    with Corpus(work.corpus_root(corpus)) as library:
        if report_only:
            return rewrite_report(report_path, tex_path, tex, library, base_url, model, mode)

        from utils import step_problems
        from utils.llm_backend_utils import call_llm_with_text_prompt

        publisher = None if no_publish else papertrail_python or cfg.get("papertrail_python")
        if not no_publish and not publisher:
            step_problems.warning(
                "citecheck: publishing",
                "Saving local reports only. Configure papertrail_python to publish "
                "or use --no-publish to skip publishing.",
            )
        if publisher and not shutil.which(publisher):
            raise WorkspaceError("Cannot run Papertrail Python. Check --papertrail-python or use --no-publish.")

        def llm(prompt):
            response = call_llm_with_text_prompt(
                prompt, model, generation_configs={"temperature": 0.0}, check_parsed_response_not_none=False
            )
            return response.get("parsed_response")

        bib_path = Path(tex_path).with_name("references.bib")
        bib = bib_path.read_text() if bib_path.exists() else work.library_bib()
        extra = json.loads(Path(extra_claims).read_text()) if extra_claims else None
        cache = cache or osp.join(work.root, "citecheck_cache.json")
        checker = CitationChecker(library, llm, model, cache)
        t0 = time.time()
        result = checker.check(
            tex,
            bib,
            mode=mode,
            keys=keys,
            extra_claims=extra,
            fresh=fresh,
            author_checked=_author_checked(work),
        )
        rows, stats = result.rows, result.stats
        fixes = None
        if propose_fixes:

            def recheck(new_tex, probe):
                return checker.check_rows(new_tex, bib, mode="full", sentence_filter=probe, stats=stats)

            fixes = propose_edits(rows, tex, llm, recheck)
        elif report_path.exists():
            prev = json.loads(report_path.read_text()).get("fixes") or []
            fixes = [f for f in prev if f.get("old") and tex.count(f["old"]) == 1] or None

        def save(published=None):
            return result.write_report(
                report_path.with_suffix(".md"), tex_path=tex_path,
                published=published, fixes=fixes, base_url=base_url,
            )

        counts = save()
        if publisher:
            helper = osp.join(REPO_DIR, "utils", "papertrail_publish.py")
            try:
                published = publish_results(rows, library, publisher, helper, stem)
                save(published)
                publish_summaries(rows, library, publisher, helper, stem)
            except (OSError, RuntimeError, ValueError) as exc:
                step_problems.error(
                    "citecheck: publishing",
                    f"Local reports saved at {report_path}. Check Papertrail or use --no-publish. {exc}",
                )
    if Path(work.citation_map).is_file():
        from citations.evidence import GOOD

        entries = json.loads(Path(work.citation_map).read_text())
        for row in rows:
            key = row.get("key")
            if entries.get(key, {}).get("policy") == "must_cite" and row["verdict"] not in GOOD:
                step_problems.warning(
                    "citecheck: mandatory citation",
                    f"{key} ({row['verdict']}): review the passage and supporting evidence.",
                )
    unread = [r for r in rows if r.get("verdict") == "model_gave_no_verdict"]
    if unread:
        keys = sorted({r.get("key", "?") for r in unread})
        step_problems.error(
            "citecheck: full read",
            f"{len(unread)} citation(s) got no verdict from the model "
            f"(keys: {', '.join(keys[:10])}); rerun them with --keys",
        )
    print("   " + ", ".join(f"{k}: {v}" for k, v in counts.items() if v))
    print(f"   model calls: {stats.calls}; prompt characters: {stats.prompt_chars}")
    numbered = [r for r in rows if r.get("numbers_not_in_paper")]
    if numbered:
        step_problems.warning(
            "citecheck: numbers",
            f"{len(numbered)} citation(s) have numbers nearby that the cited paper "
            f"never gives; see 'Numbers not in the cited paper' in the report",
        )
    if fixes:
        print(
            f"   proposed fixes: {sum(f['status'] == 'passes' for f in fixes)} pass, "
            f"{sum(f['status'] != 'passes' for f in fixes)} do not"
        )
    report(t0, [stem + "_citecheck.md", stem + "_citecheck.json"])
    return result


def fulltexts(work: Workspace, *, corpus=None, no_fetch=False, retry_failed=False, out=None):
    """Fetch full texts for every paper in the writer's library, then list what is still missing
    for papertrail's inbox page (download by hand, drop in, convert)."""
    from utils import fulltext_fetch

    cfg = work.load_config()
    corpus_root = work.corpus_root(corpus)
    library = json.loads(Path(work.citation_map).read_text())
    bib_path = osp.join(work.latex, "references.bib")
    papers = fulltext_fetch.bib_papers(library.keys(), Path(bib_path).read_text())
    sources = osp.join(corpus_root, "sources")
    with Corpus(corpus_root) as index:
        todo = [p for p in papers if not (p["bibcode"] and index.has(corpus_doc_id(p["bibcode"])))]
        print(
            f">> {len(papers)} library papers; {len(papers) - len(todo)} already have full text in the corpus."
        )
        if no_fetch:
            manifest_path = osp.join(sources, "manifest.json")
            manifest = json.loads(Path(manifest_path).read_text()) if osp.exists(manifest_path) else {}
        else:
            print(
                f">> Fetching {len(todo)} publisher-direct (arXiv only for arXiv-only papers) into {sources}"
            )
            manifest = fulltext_fetch.fetch_all(todo, sources, retry_failed=retry_failed)
        wanted = fulltext_fetch.wanted_list(todo, manifest, index.has, library)
    out = out or osp.join(work.root, "wanted_fulltexts.json")
    with open(out, "w") as f:
        json.dump(
            {
                "corpus": corpus_root,
                "sources": sources,
                "convert_ask_above": int(cfg.get("convert_ask_above", 30)),
                "papers": wanted,
            },
            f,
            indent=1,
            ensure_ascii=False,
        )
    received = sum(bool(w["file"]) for w in wanted)
    print(
        f">> {len(wanted)} papers still lack full text in the corpus: {received} downloaded and "
        f"waiting to be converted, {len(wanted) - received} to download by hand."
    )
    print(f"   Wanted list: {out}")
    pt = cfg.get("papertrail_python") or "python"
    print(f"   Web page:  {pt} -m papertrail.cli inbox serve --wanted {out}")
    print("     (then http://127.0.0.1:8020/; from another machine: ssh -L 8020:127.0.0.1:8020 <this host>)")
    print(f"   Terminal:  {pt} -m papertrail.cli inbox list|add|convert --wanted {out}")


def _save_correction(draft, text):
    """Stay beside the bibliography and figures. Never replace an earlier revision."""
    from itertools import count

    names = {p.name for p in draft.parent.iterdir()}
    for number in count(1):
        suffix = "_corrected" + (f"_{number}" if number > 1 else "")
        output = draft.with_name(draft.stem + suffix + ".tex")
        if output.with_suffix(".pdf").name in names or any(
            name.startswith(output.stem + "_") and name.endswith((".md", ".json")) for name in names
        ):
            continue
        try:
            with output.open("x", encoding="utf-8") as stream:
                stream.write(text)
            return output
        except FileExistsError:
            continue


def citefix(work: Workspace, *, apply, tex=None, report=None, recheck=False, corpus=None, model=None):
    from citations.fixes import apply_fixes

    from . import draft_review

    work.load_config()
    draft = Path(tex or work.latest_draft()).absolute()
    require(draft, "Supply the draft with --tex.")
    report_json = Path(report) if report else draft.with_name(draft.stem + "_citecheck.json")
    require(report_json, "No citecheck report. Run citecheck --propose-fixes first.")
    if recheck:
        corpus = work.corpus_root(corpus)
    elif corpus or model:
        raise WorkspaceError("Use --recheck with --corpus or --model.")
    try:
        data = json.loads(report_json.read_text(encoding="utf-8"))
        fixes = data.get("fixes") if isinstance(data, dict) else None
        if not isinstance(fixes, list) or not all(isinstance(f, dict) for f in fixes):
            raise ValueError("Expected a citecheck report with a list of proposed fixes.")
        new_tex, done = apply_fixes(draft.read_text(encoding="utf-8"), fixes, apply)
    except ValueError as exc:
        raise WorkspaceError(f"Cannot apply citation fixes. {exc}") from exc

    output = _save_correction(draft, new_tex)
    print(f"Applied {', '.join(done)} to {output}")
    try:
        if recheck:
            citecheck(work, tex=str(output), corpus=corpus, model=model, mode="full", fresh=True, no_publish=True)
            report_json = None
    finally:
        # Keep an offline review beside the revision even if the full read fails.
        draft_review.review(work, tex=str(output), cite_report=report_json)
    if not recheck:
        print(f"For a full-text check, run citecheck --workdir {work.root} --tex {output} --no-publish.")
