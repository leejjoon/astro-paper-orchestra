"""Issue #3: a synthetic two-calibration study, with no live searches or generation."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bibtexparser
from pypdf import PdfWriter

from pipeline import Workspace, WorkspaceError, drafting
from pipeline.cli import main
from pipeline.research import read_json, reading_list, research, selection
from utils import step_problems

EXAMPLE = Path(__file__).resolve().parents[1] / "design/examples/literature"
CATALOG = EXAMPLE / "catalog.json"


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Workspace(tmp.name)
        self.raw = Path(self.work.materials)
        self.policy = self.raw / "citation_policy.yaml"
        self.path = reading_list(self.work)
        self.addCleanup(step_problems.clear)
        step_problems.clear()
        drafting.init(self.work, materials=EXAMPLE / "raw_materials", cutoff="2026-01")
        shutil.copy(EXAMPLE / "outline.json", self.work.outline)
        network = patch("requests.sessions.Session.request", side_effect=AssertionError("network"))
        network.start()
        self.addCleanup(network.stop)

    def run_cli(self, command, *args):
        return main([command, "--workdir", self.work.root, *map(str, args)])

    def discover(self, **opts):
        research(self.work, frozen=CATALOG, **opts)
        return read_json(self.path)

    def assert_exports(self, titles):
        allowed = selection(self.work)
        bib = bibtexparser.loads(self.work.library_bib()).entries
        self.assertCountEqual(titles, [row["title"] for row in allowed.values()])
        self.assertCountEqual(titles, [entry["title"] for entry in bib])
        self.assertCountEqual(allowed, [entry["ID"] for entry in bib])

    def test_metadata_corrections_keep_author_key_and_history(self):
        self.discover(mode="library-only")
        bib = self.raw / "must_cite.bib"
        bib.write_text(bib.read_text().replace("The calibration method", "Revised calibration"))
        research(self.work, review=True)
        self.assertEqual(selection(self.work)["Calibration"]["title"], "Revised calibration")
        bib.write_text(bib.read_text().replace("2020", "2019"))
        result = self.discover()
        self.assertEqual(selection(self.work)["Calibration"]["year"], 2019)
        self.assertEqual(selection(self.work)["Calibration"]["policy"], "must_cite")
        self.assertIn("Calibration year", " ".join(result["changes"]))
        self.assertEqual(len(result["papers"]), 2)
        self.assertIn("Revised calibration", self.work.library_bib())

    def test_identifier_replacement_requires_new_key_and_fresh_evidence(self):
        self.discover(mode="library-only", enrich_abstracts="ads")
        saved = self.path.read_bytes()
        bib = self.raw / "references.bib"
        bib.write_text(bib.read_text().replace("10.0000/control", "10.0000/replacement"))
        for review in (False, True):
            with self.assertRaisesRegex(WorkspaceError, "fresh BibTeX key"):
                self.discover(review=review)
            self.assertEqual(self.path.read_bytes(), saved)
        bib.write_text(bib.read_text().replace("{Control,", "{Replacement,"))
        self.discover()
        allowed = selection(self.work)
        self.assertNotIn("Control", allowed)
        self.assertEqual(allowed["Replacement"]["abstract"], "")
        self.assertNotIn("abstract_source", allowed["Replacement"])
        self.assertIn("10.0000/replacement", self.work.library_bib())
        research(self.work, review=True)
        self.assertEqual(selection(self.work), allowed)

    def test_renamed_paper_cannot_inherit_removed_identifier_or_abstract(self):
        self.discover(mode="library-only", enrich_abstracts="ads")
        bib = self.raw / "references.bib"
        original = bib.read_text().replace("A stable {RV} control", "A new control")
        for replacement in ("", "eprint = {2101.01234}"):
            bib.write_text(original.replace("doi = {10.0000/control}", replacement))
            with self.assertRaisesRegex(WorkspaceError, "No shared identifier"):
                research(self.work, review=True)
            with self.assertRaisesRegex(WorkspaceError, "inputs changed"):
                selection(self.work)

    def test_misspelled_exclusion_stops_review_and_blocks_old_export(self):
        self.discover(mode="library-only")
        saved = self.path.read_bytes()
        self.policy.write_text("papers:\n  Contorl: {policy: excluded}\n")
        with patch("pipeline.research.discover", side_effect=AssertionError("catalog")):
            with self.assertRaisesRegex(WorkspaceError, "Unresolved exclusion key Contorl"):
                self.discover(mode="automatic")
        for review in (False, True):
            with self.assertRaisesRegex(WorkspaceError, "Unresolved exclusion key Contorl"):
                self.discover(review=review)
            self.assertEqual(self.path.read_bytes(), saved)
            with self.assertRaisesRegex(WorkspaceError, "inputs changed"):
                selection(self.work)
        self.policy.write_text("papers:\n  Control: {policy: excluded}\n")
        research(self.work, review=True)
        self.assertNotIn("Control", selection(self.work))

    def test_selection_modes(self):
        original = (self.raw / "references.bib").read_bytes()
        for mode, expected in read_json(EXAMPLE / "expected.json").items():
            with self.subTest(mode=mode):
                data = self.discover(mode=mode)
                self.assert_exports(expected)
                if mode == "library-only":
                    self.assertFalse(data["requests"])
                else:
                    self.assertEqual(len(data["papers"]), 6)
                    p = next(p for p in data["papers"].values() if p["title"] == "Nightly offsets")
                    self.assertEqual(
                        {s["query"] for s in p["sources"]},
                        {"instrumental drift", "stellar variability"},
                    )
                    self.assertTrue(
                        all(s["question"] and s["cutoff"] == "2026-01" for s in p["sources"])
                    )
                    self.assertIn("cutoff conflict", self.path.with_suffix(".md").read_text())
                    if mode == "automatic":
                        self.assertIn("drift", p["decision_reason"])
        self.assertEqual((self.raw / "references.bib").read_bytes(), original)
        self.assertFalse(Path(self.work.lit_outline).exists())

    def test_automatic_requires_evidence_from_one_query(self):
        # Neither search alone supports this paper, even though each contributes a word.
        weak = {
            "title": "Drift in variability estimates",
            "doi": "10.0000/weak",
            "year": 2020,
            "abstract": "We measure drift in variability estimates.",
        }
        fixture = read_json(CATALOG)
        for page in fixture["search"].values():
            if page:
                page.append(weak)
        path = self.raw / "weak.json"
        path.write_text(json.dumps(fixture))
        research(self.work, mode="automatic", frozen=path)
        papers = {p["title"]: p for p in read_json(self.path)["papers"].values()}
        candidate = papers[weak["title"]]
        strong = papers["Nightly offsets"]
        self.assertEqual(candidate["policy"], "pending_review")
        self.assertIn("1/2", candidate["decision_reason"])
        self.assertIn("instrumental drift", strong["decision_reason"])
        self.assertIn("abstract", papers["Unavailable record"]["decision_reason"])
        self.assert_exports(read_json(EXAMPLE / "expected.json")["automatic"])

        self.policy.write_text(
            self.policy.read_text()
            + f"  {candidate['key']}: {{policy: may_cite}}\n"
            + f"  {strong['key']}: {{policy: excluded}}\n"
        )
        research(self.work, review=True)
        self.assertIn(candidate["key"], selection(self.work))
        self.assertNotIn(strong["key"], selection(self.work))

    def test_automatic_distinguishes_named_instrument_from_common_phrases(self):
        from methods.literature_library import automatic_selection

        query = "MUSE detector nightly zero point corrections"
        title = "Zero point corrections in another field"
        abstract = "We estimate corrections from a molecular model."
        for queries, name, text in [
            ([query], title, abstract),
            ([query], title, "Nightly zero point corrections in a MUSEUM."),
            ([query], "MUSE observations", "We calibrate a muse."),
            ([query], "MUSE observations", "    "),
            (["DRIFT VARIABILITY"], "DRIFT", "DRIFT"),
            (["drift drift"], "Drift", "Drift"),
            (["RV"], "RV", "RV"),
            (["nightly zero point corrections"], title, abstract),
            (["stellar activity spots plages"], "Stellar activity", "Stellar activity"),
            (["stellar variability"], "Stellar variability", "Evidence about unrelated work."),
            ([], "MUSE", "MUSE"),
        ]:
            with self.subTest(queries=queries, name=name, text=text):
                policy, reason = automatic_selection(queries, name, text)
                self.assertEqual(policy, "pending_review", reason)
        policy, reason = automatic_selection([query], "MUSE detector", "We calibrate MUSE.")
        self.assertEqual(policy, "may_cite")
        self.assertIn("MUSE", reason)
        self.assertIn("title and abstract", reason)
        policy, reason = automatic_selection(
            ["stellar activity spots plages"], "Spots", "We estimate stellar activity."
        )
        self.assertEqual(policy, "may_cite")
        self.assertIn("3/4", reason)

    def test_enrich_before_selection_and_offline_review(self):
        self.assertEqual(self.run_cli("research", "--frozen", CATALOG, "--enrich-abstracts"), 0)
        data = read_json(self.path)
        logs = [r for r in data["requests"] if r["origin"] == "enrichment"]
        self.assertEqual(
            [(r["backend"], r["status"]) for r in logs],
            [("ads", "ok"), ("ads", "no_matches"), ("s2", "ok")],
        )
        key = logs[-1]["keys"][0]
        p = data["papers"][key]
        self.assertEqual(p["title"], "Unavailable record")
        self.assertEqual(p["policy"], "pending_review")
        self.assertEqual(p["abstract_source"]["backend"], "s2")
        self.assertEqual(p["abstract_source"]["query"], "doi:10.0000/unavailable")
        self.assertEqual([s["origin"] for s in p["sources"]], ["search"])
        self.assertIn("s2 (frozen)", self.path.with_suffix(".md").read_text())
        self.assertNotIn(key, selection(self.work))
        author = selection(self.work)["Control"]
        self.assertEqual(author["abstract_source"]["backend"], "ads")
        self.assertEqual(author["title"], "A stable {RV} control")
        # A repeat search reuses saved abstracts without issuing another lookup.
        again = self.discover(mode="automatic", enrich_abstracts="ads-first")
        self.assertFalse(any(r["origin"] == "enrichment" for r in again["requests"]))
        self.assertEqual(selection(self.work)[key]["abstract"], p["abstract"])
        self.policy.write_text(self.policy.read_text() + f"  {key}: {{policy: excluded}}\n")
        self.assertEqual(self.run_cli("review-literature"), 0)
        self.assertNotIn(key, selection(self.work))
        self.assertEqual(
            read_json(self.path)["papers"][key]["abstract_source"], p["abstract_source"]
        )

    def test_enrich_preserves_author_abstract_and_does_not_revive_exclusions(self):
        self.discover(mode="library-only", enrich_abstracts="ads")
        bib = self.raw / "references.bib"
        bib.write_text(bib.read_text().replace("year =", "abstract = {Author text}, year ="))
        self.policy.write_text(
            self.policy.read_text() + "  doi:10.0000/unavailable: {policy: excluded}\n"
        )
        data = self.discover(mode="automatic", enrich_abstracts="ads-first")
        self.assertEqual(selection(self.work)["Control"]["abstract"], "Author text")
        self.assertNotIn("abstract_source", data["papers"]["Control"])
        self.assertFalse(any(r["origin"] == "enrichment" for r in data["requests"]))

    def test_enrich_exact_identifier_only(self):
        fixture = read_json(CATALOG)
        path = self.raw / "identities.json"
        ref = "doi:10.0000/control"
        hit = {"doi": "10.0000/control", "abstract": "No match."}
        for rows, status in [
            ([hit, hit], "ambiguous"),
            ([dict(hit, doi="10.0000/wrong")], "conflict"),
            ([dict(hit, externalIds={"DOI": "10.0000/wrong"})], "conflict"),
            ([dict(hit, abstract="   ")], "no_abstract"),
            ([], "no_matches"),
        ]:
            with self.subTest(rows=rows):
                fixture["enrichment"]["ads"][ref] = rows
                path.write_text(json.dumps(fixture))
                research(self.work, frozen=path, mode="library-only", enrich_abstracts="ads")
                data = read_json(self.path)
                self.assertEqual(data["requests"][-1]["status"], status)
                self.assertFalse(data["papers"]["Control"]["abstract"])
                self.assertNotIn("abstract_source", data["papers"]["Control"])

    def test_enrichment_is_opt_in_and_rejects_missing_fixtures(self):
        initial = self.discover(mode="automatic")
        self.assertFalse(any(r["origin"] == "enrichment" for r in initial["requests"]))
        self.assertFalse(initial["papers"]["Control"]["abstract"])
        path = self.raw / "invalid.json"
        for text in ("null", "{}"):
            path.write_text(text)
            with self.assertRaises(WorkspaceError):
                research(self.work, frozen=path, enrich_abstracts="ads-first")
        self.assertEqual(initial, read_json(self.path))

    def test_explicit_catalog_routes_only_its_own_credentials(self):
        from utils import scholar_utils as scholar

        with (
            patch.object(scholar, "LIT_SEARCH_BACKEND", "s2"),
            patch.object(scholar, "ADS_API_TOKEN", "example-ads"),
            patch.object(scholar, "S2_API_KEY", "example-s2"),
            patch.object(scholar.requests, "get") as get,
        ):
            get.return_value.json.return_value = {"response": {"docs": [], "numFound": 0}}
            scholar.catalog_records("identifier", "doi:10.0000/control", backend="ads")
            self.assertEqual(
                get.call_args.kwargs["headers"], {"Authorization": "Bearer example-ads"}
            )
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            get.return_value.status_code = 404
            scholar.catalog_records("identifier", "doi:10.0000/control")
            self.assertEqual(get.call_args.kwargs["headers"], {"X-API-KEY": "example-s2"})
            self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_frozen_enrichment_failure_never_uses_live_credentials(self):
        fixture = read_json(CATALOG)
        fixture["enrichment"]["ads"] = {}
        path = self.raw / "missing.json"
        path.write_text(json.dumps(fixture))
        self.assertEqual(
            self.run_cli(
                "research", "--mode", "library-only", "--frozen", path, "--enrich-abstracts", "ads"
            ),
            3,
        )
        data = read_json(self.path)
        self.assertEqual(data["requests"][0]["status"], "failed")
        self.assertFalse(selection(self.work)["Control"]["abstract"])
        research(self.work, review=True)
        self.assertEqual(read_json(self.path)["problems"], data["problems"])

    def test_live_enrichment_falls_back_and_stops_rate_limited_provider(self):
        import requests

        from utils import scholar_utils as scholar

        with (self.raw / "references.bib").open("a") as f:
            f.write("@article{Extra,title={Second control},year={2019},doi={10.0000/extra}}\n")
            f.write("@article{Late,title={Late control},year={2029},doi={10.0000/late}}\n")
        response = requests.Response()
        response.status_code = 429
        with (
            patch.object(scholar, "ADS_API_TOKEN", "fake"),
            patch.object(scholar, "S2_API_KEY", "fake"),
            patch.object(scholar, "LIT_SEARCH_BACKEND", "s2"),
            patch.object(
                scholar,
                "catalog_records",
                side_effect=[
                    requests.HTTPError("sensitive details", response=response),
                    ([{"doi": "10.0000/control", "abstract": "Evidence."}], False),
                    ([{"doi": "10.0000/extra", "abstract": "More evidence."}], False),
                ],
            ) as get,
            patch("pipeline.research.time.sleep") as pause,
        ):
            self.assertEqual(
                self.run_cli("research", "--mode", "library-only", "--enrich-abstracts"), 0
            )
            self.assertEqual(scholar.LIT_SEARCH_BACKEND, "s2")
        self.assertEqual([c.kwargs["backend"] for c in get.call_args_list], ["ads", "s2", "s2"])
        self.assertTrue(all(c.args[0] == "identifier" for c in get.call_args_list))
        pause.assert_called_once()
        self.assertNotIn("sensitive details", self.path.read_text())
        self.assertIn("HTTP 429", self.path.read_text())
        self.assertEqual(selection(self.work)["Extra"]["abstract"], "More evidence.")
        self.assertNotIn("Late", selection(self.work))

    def test_offline_review_and_rediscovery(self):
        self.assertEqual(self.run_cli("research", "--frozen", CATALOG), 0)
        data = read_json(self.path)
        self.assertEqual(data["mode"], "assisted")
        keys = {p["title"]: key for key, p in data["papers"].items()}
        yes, no = keys["Nightly offsets"], keys["Stellar oscillations"]
        self.policy.write_text(
            self.policy.read_text()
            + f"  {yes}:\n    policy: may_cite\n    note: Stable comparison.\n"
            f"  {no}:\n    policy: excluded\n"
        )
        self.assertEqual(self.run_cli("review-literature"), 0)
        self.assertIn(yes, selection(self.work))
        self.assertNotIn(no, selection(self.work))
        with (self.raw / "references.bib").open("a") as f:
            f.write("@book{New, title={A new reference}, year={2024}}\n")
        fixture = read_json(CATALOG)
        for rows in fixture["search"].values():
            rows.reverse()
        path = self.raw / "reordered.json"
        path.write_text(json.dumps(fixture))
        self.assertEqual(
            self.run_cli(
                "research", "--mode", "automatic", "--frozen", path, "--follow", "Control"
            ),
            0,
        )
        current = read_json(self.path)["papers"]
        self.assertEqual(current[yes]["notes"], ["Stable comparison."])
        self.assertEqual(len(current[yes]["sections"]), 2)
        self.assertTrue(any(s.get("referrer") == "Control" for s in current[no]["sources"]))
        self.assertEqual(current[no]["policy"], "excluded")
        self.assertCountEqual(selection(self.work), [yes, "Control", "New", "Calibration"])
        self.assertTrue(
            list(
                Path(self.work.history).glob("research_*/literature_agent_output/reading_list.json")
            )
        )
        self.discover(mode="library-only")
        self.assertNotIn(yes, selection(self.work))

    def test_failed_search_is_not_empty_or_ambiguous(self):
        (self.raw / "references.txt").write_text("10.0000/ambiguous\n10.0000/missing\n")
        self.assertEqual(
            self.run_cli(
                "research", "--frozen", CATALOG, "--query", "empty", "--query", "missing page"
            ),
            3,
        )
        data = read_json(self.path)
        statuses = {s["query"]: s["status"] for s in data["requests"]}
        self.assertEqual(statuses["empty"], "no_matches")
        self.assertEqual(statuses["missing page"], "failed")
        self.assertIn("ambiguous identifier doi:10.0000/ambiguous", data["problems"])
        self.assertIn("unresolved identifier doi:10.0000/missing", data["problems"])
        self.assert_exports(read_json(EXAMPLE / "expected.json")["assisted"])

    def test_identifier_author_sources_and_pdf(self):
        bibcode = "2020ApJ...123..456A"
        (self.raw / "must_cite.txt").write_text(bibcode + " | intro | Historical context\n")
        (self.raw / "references.txt").write_text(
            "arXiv:2201.01234v2\nhttps://doi.org/10.0000/control\n"
        )
        fixture = {
            "identifier": {
                "ads:" + bibcode: [{"title": "History", "bibcode": bibcode, "year": 2020}],
                "arxiv:2201.01234": [
                    {"title": "Model", "year": 2022, "externalIds": {"ArXiv": "2201.01234"}}
                ],
            }
        }
        path = self.raw / "ids.json"
        path.write_text(json.dumps(fixture))
        (self.raw / "papers").mkdir()
        pdf = PdfWriter()
        pdf.add_blank_page(width=10, height=10)
        pdf.write(self.raw / "papers/Control.pdf")
        pdf.write(self.raw / "papers/unidentified.pdf")
        research(self.work, mode="library-only", frozen=path)
        self.assert_exports(["A stable {RV} control", "The calibration method", "History", "Model"])
        data = read_json(self.path)
        self.assertEqual(data["papers"]["Control"]["pdf"], "Control.pdf")
        self.assertTrue(any("unidentified.pdf" in p for p in data["problems"]))
        research(self.work, review=True)
        history = next(p for p in selection(self.work).values() if p["title"] == "History")
        self.assertEqual(history["placement"], "intro")
        self.assertEqual(history["policy"], "must_cite")
        self.assertEqual(history["authors_note"], "Historical context")
        self.assertIn(bibcode, self.work.library_bib())

    def test_conflicting_author_policy_and_invalid_edits(self):
        self.policy.write_text("papers:\n  Calibration: {policy: excluded}\n")
        self.discover()
        self.assertNotIn("Calibration", selection(self.work))
        self.assertIn("conflicting mandatory", self.path.with_suffix(".md").read_text())
        saved = self.path.read_bytes()
        self.policy.write_text(
            "papers:\n  Control: {policy: excluded}\n  Control: {policy: may_cite}\n"
        )
        with self.assertRaises(WorkspaceError):
            research(self.work, review=True)
        self.assertEqual(self.path.read_bytes(), saved)
        with self.assertRaises(WorkspaceError):
            selection(self.work)

    def test_writer_receives_only_eligible_sources(self):
        self.discover()
        with (
            patch(
                "methods.agents.literature_review_agent.call_gemini_with_contents",
                return_value={"parsed_response": r"Introduction \cite{Control}"},
            ) as intro,
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": r"Draft \cite{Control}"},
            ) as body,
            patch("pipeline.drafting.compile_tex", return_value=self.work.template),
        ):
            drafting.literature(self.work)
            drafting.write(self.work)
        payload = json.loads(intro.call_args.kwargs["contents"][1])
        self.assertEqual(payload["citation_checklist"], ["Control"])
        prompt = body.call_args.kwargs["prompt"]
        self.assertIn("The calibration method", prompt)
        self.assertIn("must_cite", prompt)
        for title in ("Nightly offsets", "Stellar oscillations", "Future calibration"):
            self.assertNotIn(title, json.dumps(payload))
            self.assertNotIn(title, prompt)
        self.assertTrue(any("unmet mandatory" in p["where"] for p in step_problems.problems()))
        self.policy.write_text("papers:\n  Control: {policy: excluded}\n")
        research(self.work, review=True)
        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            drafting.write(self.work)

    def test_invalid_citation_cannot_replace_template(self):
        self.discover()
        before = Path(self.work.template).read_bytes()
        with (
            patch(
                "methods.agents.literature_review_agent.call_gemini_with_contents",
                return_value={"parsed_response": r"\citep{Unknown}"},
            ),
            self.assertRaisesRegex(WorkspaceError, "outside the selection"),
        ):
            drafting.literature(self.work)
        self.assertEqual(before, Path(self.work.template).read_bytes())

    def test_draft_rejected_before_replacing_author_text(self):
        self.discover()
        with (
            patch(
                "methods.agents.literature_review_agent.call_gemini_with_contents",
                return_value={"parsed_response": "Introduction"},
            ),
            patch("pipeline.drafting.compile_tex", return_value=self.work.template),
        ):
            drafting.literature(self.work)
        Path(self.work.draft).write_text("Author text")
        with (
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": r"\cite{Forbidden}"},
            ),
            self.assertRaisesRegex(WorkspaceError, "Forbidden"),
        ):
            drafting.write(self.work)
        self.assertEqual(Path(self.work.draft).read_text(), "Author text")

    def test_new_body_citation_must_resolve_to_the_reviewed_paper(self):
        self.discover()
        with patch(
            "methods.agents.literature_review_agent.call_gemini_with_contents",
            return_value={"parsed_response": "Introduction"},
        ):
            drafting.literature(self.work, no_compile=True)
        bib = Path(self.work.latex) / "references.bib"
        bib.write_text(bib.read_text().replace("10.0000/control", "10.0000/another"))
        draft = Path(self.work.draft)
        draft.write_text("Original text")
        with (
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": r"Body \citep{Control}."},
            ) as writer,
            patch("pipeline.drafting.compile_tex"),
            self.assertRaisesRegex(WorkspaceError, "Control"),
        ):
            drafting.write(self.work)
        writer.assert_called_once()
        self.assertEqual(draft.read_text(), "Original text")

    def test_ambiguous_match_stays_withheld_on_offline_review(self):
        fixture = read_json(CATALOG)
        fixture["search"]["stellar variability"][0]["doi"] = "10.0000/different"
        path = self.raw / "conflict.json"
        path.write_text(json.dumps(fixture))
        research(self.work, mode="automatic", frozen=path)
        research(self.work, review=True)
        data = read_json(self.path)
        record = next(p for p in data["papers"].values() if p["title"] == "Nightly offsets")
        self.assertIn("ambiguous identity", record["issues"])
        self.assertNotIn(record["key"], selection(self.work))

    def test_later_author_duplicate_keeps_key_and_decision(self):
        data = self.discover()
        key = next(k for k, p in data["papers"].items() if p["title"] == "Nightly offsets")
        self.policy.write_text(f"papers:\n  {key}: {{policy: excluded}}\n")
        research(self.work, review=True)
        with (self.raw / "references.bib").open("a") as f:
            f.write("@article{Late, title={Revised title}, doi={10.0000/offsets},year={2022}}\n")
        current = self.discover(mode="automatic")
        self.assertNotIn(key, selection(self.work))
        self.assertNotIn("Late", selection(self.work))
        self.assertIn("Late", current["papers"][key]["aliases"])
        self.assertEqual(len(current["papers"]), 6)

    def test_title_only_discovery_uses_the_edited_year_before_selection(self):
        bib = self.raw / "must_cite.bib"
        entries = {
            "Corrected": (2020, 2021),
            "Different": (2021, 2020),
        }

        def records(index):
            return "".join(
                f"@article{{{key}, title={{Study {key}}}, year={years[index]}}}\n"
                for key, years in entries.items()
            )

        original = bib.read_text()
        bib.write_text(original + records(0))
        self.discover(mode="library-only")
        bib.write_text(original + records(1))
        pages = read_json(CATALOG)
        for key in entries:
            pages["search"]["instrumental drift"].append(
                {"title": f"Study {key}", "year": 2021, "doi": f"10.0000/{key.lower()}"}
            )
        frozen = Path(self.work.root) / "catalog.json"
        frozen.write_text(json.dumps(pages))
        research(self.work, mode="assisted", frozen=frozen)
        for review in (False, True):
            if review:
                research(self.work, review=True)
            papers = read_json(self.path)["papers"]
            with self.subTest(review=review, key="Corrected"):
                self.assertEqual(papers["Corrected"]["ids"], ["doi:10.0000/corrected"])
                self.assertIn("Corrected", selection(self.work))
            with self.subTest(review=review, key="Different"):
                self.assertEqual(papers["Different"]["ids"], [])
                self.assertIn("ambiguous identity", papers["Different"]["issues"])
                self.assertNotIn("Different", selection(self.work))

    def test_author_can_confirm_year_filled_by_a_title_match(self):
        bib = self.raw / "must_cite.bib"
        original = bib.read_text()
        bib.write_text(original.replace("year = {2020},", ""))
        pages = read_json(CATALOG)
        pages["search"]["instrumental drift"].append(
            {"title": "The calibration method", "year": 2020, "doi": "10.0000/calibration"}
        )
        frozen = Path(self.work.root) / "catalog.json"
        frozen.write_text(json.dumps(pages))
        research(self.work, mode="assisted", frozen=frozen)
        self.assertEqual(selection(self.work)["Calibration"]["year"], 2020)
        bib.write_text(original)
        research(self.work, review=True)
        self.assertEqual(selection(self.work)["Calibration"]["year"], 2020)
        bib.write_text(original.replace("2020", "2019"))
        with self.assertRaisesRegex(WorkspaceError, "No shared identifier"):
            research(self.work, review=True)

    def test_conflicting_author_dates_cannot_bind_a_title_only_match(self):
        bib = self.raw / "must_cite.bib"
        bib.write_text(bib.read_text().replace("year = {2020}", "year = {2020}, date = {2021-03}"))
        pages = read_json(CATALOG)
        pages["search"]["instrumental drift"].append(
            {"title": "The calibration method", "year": 2020, "doi": "10.0000/wrong"}
        )
        frozen = Path(self.work.root) / "catalog.json"
        frozen.write_text(json.dumps(pages))
        research(self.work, frozen=frozen)
        for review in (False, True):
            if review:
                research(self.work, review=True)
            paper = read_json(self.path)["papers"]["Calibration"]
            self.assertIn("conflicting publication dates", paper["issues"])
            self.assertEqual(paper["ids"], [])
            self.assertNotIn("Calibration", selection(self.work))

    def test_duplicate_author_key_does_not_overwrite_previous_review(self):
        self.discover()
        saved = self.path.read_bytes()
        with (self.raw / "must_cite.bib").open("a") as bib:
            bib.write("@article{Control,title={Other paper},year=2018}\n")
        with self.assertRaisesRegex(WorkspaceError, "Duplicate BibTeX key Control"):
            research(self.work, review=True)
        self.assertEqual(saved, self.path.read_bytes())

    def test_catalog_dates_survive_offline_review_without_overriding_bibtex(self):
        config = self.work.config
        config["research_cutoff"] = "2026-12"
        Path(self.work.config_path).write_text(json.dumps(config))
        cases = {
            "Print": ("year=2015, month=jun", "2015-05-28"),
            "March": ("year=2026, month=mar", "2026-12-11"),
            "Boundary": ("year=2026, month=dec", "2026-03"),
            "YearOnly": ("year=2026", "2026-03"),
            "NoYear": ("", "2026-03-12"),
            "AuthorDate": ("date={2026-03-01}", "2026-12"),
            "Inconsistent": ("year=2026, month=mar, date={2026-04}", "2026-03"),
        }
        catalog = read_json(CATALOG)
        entries = []
        for key, (fields, date) in cases.items():
            doi = f"10.0000/{key.lower()}"
            entries.append(f"@article{{{key}, title={{Study {key}}}, doi={{{doi}}}, {fields}}}\n")
            catalog["search"]["instrumental drift"].append(
                {"title": f"Study {key}", "doi": doi, "year": int(date[:4]), "publicationDate": date}
            )
        frozen = Path(self.work.root) / "catalog.json"
        frozen.write_text(json.dumps(catalog))
        bib = self.raw / "must_cite.bib"
        original = bib.read_text() + "".join(entries)
        bib.write_text(original)
        research(self.work, mode="assisted", frozen=frozen)
        for run in range(3):
            if run:
                research(self.work, review=True)
            papers = read_json(self.path)["papers"]
            with self.subTest(run=run):
                self.assertEqual(
                    selection(self.work).keys() & cases.keys(),
                    {"Print", "March", "YearOnly", "NoYear", "AuthorDate"},
                )
                self.assertEqual(papers["YearOnly"]["date"], "2026-03")
                self.assertEqual(papers["March"]["publication_sources"]["month"], "entry.month")
                self.assertEqual(papers["AuthorDate"]["publication_sources"]["year"], "entry.date")
                self.assertEqual(papers["YearOnly"]["publication_sources"]["month"], "catalog.date")
                self.assertEqual(papers["NoYear"]["publication_sources"]["year"], "catalog.year")
                self.assertEqual(papers["NoYear"]["year"], "2026")
                self.assertIn("cutoff conflict", papers["Boundary"]["issues"])
                self.assertIn("conflicting publication dates", papers["Inconsistent"]["issues"])
                self.assertEqual(bib.read_text(), original)

        # Removing author metadata exposes the original catalog fallback.
        bib.write_text(
            original.replace("year=2026, month=mar", "year=2026").replace(
                "date={2026-03-01}", "year=2026"
            )
        )
        research(self.work, review=True)
        self.assertNotIn("March", selection(self.work))
        self.assertNotIn("AuthorDate", selection(self.work))
        self.assertIn("YearOnly", selection(self.work))

    def test_previous_reading_list_recovers_catalog_month_and_keeps_conflicts_blocked(self):
        pages = read_json(CATALOG)
        pages["search"]["instrumental drift"].extend([
            {"title": "A stable RV control", "doi": "10.0000/control", "year": 2021,
             "publicationDate": "2021-05-28"},
            {"title": "Conflicting catalog years", "doi": "10.0000/conflict", "year": 2020,
             "publicationDate": "2021-05-28"},
        ])
        frozen = Path(self.work.root) / "catalog.json"
        frozen.write_text(json.dumps(pages))
        research(self.work, mode="assisted", frozen=frozen)
        data = read_json(self.path)
        for paper in data["papers"].values():
            paper.pop("catalog_publication", None)
        self.path.write_text(json.dumps(data))
        research(self.work, review=True)
        papers = read_json(self.path)["papers"]
        self.assertEqual(papers["Control"]["date"], "2021-05-28")
        conflict = next(p for p in papers.values() if "doi:10.0000/conflict" in p["ids"])
        self.assertIn("conflicting publication dates", conflict["issues"])

    def test_removed_author_date_is_not_reused_as_catalog_evidence(self):
        bib = self.raw / "references.bib"
        bib.write_text(bib.read_text().replace("year = {2021}", "year = {2025}, date = {2025-03}"))
        self.discover(mode="library-only")
        self.assertIn("Control", selection(self.work))
        bib.write_text(bib.read_text().replace("year = {2025}, date = {2025-03},", ""))
        research(self.work, review=True)
        self.assertNotIn("Control", selection(self.work))

    def test_bibtex_publication_months_and_exclusive_cutoff(self):
        config = self.work.config
        config["research_cutoff"] = "2026-12"
        Path(self.work.config_path).write_text(json.dumps(config))
        bib = self.raw / "must_cite.bib"
        fields = {
            "March": "year=2026, month=mar",
            "Named": "year=2026, month={September}",
            "Numeric": "year=2026, month=3",
            "Padded": "year=2026, month={09}",
            "Exact": "date={2026-03-03}, month={Mar.}",
            "Earlier": "year=2025",
            "Boundary": "year=2026, month=dec",
            "Later": "year=2027, month=jan",
            "Unknown": "year=2026",
            "NoYear": "month=mar",
            "BadMonth": "year=2025, month=13",
            "BadDate": "year=2026, date={2026-02-30}, month=feb",
            "Conflict": "year=2026, date={2026-04}, month=mar",
            "ConflictYear": "year=2025, date={2026-03}",
        }
        original = bib.read_text() + "".join(
            f"@article{{{key}, title={{Study {key}}}, {value}}}\n" for key, value in fields.items()
        )
        bib.write_text(original)
        self.discover(mode="library-only")
        for review in (False, True):
            if review:
                research(self.work, review=True)
            self.assertEqual(bib.read_text(), original)
            self.assertEqual(
                selection(self.work).keys() & fields.keys(),
                {"March", "Named", "Numeric", "Padded", "Exact", "Earlier"},
            )
            data = read_json(self.path)
            for key, reason in (
                ("Boundary", "cutoff conflict"), ("Later", "cutoff conflict"),
                ("Unknown", "unknown publication month"), ("NoYear", "missing publication date"),
                ("BadMonth", "invalid publication month"), ("BadDate", "invalid publication date"),
                ("Conflict", "conflicting publication dates"), ("ConflictYear", "conflicting publication dates"),
            ):
                self.assertIn(reason, " ".join(data["papers"][key]["issues"]))
                self.assertIn(f"{key}: mandatory citation blocked", data["problems"])
        bib.write_text(original.replace("month=mar", "month=dec").replace("month=13", "month=may"))
        research(self.work, review=True)
        self.assertNotIn("March", selection(self.work))
        self.assertIn("BadMonth", selection(self.work))

    def test_automatic_conflicting_cutoff_and_missing_year(self):
        with (self.raw / "references.bib").open("a") as f:
            f.write(
                "@article{Undated, title={No date}}\n"
                "@article{Boundary, title={Same month}, date={2026-01-01}, year={2026}}\n"
            )
        data = self.discover(mode="automatic")
        self.assertNotIn("Undated", selection(self.work))
        self.assertNotIn("Boundary", selection(self.work))
        self.assertTrue(data["papers"]["Undated"]["issues"])
        self.assertTrue(data["papers"]["Boundary"]["issues"])

    def test_modified_map_cannot_bypass_review(self):
        self.discover()
        Path(self.work.citation_map).write_text('{"unreviewed": {}}')
        with self.assertRaisesRegex(WorkspaceError, "Generated library changed"):
            drafting.literature(self.work)

    def test_ads_queries_and_truncation(self):
        from utils import scholar_utils as scholar

        doc = {
            "bibcode": "2020ApJ...123..456A",
            "title": ["Control"],
            "year": "2020",
            "identifier": ["arXiv:2001.01234"],
        }
        with (
            patch.object(scholar, "LIT_SEARCH_BACKEND", "ads"),
            patch.object(scholar.requests, "get") as get,
        ):
            get.return_value.json.return_value = {"response": {"numFound": 2, "docs": [doc]}}
            records, more = scholar.catalog_records("citation", "ads:" + doc["bibcode"])
            self.assertTrue(more)
            self.assertEqual(records[0]["arxiv"], "2001.01234")
            self.assertEqual(
                get.call_args.kwargs["params"]["q"], 'references(identifier:"2020ApJ...123..456A")'
            )
            scholar.catalog_records("identifier", "doi:10.0000/atlas")
            self.assertEqual(get.call_args.kwargs["params"]["q"], 'identifier:"10.0000/atlas"')

    def test_s2_discovery_and_references(self):
        from utils import scholar_utils as scholar

        with (
            patch.object(scholar, "LIT_SEARCH_BACKEND", "s2"),
            patch.object(scholar.requests, "get") as get,
        ):
            get.return_value.json.return_value = {"data": [], "total": 0}
            self.assertEqual(scholar.catalog_records("search", "empty"), ([], False))
            get.return_value.json.return_value = {"data": [{"citedPaper": {"title": "Result"}}]}
            records, more = scholar.catalog_records("citation", "doi:10.0000/paper")
            self.assertEqual(records, [{"title": "Result"}])
            self.assertFalse(more)
            self.assertTrue(get.call_args.args[0].endswith("DOI:10.0000%2Fpaper/references"))
            get.return_value.status_code = 404
            self.assertEqual(scholar.catalog_records("identifier", "arxiv:2211.01010"), ([], False))

    def test_citecheck_flags_unsupported_required_reference(self):
        from pipeline import verification

        self.discover()
        Path(self.work.draft).write_text(r"Unsupported \cite{Calibration}.")
        with (
            patch.object(self.work, "corpus_root", return_value="synthetic"),
            patch.object(verification, "Corpus"),
            patch.object(verification, "CitationChecker") as checker,
            patch.object(verification, "report"),
        ):
            result = checker.return_value.check.return_value
            result.rows = [{"key": "Calibration", "verdict": "not_supported"}]
            result.write_report.return_value = {}
            verification.citecheck(self.work, no_publish=True)
        self.assertIn("Calibration", checker.return_value.check.call_args.args[1])
        self.assertTrue(
            any(p["where"] == "citecheck: mandatory citation" for p in step_problems.problems())
        )

    def test_standalone_pdf_lookup_by_metadata_and_removal(self):
        folder = self.raw / "papers"
        folder.mkdir()
        pdf = PdfWriter()
        pdf.add_blank_page(width=10, height=10)
        pdf.add_metadata({"/doi": "10.0000/stellar"})
        pdf.write(folder / "study.pdf")
        fixture = self.raw / "fixture.json"
        fixture.write_text(
            json.dumps(
                {
                    "identifier": {
                        "doi:10.0000/stellar": [
                            {"title": "Study", "doi": "10.0000/stellar", "year": 2024}
                        ]
                    }
                }
            )
        )
        research(self.work, mode="library-only", frozen=fixture)
        key = next(k for k, p in selection(self.work).items() if p["title"] == "Study")
        self.assertEqual(read_json(self.path)["papers"][key]["pdf"], "study.pdf")
        (folder / "study.pdf").rename(self.raw / "study.pdf")
        (self.raw / "references.txt").write_text("10.0000/stellar\n")
        research(self.work, review=True)
        self.assertIn(key, selection(self.work))
        self.assertFalse(read_json(self.path)["papers"][key]["pdf"])
