"""Offline author plot registration, manuscript review and replacement."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pipeline import Workspace, WorkspaceError, drafting, figures, verification
from pipeline.cli import main

STUDY = Path(__file__).resolve().parents[1] / "design/examples/velocity"
PLOT = STUDY / "figures"
SCRIPT = PLOT / "plot_velocity.py"
CAPTION = json.loads((STUDY / "template/figures/info.json").read_text())[0]["caption"]
DRAFT = (PLOT / "draft.tex").read_text()


class FigureReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(redirect_stdout(io.StringIO()))
        self.root = Path(tmp.name)
        self.work = Workspace(tmp.name)
        drafting.init(self.work, materials=STUDY / "raw_materials", template=STUDY / "template")
        shutil.copy(STUDY / "outline.json", self.work.outline)
        self.draft = Path(self.work.draft)
        self.draft.write_text(DRAFT)
        self.image = Path(self.work.figures, "velocity.pdf")
        self.register()

    def register(self, folder=PLOT, caption=CAPTION):
        main(
            [
                "add-figure",
                "--workdir",
                self.work.root,
                "--file",
                str(folder / "velocity.pdf"),
                "--data",
                self.work.log,
                "--script",
                str(SCRIPT),
                "--caption",
                caption,
                "--values",
                str(folder / "values.json"),
                "--provenance",
                "Synthetic calibration",
                "--verification",
                "private review note",
            ]
        )

    def report(self):
        main(["review-figures", "--workdir", self.work.root])
        return json.loads((self.root / "figure-review.json").read_text())

    def plot(self):
        return self.report()["figures"]["velocity.pdf"]

    def test_checked_plot_and_separate_evidence(self):
        self.draft.write_text(
            DRAFT.replace(
                r"\end{document}",
                "Figure~\\ref{fig:velocity}: Bars show standard errors.\n"
                "Figure~\\ref{fig:velocity} uses circular markers.\n" + r"\end{document}",
            )
        )
        report = self.report()
        self.assertFalse(report["issues"])
        item = report["figures"]["velocity.pdf"]
        self.assertFalse(item["issues"])
        self.assertEqual(item["placements"][0]["labels"], ["fig:velocity"])
        refs = item["references"]
        self.assertEqual([r["checkedPanel"] for r in refs[:3]], ["a", "a", "b"])
        self.assertFalse(any(r["issues"] for r in refs))
        self.assertIn("caption", refs[3]["review"])
        self.assertIn("Inspect the image", refs[4]["review"])
        self.assertNotIn("private review note", json.dumps(report))
        for role, original in [
            ("values", PLOT / "values.json"),
            ("script", SCRIPT),
            ("data", Path(self.work.log)),
        ]:
            archived = self.root / "figure_sources" / item["inputs"][role]["sha256"]
            self.assertEqual(archived.read_bytes(), original.read_bytes())
        sources = verification.numerical_review(self.work, None, None)[2]
        self.assertIn("-0.20 ± 0.28 m/s", sources["Plotted values for velocity.pdf (b)"])

    def test_misreading_panel_and_uncertainty(self):
        for original, wrong, expected in (
            ("+7.30", "+7.40", "Value absent"),
            ("(a) shows", "(b) shows", "Value absent"),
            ("(a) shows", "(z) shows", "No verified data"),
            ("(a) shows", "shows", "specific panel"),
            ("0.20$ m/s", "0.20$ km/s", "Unit differs"),
            ("0.20$", "0.25$", "Uncertainty differs"),
            ("for Target.", "for Comparison.", "sample differs"),
            ("for Target.", "for Target. Errors are standard deviations.", "convention"),
            (r"shows $+7.30 \pm 0.20$ m/s for Target.", "uses standard deviations.", "convention"),
        ):
            with self.subTest(wrong=wrong):
                self.draft.write_text(DRAFT.replace(original, wrong, 1))
                ref = self.plot()["references"][0]
                self.assertEqual(ref["line"], 11)
                self.assertIn(expected, str(ref["issues"]))

    def test_numeric_sample_id_is_not_a_measurement(self):
        values = self.root / "values.json"
        values.write_text((PLOT / "values.json").read_text().replace("Target", "Target 42"))
        figures.add_figure(self.work, file=self.image, caption=CAPTION, values=values)
        self.draft.write_text(DRAFT.replace(r"$+7.30 \pm 0.20$ m/s for Target", "$+42$ m/s"))
        self.assertIn("Value absent", str(self.plot()["references"][0]["issues"]))
        findings = verification.numerical_review(self.work, None, None)[3]
        self.assertIn("42", [row["number"] for row in findings])

    def test_missing_plot_or_source_and_untracked_caption_edit(self):
        self.image.unlink()
        self.assertIn("Missing figure file", str(self.plot()["issues"]))
        self.assertFalse(self.plot()["panels"])
        self.register()
        index = Path(self.work.figures_info)
        metadata = json.loads(index.read_text())
        metadata[0]["caption"] = "Velocity in km/s with standard deviations."
        index.write_text(json.dumps(metadata))
        self.assertFalse(self.plot()["panels"])
        self.assertIn("outside add-figure", str(self.plot()["issues"]))
        self.register(caption=metadata[0]["caption"])
        issues = str(self.plot()["issues"])
        self.assertIn("caption unit", issues)
        self.assertIn("standard error", issues)
        self.assertIn("needs panel", issues)
        key = self.plot()["inputs"]["script"]["sha256"]
        (self.root / "figure_sources" / key).unlink()
        self.assertFalse(self.plot()["panels"])
        self.assertIn("changed script", str(self.plot()["issues"]))

    def test_repeat_registration_and_explicit_removal_of_old_values(self):
        before = figures.load_figures_info(self.work)
        self.register()
        self.assertEqual(before, figures.load_figures_info(self.work))
        figures.add_figure(self.work, file=self.image, caption=CAPTION)
        item = self.plot()
        self.assertFalse(item["panels"])
        self.assertIn("values", item["replaces"]["changed"])
        self.assertIn("No verified data", str(item["references"][0]["issues"]))

    def test_draft_structure(self):
        self.draft.write_text(
            DRAFT.replace(r"\label{fig:velocity}", "").replace(
                r"\caption", r"\label{fig:velocity}\caption"
            )
        )
        self.assertIn("after the caption", str(self.report()["issues"]))
        self.draft.write_text(
            DRAFT.replace(
                r"\label{fig:velocity}", r"\label{fig:velocity}\label{fig:velocity}"
            ).replace(r"\end{document}", "% \\ref{fig:ignored}\n\\ref{fig:absent}\n\\end{document}")
        )
        issues = str(self.report()["issues"])
        self.assertIn("duplicate label", issues)
        self.assertIn("fig:absent", issues)
        self.assertNotIn("fig:ignored", issues)
        self.draft.write_text(DRAFT.replace("velocity.pdf", "unknown.pdf"))
        self.assertIn("unregistered graphic", str(self.report()["issues"]))
        self.assertIn("No placement", str(self.plot()["issues"]))
        self.draft.unlink()
        self.assertIn("No draft", str(self.report()["issues"]))

    def test_calibration_replacement_tracks_the_affected_lines(self):
        other = self.root / "other.png"
        other.write_bytes(b"unrelated fixture")
        figures.add_figure(self.work, file=other, caption="Control", provenance="Author supplied")
        old, untouched = figures.load_figures_info(self.work)
        log = Path(self.work.log)
        log.write_text(log.read_text().replace("+7.30", "+7.20").replace("-0.20", "-0.30"))
        self.assertIn("material", str(self.plot()["issues"]))
        updated = self.root / "new"
        subprocess.run(
            [sys.executable, str(SCRIPT), self.work.log, str(updated)],
            check=True,
            env={**os.environ, "MPLCONFIGDIR": str(self.root / "mpl")},
        )
        self.register(updated, CAPTION + " Revised mask.")
        new, other_after = figures.load_figures_info(self.work)
        self.assertEqual(untouched, other_after)
        self.assertEqual(other.read_bytes(), Path(self.work.figures, other.name).read_bytes())
        self.assertEqual(old["name"], new["name"])
        self.assertNotEqual(old["revision"], new["revision"])
        self.assertEqual(new["replaces"]["revision"], old["revision"])
        self.assertEqual(set(new["replaces"]["changed"]), {"image", "caption", "values", "data"})
        (backup,) = Path(self.work.history).glob("add-figure_*/latex_writeup/figures/velocity.pdf")
        self.assertEqual(backup.read_bytes(), (PLOT / "velocity.pdf").read_bytes())
        item = self.plot()
        self.assertIn("caption missing or different", str(item["issues"]))
        self.assertEqual([r["line"] for r in item["references"] if r["issues"]], [11, 13])
        self.assertEqual(self.draft.read_text(), DRAFT)
        self.assertIn("Repeat factcheck", (self.root / "figure-review.md").read_text())

    def test_stale_refined_copy_and_modified_input_withhold_values(self):
        folder = Path(self.work.refine_dir, "round_1")
        shutil.copytree(self.work.figures, folder / "figures")
        shutil.copy(self.draft, folder / "final_refined_paper.tex")
        (folder / "figures/velocity.pdf").write_bytes(b"different")
        self.assertIn("differs", str(self.plot()["issues"]))
        self.assertFalse(self.plot()["panels"])
        sources = verification.numerical_review(self.work, None, None)[2]
        self.assertNotIn("Plotted values for velocity.pdf (a)", sources)
        shutil.copy(self.image, folder / "figures/velocity.pdf")
        self.register(caption=CAPTION + " Updated.")
        self.assertIn("different registration", str(self.plot()["issues"]))
        self.assertFalse(self.plot()["panels"])
        shutil.copy(self.work.figures_info, folder / "figures/info.json")
        key = self.plot()["inputs"]["values"]["sha256"]
        (self.root / "figure_sources" / key).write_text("{}")
        self.assertIn("changed values", str(self.plot()["issues"]))
        self.assertFalse(self.plot()["panels"])

    def test_old_round_cannot_supply_caption_notes_or_pdf_after_replacement(self):
        figures.add_figure(
            self.work, file=self.image, caption="Old peak +23.57 m/s.", verification="28.83 m/s."
        )
        folder = Path(self.work.refine_dir, "round_1")
        shutil.copytree(self.work.figures, folder / "figures")
        draft = folder / "final_refined_paper.tex"
        draft.write_text("The peaks are +23.57 m/s and 28.83 m/s.")
        self.assertFalse(verification.numerical_review(self.work, None, None)[3])
        # Change only the registration. Image bytes stay identical. Neither
        # the old nor the new entry has panel data.
        figures.add_figure(
            self.work, file=self.image, caption="New peak +23.00 m/s.", verification="28.00 m/s."
        )
        with patch("subprocess.run") as extract:
            sources, findings = verification.numerical_review(self.work, None, None)[2:4]
            extract.assert_not_called()
        self.assertEqual([f["number"] for f in findings], ["23.57", "28.83"])
        self.assertNotIn("Old peak", str(sources))
        self.assertNotIn("New peak", str(sources))
        main(["review-draft", "--workdir", self.work.root])
        report = json.loads((folder / "final_refined_paper_review.json").read_text())
        self.assertEqual(report["counts"]["measurements"], 2)

    def test_reject_invalid_inputs_and_roll_back_on_write_error(self):
        before = self.image.read_bytes()
        index = Path(self.work.figures_info).read_bytes()
        bad = self.root / "bad.json"
        bad.write_text('{"a": {"points":[]}}')
        new = self.root / "new.pdf"
        new.write_bytes(b"new")
        for options in ({"values": bad}, {"script": self.root / "missing"}):
            with self.assertRaises(WorkspaceError):
                figures.add_figure(self.work, file=new, name="velocity.pdf", caption="x", **options)
        with self.assertRaises(WorkspaceError):
            figures.add_figure(self.work, file=new, name="../velocity.pdf", caption="x")
        with (
            patch.object(figures, "save_figures_info", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            figures.add_figure(self.work, file=new, name="velocity.pdf", caption="x")
        self.assertEqual(self.image.read_bytes(), before)
        self.assertEqual(Path(self.work.figures_info).read_bytes(), index)

    def test_generated_name_collision_does_not_copy_partial_results(self):
        registered = self.image.read_bytes()
        paths = [self.root / "fresh.png", self.root / "velocity.pdf"]
        for path in paths:
            path.write_bytes(b"generated")
        with patch("methods.agents.plotting_agent.PlottingAgent") as plotter:
            plotter.return_value.run.return_value = [{"image_path": str(p)} for p in paths]
            with self.assertRaisesRegex(WorkspaceError, "conflicts"):
                figures.plotting(self.work)
        self.assertEqual(self.image.read_bytes(), registered)
        self.assertFalse(Path(self.work.figures, "fresh.png").exists())
