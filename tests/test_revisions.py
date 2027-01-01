"""Author decisions on a synthetic stellar velocity manuscript, entirely offline."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import Workspace, WorkspaceError, drafting, revisions
from pipeline.cli import main
from pipeline.research import read_json
from utils import step_problems

VELOCITY = Path(__file__).resolve().parents[1] / "design/examples/velocity"
FINDINGS = VELOCITY / "revisions/findings.json"
MODEL = "utils.llm_backend_utils.call_llm_with_text_prompt"
DRAFT = r"""\documentclass{article}
\begin{document}
Time standard: UTC.
Positive velocities indicate recession.
We detected a planet.
\end{document}
"""


class RevisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(step_problems.clear)
        self.work = w = Workspace(tmp.name)
        materials = Path(tmp.name, "sources")
        materials.mkdir()
        for name in ("experimental_log.md", "idea.md"):
            shutil.copy(VELOCITY / "raw_materials" / name, materials)
        drafting.init(w, materials=materials)
        self.draft = Path(w.draft)
        self.draft.write_text(DRAFT)
        self.bib = self.draft.with_name("references.bib")
        self.bib.write_text("% saved bibliography")
        self.plot = Path(w.figures) / "velocity.pdf"
        shutil.copy(VELOCITY / "figures/velocity.pdf", self.plot)
        self.model = self.enterContext(patch(MODEL, side_effect=AssertionError("unexpected model call")))

    def cli(self, action, *args):
        return main([action, "--workdir", self.work.root, *map(str, args)])

    def proposal(self, findings=FINDINGS, expected=0):
        self.assertEqual(self.cli("propose-revisions", "--findings", findings), expected)
        token = self.work.load_state()["propose-revisions"]["review"]
        return Path(self.work.refine_dir, "proposals", token)

    def decide(self, folder):
        return self.cli(
            "apply-revisions",
            "--review",
            folder.name,
            "--accept",
            "detection",
            "--reject",
            "tone",
            "--defer",
            "spacing",
        )

    def test_selection_snapshots_and_question_history(self):
        w = self.work
        folder = self.proposal()
        self.assertEqual(w.latest_draft(), str(self.draft))
        self.assertEqual(w.refine_rounds(), [])
        for name, path in (
            ("sources/template.tex", w.template),
            ("references.bib", self.bib),
            ("figures/velocity.pdf", self.plot),
            ("input_paper.tex", self.draft),
        ):
            self.assertEqual((folder / name).read_bytes(), Path(path).read_bytes())
        self.assertIn("+We take positive", (folder / "proposed.diff").read_text())
        md = (folder / "review.md").read_text()
        for term in ("## Science", "## Formatting", "## Wording", "major", "Evidence in log at line"):
            self.assertIn(term, md)
        edited = DRAFT.replace("Time standard", "Author note.\nTime standard")
        self.draft.write_text(edited)
        self.assertEqual(self.decide(folder), 0)
        out = Path(w.latest_draft())
        self.assertEqual(
            out.read_text(),
            edited.replace("We detected a planet.", read_json(FINDINGS)["findings"][0]["new"]),
        )
        self.assertEqual(self.draft.read_text(), edited)
        self.assertEqual((out.parent / "input_paper.tex").read_text(), edited)
        self.assertNotIn("We take positive", (out.parent / "accepted.diff").read_text())
        decisions = read_json(out.parent / "decisions.json")
        self.assertEqual(decisions["accepted"], ["detection"])
        self.assertEqual(decisions["rejected"], ["tone"])
        self.assertEqual(len(decisions["open_questions"]), 2)
        with self.assertRaisesRegex(SystemExit, "newer manuscript"):
            self.decide(folder)
        empty = Path(w.root, "empty.json")
        empty.write_text(json.dumps({"complete": True, "findings": [], "questions": []}))
        second = self.proposal(empty)
        self.assertEqual(read_json(second / "review.json")["open_questions"], decisions["open_questions"])
        self.assertEqual(
            self.cli("apply-revisions", "--review", second.name, "--resolve", folder.name + "-spacing"), 0
        )
        latest = Path(w.latest_draft())
        self.assertEqual(latest.read_bytes(), out.read_bytes())
        self.assertEqual(len(read_json(latest.parent / "decisions.json")["open_questions"]), 1)
        self.assertEqual(read_json(out.parent / "decisions.json"), decisions)
        self.model.assert_not_called()

    def test_questions_survive_automatic_refinement_and_scratch_copy(self):
        first = self.proposal()
        self.assertEqual(self.decide(first), 0)
        decisions = Path(self.work.latest_draft()).with_name("decisions.json")
        questions = read_json(decisions)["open_questions"]
        empty = Path(self.work.root, "empty.json")
        empty.write_text(json.dumps({"complete": True, "findings": [], "questions": []}))

        def render(texfile_path):
            src = Path(texfile_path)
            shutil.copy(src, src.with_name("final_refined_paper.tex"))
            src.with_name("content_refinement_worklog.json").write_text("{}")
            src.with_name("final_refined_paper.pdf").touch()

        with patch("methods.agents.content_refinement_agent.ContentRefinementAgent.run", side_effect=render):
            self.assertEqual(self.cli("refine", "--review-model", "review"), 0)
        copy = self.draft.with_name("author.tex")
        shutil.copy(self.work.latest_draft(), copy)
        for args in ([], ["--from-tex", copy]):
            with self.subTest(args=args):
                self.assertEqual(self.cli("propose-revisions", "--findings", empty, *args), 0)
                token = self.work.load_state()["propose-revisions"]["review"]
                proposal = Path(self.work.refine_dir, "proposals", token, "review.json")
                self.assertEqual(read_json(proposal)["open_questions"], questions)
        decisions.unlink()
        with self.assertRaisesRegex(SystemExit, "decisions.json"):
            self.cli("apply-revisions", "--review", token)
        with self.assertRaisesRegex(SystemExit, "decisions.json"):
            self.cli("propose-revisions", "--findings", empty)

    def test_stale_inputs_and_ambiguous_choices(self):
        folder = self.proposal()
        for ids in (["tone"], ["tone", "tone", "spacing"], ["tone", "spacing", "bad"]):
            with self.assertRaisesRegex(WorkspaceError, "exactly once"):
                revisions.apply(self.work, review=folder.name, accept=["detection"], reject=ids)
        for path in (
            self.plot,
            self.bib,
            Path(self.work.template),
            Path(self.work.log),
            Path(self.work.idea),
        ):
            before = path.read_bytes()
            path.write_bytes(before + b"x")
            with self.assertRaisesRegex(SystemExit, "sources or build files changed"):
                self.decide(folder)
            path.write_bytes(before)
        for change in (
            "Not detected.",
            "We detected a planet. We detected a planet.",
            "False: We detected a planet.",
        ):
            self.draft.write_text(DRAFT.replace("We detected a planet.", change))
            with self.assertRaisesRegex(SystemExit, "exactly once|Context changed"):
                self.decide(folder)
        (folder / "review.json").write_text("{}")
        with self.assertRaisesRegex(SystemExit, "archived inputs changed"):
            self.decide(folder)
        self.assertFalse(self.work.refine_rounds())

    def test_invalid_or_incomplete_review_is_visible_and_cannot_advance(self):
        f = Path(self.work.root, "in.json")
        for kind in ("incomplete", "missing", "invented", "duplicate", "overlap", "malformed"):
            data = read_json(FINDINGS)
            items = data["findings"]
            if kind == "incomplete":
                data["complete"] = False
            elif kind == "missing":
                items[0]["old"] = "never written"
            elif kind == "invented":
                items[0]["evidence"]["quote"] = "never recorded"
            elif kind == "duplicate":
                items[0]["id"] = items[1]["id"]
            elif kind == "overlap":
                items[0]["old"] = "indicate recession."
            f.write_text("{" if kind == "malformed" else json.dumps(data))
            with self.subTest(kind=kind):
                folder = self.proposal(f, expected=3)
                self.assertIn("incomplete", (folder / "review.md").read_text())
                self.assertEqual(f.read_bytes(), (folder / "response.json").read_bytes())
                with self.assertRaisesRegex(SystemExit, "Incomplete review"):
                    self.decide(folder)
                self.assertEqual(self.work.latest_draft(), str(self.draft))

    def test_changes_during_build_cannot_publish_stale_assets(self):
        folder = self.proposal()

        def compile_and_edit(output):
            self.plot.write_bytes(b"new figure")
            return str(output.with_suffix(".pdf"))

        with (
            patch("pipeline.revisions.build_draft", side_effect=compile_and_edit),
            self.assertRaisesRegex(WorkspaceError, "changed during application"),
        ):
            revisions.apply(
                self.work, review=folder.name, accept=["detection"], reject=["spacing", "tone"], build=True
            )
        self.assertFalse(self.work.refine_rounds())

    def test_changed_supporting_quote_invalidates_a_selected_edit(self):
        data = read_json(FINDINGS)
        data["findings"][0]["evidence"] = {"source": "draft", "quote": "Time standard: UTC."}
        source = Path(self.work.root, "review.json")
        source.write_text(json.dumps(data))
        folder = self.proposal(source)
        self.draft.write_text(DRAFT.replace("UTC", "TDB"))
        with self.assertRaisesRegex(SystemExit, "Draft evidence changed"):
            self.decide(folder)
        self.assertFalse(self.work.refine_rounds())

    def test_configured_review_and_build_failure(self):
        self.model.side_effect = None
        self.model.return_value = {"parsed_response": read_json(FINDINGS)}
        self.assertEqual(self.cli("propose-revisions", "--model", "test-model"), 0)
        self.assertEqual(self.model.call_args.args[1], "test-model")
        self.assertIn("We detected a planet.", self.model.call_args.args[0])
        token = self.work.load_state()["propose-revisions"]["review"]
        with (
            patch("pipeline.revisions.build_draft", return_value=None),
            self.assertRaisesRegex(WorkspaceError, "Build failed"),
        ):
            revisions.apply(
                self.work, review=token, accept=["detection"], reject=["spacing", "tone"], build=True
            )
        self.assertEqual(self.work.latest_draft(), str(self.draft))
        self.model.side_effect = RuntimeError("provider unavailable")
        self.assertEqual(self.cli("propose-revisions", "--model", "test-model"), 3)
        self.assertEqual(self.work.load_state()["propose-revisions"]["status"], "incomplete")
