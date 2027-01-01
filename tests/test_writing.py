"""Exercise reviewed and generated inputs without a model, keys or a network."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import Workspace, WorkspaceError, drafting, figures, manuscript
from pipeline.cli import main
from pipeline.research import read_json, research
from pipeline.tex_build import build_draft
from utils import step_problems

VELOCITY = Path(__file__).resolve().parents[1] / "design/examples/velocity"
EXAMPLE = VELOCITY / "writing"
WRITER = "methods.agents.section_writing_agent.call_llm_with_images"
TEX = shutil.which("pdflatex") and shutil.which("bibtex")


class WritingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(step_problems.clear)
        step_problems.clear()
        self.work = work = Workspace(tmp.name)
        drafting.init(work, materials=VELOCITY / "raw_materials", cutoff="2026-01")
        self.draft = Path(work.draft)
        self.template = Path(work.template)
        self.claims = read_json(EXAMPLE / "claims.json")
        shutil.copy(EXAMPLE / "template.tex", self.template)
        shutil.copy(EXAMPLE / "literature_passages.json", work.materials)
        plot = VELOCITY / "figures"
        figures.add_figure(
            work,
            file=plot / "velocity.pdf",
            values=plot / "values.json",
            caption=read_json(VELOCITY / "template/figures/info.json")[0]["caption"],
            verification="Private verification notes",
        )

    def fixed(self):
        shutil.copy(VELOCITY / "outline.json", self.work.outline)
        research(self.work, mode="library-only")
        drafting.literature(self.work, claims=EXAMPLE / "claims.json", no_compile=True)

    def assemble(self):
        with (
            patch(WRITER, side_effect=AssertionError("unexpected model call")),
            patch("pipeline.drafting.compile_tex", return_value=str(self.draft)),
        ):
            drafting.write(self.work, from_outline=True)
        return self.draft.read_text()

    def test_reviewed_manuscript(self):
        self.fixed()
        text = self.assemble()
        self.assertTrue(text.startswith(self.template.read_text().split("% ORCHESTRA")[0]))
        self.assertIn(r"\citet{Calibration}", text)
        self.assertIn(r"\citep{Control}", text)
        results, discussion = text.split(r"\section{Results}")[1].split(r"\section{Discussion}")
        self.assertIn("independent standard errors in quadrature", text)
        self.assertIn("fixed wavelength solution", text)
        for fields in [
            r"Target & Fixed calibration & $+7.30 \pm 0.20$ m/s & standard error & provisional",
            r"Comparison & Fixed calibration & $+7.50 \pm 0.20$ m/s & standard error & provisional",
            r"Target & Drift correction & $-0.20 \pm 0.28$ m/s & standard error & current",
        ]:
            self.assertIn(fields, results)
        self.assertNotIn("+7.03", text)
        self.assertNotIn("suggests instrumental drift", results)
        self.assertIn("cannot exclude stellar variability", discussion)
        self.assertIn("consistent with zero", discussion)
        self.assertIn("figures/velocity.pdf", results)
        self.assertIn("f-985bc3313fd4", results)
        self.assertNotIn("Private verification notes", text)
        report = read_json(self.draft.with_name("raw_draft_paper_review.json"))
        self.assertFalse(report["measurements"])
        self.assertEqual(len(report["opening"]), 3)
        self.assertEqual(report["counts"]["incomplete"], 3)

    def test_generated_inputs_and_writer_errors_are_distinct(self):
        plan = read_json(VELOCITY / "outline.json")
        last = plan["section_plan"][-1]["subsections"][0]
        last["content_bullets"][0] = "A confirmed planet explains the observations."
        first = plan["section_plan"][0]["subsections"][0]
        first["content_bullets"][-1] = "Passband: unknown"
        log = Path(self.work.log)
        log.write_text(log.read_text().replace("Passband: optical", "Passband: unknown"))
        from pipeline.review import _sources, source_inventory

        records = source_inventory(self.work, *_sources(self.work))
        first["claim_links"][-1]["evidence_ids"] = [
            p["id"] for p in records["passages"] if p["text"] == "Passband: unknown"
        ]
        with patch(
            "methods.agents.outline_agent.call_gemini_with_contents",
            return_value={"parsed_response": plan},
        ):
            drafting.outline(self.work)
        self.assertIn("discovery", str(step_problems.problems()))
        research(self.work, mode="automatic", frozen=VELOCITY.parent / "literature/catalog.json")
        self.claims["introduction"][0]["text"] = (
            "How does calibration change the apparent velocity shift?"
        )
        with patch(
            "methods.agents.literature_review_agent.call_gemini_with_contents",
            return_value={"parsed_response": self.claims},
        ):
            drafting.literature(self.work, no_compile=True)
        step_problems.clear()
        text = self.assemble()
        self.assertIn("What is the Passband", str(step_problems.problems()))
        self.assertIn("Withheld prose", str(step_problems.problems()))
        self.assertNotIn("confirmed planet", text)
        self.assertNotIn("Passband:", text)
        self.assertIn(self.claims["introduction"][0]["text"], text)
        step_problems.clear()
        faulty = text.replace("+7.30", "+71.83")
        with (
            patch(WRITER, return_value={"parsed_response": faulty}) as writer,
            patch("pipeline.drafting.compile_tex", return_value=str(self.draft)),
        ):
            drafting.write(self.work)
        self.assertNotIn("Private verification notes", writer.call_args.kwargs["prompt"])
        report = read_json(self.draft.with_name("raw_draft_paper_review.json"))
        self.assertIn("71.83", [row["number"] for row in report["measurements"]])

    def test_reject_changed_template_keys_figures_and_tables_before_promotion(self):
        self.fixed()
        text = self.assemble()
        for old, new in [
            ("aastex701", "article"),
            (r"\bibliography{references}", r"\bibliography{other}"),
            (r"\citet{Calibration}", r"\citet{Imaginary}"),
            ("velocity.pdf", "new.pdf"),
            ("Bars show standard errors", "Bars show standard deviations"),
            (r"\ref{fig:velocity}", r"\ref{fig:missing}"),
            (r"\ref{tab:measurements-3}", r"\ref{tab:missing}"),
            (r"\ref{tab:measurements-3}", "1"),
        ]:
            with (
                self.subTest(change=new),
                patch(WRITER, return_value={"parsed_response": text.replace(old, new)}),
                patch("pipeline.drafting.compile_tex", side_effect=AssertionError("build")),
                self.assertRaises(WorkspaceError),
            ):
                drafting.write(self.work)
            self.assertEqual(self.draft.read_text(), text)

    def test_unmarked_opening_and_author_edits(self):
        original = (
            r"\section{Introduction}My edits.\section{Related Work}Edited review.\section{Data}"
        )
        manuscript.protect_template(original, original + "New data.")
        for phrase in ("My edits.", "Edited review."):
            with self.assertRaisesRegex(WorkspaceError, "Opening changed"):
                manuscript.protect_template(original, original.replace(phrase, "Replacement."))

    def test_missing_engine_keeps_editable_tex_and_retires_old_pdf(self):
        self.fixed()
        pdf = self.draft.with_suffix(".pdf")
        pdf.write_bytes(b"old")
        with patch.dict("os.environ", {"PATH": ""}):
            code = main(["write", "--workdir", self.work.root, "--from-outline"])
        self.assertEqual(code, 3)
        self.assertTrue(self.draft.exists())
        self.assertFalse(pdf.exists())
        self.assertFalse(self.work.load_state()["write"]["compiled"])
        self.assertIn("Install TeX Live", self.draft.with_suffix(".build.log").read_text())

    @unittest.skipUnless(TEX, "requires pdfLaTeX and BibTeX")
    def test_real_build_rejects_stale_label_and_checks_bibtex(self):
        self.fixed()
        self.assertEqual(main(["write", "--workdir", self.work.root, "--from-outline"]), 0)
        self.assertTrue(self.work.load_state()["write"]["compiled"])
        self.assertIn("$ bibtex", self.draft.with_suffix(".build.log").read_text())
        self.draft.with_suffix(".aux").write_text(r"\newlabel{tab:gone}{{99}{1}}")
        self.draft.write_text(
            self.draft.read_text().replace(r"\ref{tab:measurements-3}", r"\ref{tab:gone}")
        )
        self.assertIsNone(build_draft(self.draft))
        self.assertFalse(self.draft.with_suffix(".pdf").exists())


if __name__ == "__main__":
    unittest.main()
