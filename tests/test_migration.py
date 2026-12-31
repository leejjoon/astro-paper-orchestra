"""Offline migration of a legacy manuscript without regenerating any prose."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from methods.literature_inputs import bib_entries
from pipeline import Workspace, WorkspaceError, drafting
from pipeline.cli import main
from pipeline.migration import migrate_literature
from pipeline.refinement import refine
from pipeline.research import read_json, reading_list, research, selection
from utils import step_problems

EXAMPLE = Path(__file__).resolve().parents[1] / "design/examples/literature"
ADS = "2020ApJ...123..456A"


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = w = Workspace(tmp.name)
        self.addCleanup(step_problems.clear)
        network = patch("requests.sessions.Session.request", side_effect=AssertionError("network"))
        network.start()
        self.addCleanup(network.stop)
        drafting.init(w, materials=EXAMPLE / "raw_materials", cutoff="2026-01")
        shutil.copy(EXAMPLE / "outline.json", w.outline)
        raw = Path(w.materials)
        (raw / "must_cite.txt").write_text(ADS + " | intro | Discuss the observing program.\n")
        self.policy = raw / "citation_policy.yaml"
        self.policy.write_text("papers:\n  Control: {policy: excluded}\n")
        self.bib = (
            (raw / "must_cite.bib").read_text()
            + (raw / "references.bib").read_text()
            + "@article{Atlas2020, title={Observing program}, year={2020},\n"
            + " adsurl={https://ui.adsabs.harvard.edu/abs/"
            + ADS
            + "}}\n"
            + "@article{Other, title={Comparison survey}, year={2019}}\n"
        )
        self.mapping = {
            "Calibration": {"title": "The calibration method", "year": 2020},
            "Atlas2020": {"title": "Observing program", "abstract": "Observed nightly."},
            "Control": {"title": "A stable RV control"},
            "Other": {"title": "Comparison survey"},
        }
        Path(w.lit_dir).mkdir()
        Path(w.citation_map).write_text(json.dumps(self.mapping))
        self.source = Path(w.lit_dir) / "references.bib"
        self.source.write_text(self.bib)
        Path(w.latex, "references.bib").write_text(self.bib)
        Path(w.template).write_text(r"Author introduction \citep{Atlas2020}.")
        Path(w.draft).write_text(r"Author body \citep{Calibration,Atlas2020}.")
        self.latest = Path(w.refine_dir, "round_1", "final_refined_paper.tex")
        self.latest.parent.mkdir(parents=True)
        self.latest.write_text(Path(w.draft).read_text() + r" Edited by hand \citep{Other}.")
        self.latest.with_name("references.bib").write_text(self.bib)
        w.mark("literature", model="previous")
        w.mark("refine_round_1", model="previous")

    def files(self):
        return {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()}

    def cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["migrate-literature", "--workdir", self.work.root, *args]), 0)
        return output.getvalue()

    def replace_bibliographies(self, text):
        for path in (
            self.source,
            Path(self.work.latex, "references.bib"),
            self.latest.with_name("references.bib"),
        ):
            path.write_text(text)

    def test_conflicting_map_authors_block_transfer_of_abstract(self):
        self.replace_bibliographies(
            self.bib.replace(
                "title={Comparison survey}", "title={Comparison survey}, author={{Davis}, Ellen}"
            )
        )
        self.mapping["Other"].update(year=2019, abstract="A survey result.")
        for authors in (["Smith, John"], ["Davis, John"], ["Davis, Ellen", "Smith, John"], "Davis"):
            with self.subTest(authors=authors):
                self.mapping["Other"]["authors"] = authors
                Path(self.work.citation_map).write_text(json.dumps(self.mapping))
                before = self.files()
                for apply in (False, True):
                    with self.assertRaisesRegex(WorkspaceError, "authors.*Other"):
                        migrate_literature(self.work, apply=apply)
                    self.assertEqual(before, self.files())

        self.mapping["Other"]["authors"] = ["Ellen Davis"]
        Path(self.work.citation_map).write_text(json.dumps(self.mapping))
        self.cli("--apply")
        self.assertEqual(selection(self.work)["Other"]["abstract"], "A survey result.")

    def test_string_definitions_survive_migration_and_review(self):
        bib = '@string{short = "Test"}\n@string{mag = short # " Journal"}\n' + self.bib.replace(
            "title={Comparison survey}", "title={Comparison survey}, journal=mag"
        )
        self.replace_bibliographies(bib)
        self.cli("--apply")
        first = self.source.read_bytes()
        for review in (False, True):
            if review:
                research(self.work, review=True)
            self.assertEqual(self.source.read_bytes(), first)
            self.assertEqual(selection(self.work)["Other"]["venue"], "Test Journal")
            imported = {paper["key"]: paper for paper in bib_entries(self.source, [])}
            self.assertEqual(imported["Other"]["venue"], "Test Journal")
            drafting.check_manuscript(self.work, self.latest)
        self.assertEqual(self.latest.with_name("references.bib").read_text(), bib)

    def test_string_doi_survives_migration_research_and_writer_validation(self):
        from citations.bibliography import bib_papers

        bib = '@string{pub="https://doi.org/10.1234/"}\n' + self.bib.replace(
            "title={Comparison survey}", 'title={Comparison survey}, doi=pub # "Case"'
        )
        self.replace_bibliographies(bib)
        self.cli("--apply")
        work = self.work
        original = self.latest.with_name("references.bib").read_bytes()
        frozen = self.root / "catalog.json"
        atlas = {"bibcode": ADS, "title": "Observing program", "year": 2020}
        frozen.write_text(json.dumps({"identifier": {"ads:" + ADS: [atlas]}}))
        for opts in ({"mode": "library-only", "frozen": frozen}, {"review": True}):
            research(work, **opts)
            self.assertEqual(read_json(reading_list(work))["papers"]["Other"]["ids"], ["doi:10.1234/case"])
            drafting.check_manuscript(work, self.latest)
            paper, = bib_papers(["Other"], work.library_bib())
            self.assertEqual(paper["bibcode"], "doi-10.1234_Case")
            self.assertEqual(self.latest.with_name("references.bib").read_bytes(), original)

    def test_adopt_and_continue_without_generation(self):
        w = self.work
        before = self.files()
        for command in (selection, research, drafting.write, refine):
            with self.assertRaisesRegex(WorkspaceError, "migrate-literature"):
                command(w)
        preview = self.cli()
        self.assertIn("Atlas2020  ads:" + ADS + "  must_cite", preview)
        self.assertIn("excluded (withheld)", preview)
        self.assertEqual(self.files(), before)
        self.cli("--apply")
        for path, content in before.items():
            if path not in (Path(w.state_path), Path(w.citation_map), self.source):
                self.assertEqual(path.read_bytes(), content)
        (backup,) = Path(w.history).glob("migrate-literature_*")
        self.assertEqual((backup / "state.json").read_bytes(), before[Path(w.state_path)])
        self.assertEqual(read_json(backup / "literature_agent_output/citation_map.json"), self.mapping)
        self.assertEqual(w.latest_draft(), str(self.latest))
        allowed = selection(w)
        self.assertEqual(set(allowed), {"Calibration", "Atlas2020", "Other"})
        self.assertEqual(allowed["Calibration"]["policy"], "must_cite")
        self.assertEqual(allowed["Atlas2020"]["policy"], "must_cite")
        self.assertEqual(allowed["Atlas2020"]["abstract"], "Observed nightly.")
        self.assertNotIn("Control", w.library_bib())
        after = self.files()
        self.assertIn("Nothing changed", self.cli("--apply"))
        self.assertEqual(self.files(), after)
        research(w, review=True)
        self.assertEqual(selection(w), allowed)
        drafting.check_manuscript(w, w.template)

        def render(texfile_path):
            src = Path(texfile_path)
            self.assertEqual(src.read_text(), self.latest.read_text())
            shutil.copy(src, src.with_name("final_refined_paper.tex"))
            src.with_name("content_refinement_worklog.json").write_text("{}")
            src.with_name("final_refined_paper.pdf").touch()

        with patch(
            "methods.agents.content_refinement_agent.ContentRefinementAgent.run", side_effect=render
        ):
            self.assertEqual(Path(refine(w, review_model="review")).parent.name, "round_2")
        self.policy.write_text(self.policy.read_text() + "  Other: {policy: excluded}\n")
        with self.assertRaisesRegex(WorkspaceError, "inputs changed"):
            refine(w)
        research(w, review=True)
        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            refine(w)

    def test_missing_identifier_requires_verified_binding(self):
        self.replace_bibliographies(self.bib.replace("adsurl=", "note="))
        before = self.files()
        with self.assertRaisesRegex(WorkspaceError, "--bind"):
            migrate_literature(self.work, apply=True)
        self.assertEqual(before, self.files())
        self.cli("--bind", "Atlas2020=" + ADS, "--apply")
        self.assertEqual(selection(self.work)["Atlas2020"]["policy"], "must_cite")
        drafting.check_manuscript(self.work, self.latest)

    def test_conflicts_leave_workspace_unchanged(self):
        original = self.files()
        for path, content in (
            (self.source, self.bib + self.bib),
            (self.source, self.bib.replace("Atlas2020", "Different")),
            (self.source, self.bib.replace("Comparison survey", "Unrelated study")),
            (self.latest.with_name("references.bib"), self.bib.replace(ADS, ADS[:-1] + "B")),
            (self.policy, "papers:\n  Atlas2020: {policy: excluded}\n"),
            (
                self.policy,
                "papers:\n  Control: {policy: excluded}\n  doi:10.0000/control: {policy: may_cite}\n",
            ),
            (self.latest, self.latest.read_text() + r"\citep{Control}"),
        ):
            with self.subTest(path=path):
                path.write_text(content)
                before = self.files()
                with self.assertRaises(WorkspaceError):
                    migrate_literature(self.work, apply=True)
                self.assertEqual(self.files(), before)
                path.write_bytes(original[path])

    def test_preserve_map_decisions_and_reject_conflicting_bindings(self):
        self.mapping["Control"]["policy"] = "excluded"
        self.mapping["Other"]["policy"] = "must_cite"
        Path(self.work.citation_map).write_text(json.dumps(self.mapping))
        self.policy.write_text("papers:\n  Control: {policy: may_cite}\n")
        with self.assertRaisesRegex(WorkspaceError, "conflicting decisions"):
            migrate_literature(self.work, apply=True)
        self.policy.write_text("papers: {}\n")
        with self.assertRaisesRegex(WorkspaceError, "Conflicting identifier"):
            migrate_literature(self.work, apply=True, bind=["Control=10.0000/new"])
        self.assertFalse(reading_list(self.work).exists())
        self.cli("--apply")
        allowed = selection(self.work)
        self.assertNotIn("Control", allowed)
        self.assertEqual(allowed["Other"]["policy"], "must_cite")
        with patch("methods.agents.section_writing_agent.SectionWritingAgent") as writer:
            Path(self.work.template).write_text(r"Unapproved \citep{Control}.")
            with self.assertRaisesRegex(WorkspaceError, "outside the selection"):
                drafting.write(self.work)
            writer.assert_not_called()

    def test_no_implicit_evidence_approval_or_recovery_of_deleted_list(self):
        w = self.work
        Path(w.materials, "literature_passages.json").write_text('{"passages":[]}')
        self.assertIn("--claims", self.cli("--apply"))
        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            drafting.check_manuscript(w, self.latest)
        reading_list(w).unlink()
        with self.assertRaisesRegex(WorkspaceError, "Restore"):
            migrate_literature(w, apply=True)
