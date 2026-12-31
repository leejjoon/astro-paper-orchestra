"""Exercise the same source checks as the worker without importing the worker SDK."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from methods.literature_tasks import search_tasks
from methods.materials import inventory, quantities, render_inventory
from methods.outline import body_headings, outline_parts, review_warnings
from pipeline.cli import main

ROOT = Path(__file__).resolve().parents[1]


def plan(*titles, text="Discuss the methods."):
    return {
        "section_plan": [
            {"section_title": t, "subsections": [{"content_bullets": [text]}]} for t in titles
        ]
    }


def warnings(outline, log="", figures=(), template=r"\section{Results}"):
    return "\n".join(
        message
        for _, message in review_warnings(
            outline, figures, template=template, idea="", experimental_log=log
        )
    )


class ReviewTests(unittest.TestCase):
    def test_metadata_needs_an_inline_value(self):
        lead = "We used the following settings:\nHyperparameters:"
        log = lead + "\nPassband: optical\nStandard error 0.20."
        report = inventory(
            idea="Test calibration.", experimental_log=log,
            user_figures=[], must_cite="required",
        )
        self.assertFalse(report["questions"])
        self.assertFalse(warnings(plan("Results", text="Standard error 0.20."), log))
        for marker in ("unknown.", "N/A", "?"):
            records = "Passband: optical\n# Next run\nPassband: " + marker
            self.assertIn("missing passband", warnings(plan("Results"), records))
            self.assertFalse(warnings(plan("Results", text="What was the passband?"), records))

    def test_neutral_results_and_leading_research_text(self):
        outline = plan("Results", text="The target exhibits a shift. No confirmed detection.")
        self.assertFalse(warnings(outline))
        outline["intro_related_work_plan"] = {
            "related_work_strategy": {"overview": "Our confirmed planets"}
        }
        self.assertIn("assumed discovery", warnings(outline))

    def test_optional_and_malformed_search_lists(self):
        outline = plan("Results")
        sub = outline["section_plan"][0]["subsections"][0]
        sub["citation_hints"] = None
        outline["intro_related_work_plan"] = None
        self.assertFalse(warnings(outline))
        self.assertEqual(search_tasks(outline), [])
        intro = {"search_directions": None}
        outline["intro_related_work_plan"] = {"introduction_strategy": intro}
        self.assertFalse(warnings(outline))
        for value in ("stellar variability", [{}]):
            intro["search_directions"] = value
            self.assertIn("list of search phrases", warnings(outline))
            with self.assertRaisesRegex(ValueError, "search_directions"):
                search_tasks(outline)

    def test_journal_instructions(self):
        for name in ("aastex7", "openjournal", "iclr2025", "cvpr2025"):
            folder = ROOT / "templates" / name
            template = (folder / "template.tex").read_text()
            for structured in (True, False):
                with self.subTest(name=name, structured=structured):
                    instructions = outline_parts(
                        idea="",
                        experimental_log="",
                        template=template,
                        guidelines=(folder / "guidelines.md").read_text(),
                        user_figures=[],
                        cutoff_date="2025-11",
                        structured=structured,
                    )[0]
                    self.assertIn("2025-11", instructions)
                    if name in ("aastex7", "openjournal"):
                        for term in (
                            "telescope",
                            "calibration",
                            "uncertainty",
                            "simulations",
                            "upper limits",
                        ):
                            self.assertIn(term, instructions)
                        self.assertEqual(
                            "Use the following object layout" in instructions, not structured
                        )
                        expected = ["Abstract", "Data", "Method", "Results", "Discussion", "Summary"]
                        if name == "openjournal":
                            expected.append("Data Availability")
                        self.assertEqual(body_headings(template), expected)
                    else:
                        self.assertNotIn("astronomy journal article", instructions)

    def test_incomplete_plan_never_passes_review(self):
        for section in (
            None,
            {},
            {"section_title": "Results", "subsections": [{"content_bullets": "abc"}]},
        ):
            self.assertIn("nonempty content bullets", warnings({"section_plan": [section]}))

    def test_sections(self):
        template = "\\section{Introduction}\n\\section{Data}\n\\section*{Results}\n"
        self.assertFalse(warnings(plan("1. Data", "Results"), template=template))
        self.assertIn("section order", warnings(plan("Results", "Data"), template=template))
        issues = warnings(plan("Results", "results", "Conclusion"), template=template)
        for word in ("missing", "Repeated", "Unexpected"):
            self.assertIn(word, issues)

    def test_numbers_references_and_claims(self):
        log = "Median −2 ± 0.1 counts for 20 targets. See Eq. (4) and Fig. 2."
        outline = plan(
            "Results", text=r"First detection at 2 counts. See Eq. (4), Fig. 3 and \eqref{fake}."
        )
        issues = warnings(outline, log)
        for fragment in (
            "novelty",
            "Value 2 absent",
            "-2 (line 1)",
            "20 (line 1)",
            "figure 3",
            "reference fake",
        ):
            self.assertIn(fragment, issues)
        self.assertNotIn("Check equation 4", issues)
        self.assertNotIn("Value 3", issues)
        self.assertFalse(warnings(plan("Results", text=log), log))
        self.assertIn("equation 1", warnings(plan("Results", text="Equation 1")))
        self.assertIn("figure 1", warnings(plan("Results", text="Fig. 1")))

    def test_normalization(self):
        text = "1. Fig. 8, Eq. (6), field_10.pdf, 1,200 stars, −1.2 × 10⁻⁵, .5, and 2."
        self.assertEqual([token for _, token in quantities(text)], ["1,200", "-1.2e-5", ".5", "2"])
        self.assertFalse(warnings(plan("Results", text="1200 stars, -0.000012, 0.5 and 2"), text))

    def test_figures_require_filename_in_bullets(self):
        figures = [{"name": "residuals.pdf"}, {"name": "sky map.pdf"}]
        outline = plan("Results", text="Discuss residuals in other.pdf.")
        outline["section_plan"][0]["subsections"][0]["citation_hints"] = ["residuals.pdf"]
        issues = warnings(outline, figures=figures)
        self.assertIn("residuals.pdf", issues)
        self.assertIn("Unregistered figure file other.pdf", issues)
        self.assertFalse(
            warnings(plan("Results", text="Use residuals.pdf and sky map.pdf."), figures=figures)
        )

    def test_source_inventory(self):
        report = inventory(
            idea="# Goals\nCompare fields.\n# Method\nStacking",
            experimental_log="TODO\n\nNo uncertainties available.",
            user_figures=[{"name": "sky.pdf", "verification": "hidden"}],
            must_cite="# comment\n2022paper | body | context",
            must_cite_bib="@article{ApJ,\nauthor={Someone}}",
        )
        self.assertEqual(report["passages"][0]["line"], 2)
        self.assertIn("method", report["passages"][1]["tags"])
        self.assertEqual([r["key"] for r in report["requiredReferences"]], ["2022paper", "ApJ"])
        self.assertEqual(report["requiredReferences"][0]["placement"], "body")
        markdown = render_inventory(report)
        self.assertNotIn("hidden", markdown)
        for fragment in ("caption", "uncertainty", "quantitative", "experimental_log.md line 1"):
            self.assertIn(fragment, markdown)

    def test_offline_commands_use_current_records_and_keep_previous_reports(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            work = Path(directory)
            raw = work / "raw_materials"
            raw.mkdir()
            latex = work / "latex_writeup"
            (latex / "figures").mkdir(parents=True)
            (work / "config.json").write_text(
                json.dumps({"experimental_log_filename": "observations.md"})
            )
            (raw / "idea.md").write_text("Compare sky subtraction methods.")
            (raw / "observations.md").write_text("Measured 2 counts.")
            (raw / "must_cite.txt").write_text("key | intro | survey")
            (latex / "figures/info.json").write_text('[{"name":"plot.png","source":"plotting_agent"}]')
            (latex / "template.tex").write_text(r"\section{Results}")
            proposal = json.dumps(plan("Results", text="Measured 4 counts."))
            (work / "outline.json").write_text(proposal)
            for step in ("materials", "review-outline"):
                self.assertEqual(main([step, "--workdir", directory]), 0)
            self.assertIn("observations.md L1", (work / "materials.md").read_text())
            self.assertIn("survey", (work / "materials.md").read_text())
            self.assertEqual(json.loads((work / "materials.json").read_text())["figures"], [])
            report = work / "outline-review.json"
            self.assertIn("observations.md", report.read_text())
            self.assertEqual(len(json.loads(report.read_text())["warnings"]), 2)
            (raw / "observations.md").write_text("Measured 4 counts.")
            self.assertEqual(main(["review-outline", "--workdir", directory]), 0)
            self.assertFalse(json.loads(report.read_text())["warnings"])
            self.assertTrue(list((work / "history").glob("*/outline-review.json")))
            self.assertEqual((work / "outline.json").read_text(), proposal)
