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
