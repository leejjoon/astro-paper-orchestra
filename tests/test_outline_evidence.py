"""Evidence linkage for astronomy outlines, including corrections and method swaps."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from methods.claims import claim_warnings, valid_links
from methods.evidence import evidence_index
from methods.materials import inventory, render_inventory
from methods.outline import outline_parts
from pipeline.cli import main

IDEA = "Compare per-pixel mean and median stacking."
LOG = (
    "On 20 synthetic stars the median absolute flux error was 9 counts for mean stacking "
    "and 5 counts for median stacking. No real telescope data or uncertainty estimates are available."
)
TABLE = """| Quantity | Method | Value | Unit |
| --- | --- | --- | --- |
| Median absolute flux error | Mean stacking | 9 | counts |
| Median absolute flux error | Median stacking | 5 | counts |
"""


def records(log=LOG):
    return inventory(idea=IDEA, experimental_log=log, user_figures=[])


def plan(text, ids, kind="source"):
    link = {"kind": kind, "evidence_ids": ids}
    return {
        "section_plan": [
            {
                "section_title": "Results",
                "subsections": [{"content_bullets": [text], "claim_links": [link]}],
            }
        ]
    }


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.report = records()
        self.ids = [r["id"] for r in self.report["measurements"]]

    def issues(self, text, ids=None, kind="source"):
        claim = plan(text, self.ids if ids is None else ids, kind)
        return "\n".join(message for _, message in claim_warnings(claim, self.report))

    def test_inventory_and_prompt_share_coordinates(self):
        first, second = self.report["measurements"]
        self.assertEqual(first["method"], "mean stacking")
        self.assertEqual(first["quantity"], "median absolute flux error")
        self.assertEqual(first["value"], "9")
        self.assertEqual(second["unit"], "counts")
        self.assertEqual(second["value"], "5")
        self.assertEqual(first["passageId"], self.report["passages"][1]["id"])
        self.assertNotEqual(*self.ids)
        for structured in (True, False):
            parts = outline_parts(
                idea=IDEA,
                experimental_log=LOG,
                template=r"\documentclass{aastex701}",
                guidelines="",
                cutoff_date="2026-10",
                user_figures=[],
                structured=structured,
            )
            if structured:
                self.assertIn("text, kind, primary_evidence_id", parts[0])
                self.assertNotIn("claim_links", parts[0])
            else:
                self.assertIn("claim_links", parts[0])
            self.assertEqual(json.loads(parts[-1].split("\n", 1)[1]), evidence_index(self.report))
        self.assertIn(first["id"], render_inventory(self.report))

    def test_table_ids_survive_line_shifts_and_unrelated_corrections(self):
        original = records(TABLE)
        corrected = records("\n" + TABLE.replace(" 9 ", " 8 "))
        before, after = (r["measurements"] for r in (original, corrected))
        self.assertEqual(len(before), 2)
        self.assertEqual(after[0]["line"], 4)
        self.assertNotEqual(before[0]["id"], after[0]["id"])
        self.assertEqual(before[1]["id"], after[1]["id"])
        old = plan("Mean stacking: 9 counts", [before[0]["id"]])
        self.assertFalse(valid_links(old, evidence_index(corrected)))
        self.assertIn("stale", str(list(claim_warnings(old, corrected))))

    def test_no_inferred_method_for_ambiguous_numbers(self):
        data = records("Median error 5. Uncalibrated.")
        self.assertFalse(data["measurements"])
        self.assertEqual(data["passages"][1]["numbers"], ["5"])
        self.assertFalse(
            list(claim_warnings(plan("Median error 5.", [data["passages"][1]["id"]]), data))
        )

    def test_incomplete_table_warns_once_and_next_table_still_parses(self):
        partial = (
            "| Quantity | Method | Value | Unit | Sample | Uncertainty |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| Shift | Fixed | +7.30 | m/s | Target | 0.20 |\n"
            "| Shift | Fixed | +7.50 | m/s | Comparison | 0.20 |\n"
        )
        report = inventory(
            idea=IDEA,
            experimental_log=partial + TABLE,
            log_name="observations.md",
            user_figures=[],
            must_cite="Calibration",
        )
        (question,) = report["questions"]
        self.assertIn("observations.md line 1", question)
        self.assertIn("convention, status", question)
        self.assertEqual(
            [m["id"] for m in report["measurements"]],
            [m["id"] for m in records(TABLE)["measurements"]],
        )
        rows = [p for p in report["passages"] if p["text"].startswith("| Shift")]
        self.assertEqual(len(rows), 2)
        claim = plan(" ".join(p["text"] for p in rows), [p["id"] for p in rows])
        self.assertEqual(
            list(claim_warnings(claim, report)),
            [("outline: section 1, subsection 1, bullet 1", question)],
        )
        omitted = plan("What was measured?", [], "question")
        self.assertIn(("outline: measurements", question), list(claim_warnings(omitted, report)))

    def test_header_omissions_and_unrelated_table(self):
        for name in ("Quantity", "Method", "Value", "Unit"):
            with self.subTest(name=name):
                report = records(TABLE.replace(f" {name} |", ""))
                self.assertFalse(report["measurements"])
                self.assertIn(f"Missing columns include {name.lower()}", report["questions"][0])
        unrelated = records("Name | Band | Value | Unit\nA | blue | 2 | mag")
        self.assertNotIn("measurement header", str(unrelated["questions"]))

    def test_unresolved_row_warning_clears_after_correction(self):
        bad = records(TABLE.replace("9 | counts", "9 | counts or ADU"))
        row = next(
            p for p in bad["passages"] if p["line"] == 3 and p["source"] == "experimental_log.md"
        )
        self.assertEqual([m["value"] for m in bad["measurements"]], ["5"])
        (warning,) = list(claim_warnings(plan(row["text"], [row["id"]]), bad))
        self.assertEqual(warning[1], "Confirm the unit at experimental_log.md line 3.")
        self.assertIn(warning[1], bad["questions"])
        fixed = records(TABLE)
        first, second = fixed["measurements"]
        self.assertEqual(second["id"], bad["measurements"][0]["id"])
        self.assertFalse(list(claim_warnings(plan("Mean stacking = 9 counts", [first["id"]]), fixed)))

    def test_swaps_units_and_nonlocal_matches(self):
        self.assertFalse(self.issues("Mean stacking: 9 counts and median stacking: 5 counts."))
        swapped = self.issues("Mean stacking: 5 counts and median stacking: 9 counts.")
        self.assertIn("Expected mean stacking with 9 counts", swapped)
        self.assertIn("Expected median stacking with 5 counts", swapped)
        self.assertIn("Expected", self.issues("Mean stacking: 9 mJy", self.ids[:1]))
        self.assertIn("lacks matching", self.issues("Median stacking: 5 counts", self.ids[:1]))
        self.assertIn(
            "lacks matching", self.issues("Mean stacking: 9 counts", [self.report["passages"][1]["id"]])
        )
        self.assertIn(
            "error bars", self.issues("Mean stacking: 9 counts with error bars.", self.ids[:1])
        )

    def test_parenthesized_method_still_checks_attribution(self):
        self.assertFalse(self.issues("9 counts (mean stacking) and 5 counts (median stacking)."))
        self.assertIn(
            "Expected", self.issues("5 counts (mean stacking) and 9 counts (median stacking).")
        )
        self.assertFalse(self.issues("Observed 9 counts (method: mean stacking).", self.ids[:1]))
        self.assertIn(
            "Expected", self.issues("Observed 9 counts (method: median stacking).", self.ids[:1])
        )

    def test_questions_and_derivations_explicit(self):
        self.assertIn("Open question", self.issues("How many exposures?", [], "question"))
        self.assertIn("Verify the calculation", self.issues("Relative improvement 44%.", kind="derived"))
        for claim in (
            plan("Result", []),
            plan("Fact", [], "question"),
            plan("Value", self.ids * 2),
            plan("Guess", self.ids, "unsupported"),
            plan("Measurement", ["fake"]),
        ):
            self.assertFalse(valid_links(claim, evidence_index(self.report)))

    def test_cli_preserves_outline_on_invalid_generation_and_detects_correction(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            raw = root / "raw_materials"
            raw.mkdir()
            latex = root / "latex_writeup"
            latex.mkdir()
            (root / "config.json").write_text('{"research_cutoff":"2026-10"}')
            (raw / "idea.md").write_text(IDEA)
            (raw / "experimental_log.md").write_text(LOG)
            (latex / "template.tex").write_text("\\documentclass{aastex701}\n\\section{Results}")
            (latex / "guidelines.md").write_text("AASTeX")
            args = ["--workdir", directory]
            proposal = plan(
                "Mean stacking: 9 counts and median stacking: 5 counts for 20 stars.",
                self.ids + [self.report["passages"][1]["id"]],
            )
            with patch("methods.agents.outline_agent.call_gemini_with_contents") as generate:
                generate.return_value = {"parsed_response": proposal}
                self.assertEqual(main(["outline", *args]), 0)
                generate.return_value = {"parsed_response": plan("Unknown", ["stale"])}
                with self.assertRaisesRegex(SystemExit, "evidence links"):
                    main(["outline", *args])
            self.assertEqual(json.loads((root / "outline.json").read_text()), proposal)
            self.assertEqual(main(["review-outline", *args]), 0)
            output = root / "outline-review.json"
            self.assertEqual(json.loads(output.read_text())["warnings"], [])
            readable = root / "outline-review.md"
            self.assertIn("experimental_log.md L1", readable.read_text())
            self.assertIn("median stacking  |  5 counts", readable.read_text())
            (raw / "experimental_log.md").write_text(LOG.replace("9 counts", "8 counts"))
            self.assertEqual(main(["review-outline", *args]), 0)
            self.assertIn("stale", output.read_text())
            self.assertIn("Missing from current records", readable.read_text())
