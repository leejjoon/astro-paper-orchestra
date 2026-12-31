"""Offline acceptance case for author records, interpretation and discovery."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from methods.claims import valid_links
from methods.evidence import evidence_index
from methods.literature_tasks import search_tasks
from methods.materials import inventory
from methods.outline import review_warnings
from pipeline import Workspace, WorkspaceError, drafting, review
from pipeline.research import research, selection
from utils import step_problems

EXAMPLE = Path(__file__).resolve().parents[1] / "design/examples/velocity"
CATALOG = EXAMPLE.parent / "literature"
RAW = EXAMPLE / "raw_materials"
TEMPLATE = EXAMPLE / "template"


class VelocityReviewTests(unittest.TestCase):
    def setUp(self):
        self.idea = (RAW / "idea.md").read_text()
        self.log = (RAW / "experimental_log.md").read_text()
        self.figures = json.loads((TEMPLATE / "figures/info.json").read_text())
        self.plan = json.loads((EXAMPLE / "outline.json").read_text())
        self.results = self.plan["section_plan"][2]["subsections"][0]

    def records(self, log):
        return inventory(
            idea=self.idea,
            experimental_log=log,
            user_figures=self.figures,
            must_cite_bib=(RAW / "must_cite.bib").read_text(),
        )

    def warnings(self):
        return list(
            review_warnings(
                self.plan,
                self.figures,
                idea=self.idea,
                experimental_log=self.log,
                template=(TEMPLATE / "template.tex").read_text(),
            )
        )

    def test_samples_and_reductions(self):
        report = self.records(self.log)
        self.assertFalse(report["questions"])
        self.assertEqual([r["key"] for r in report["requiredReferences"]], ["Calibration"])
        fields = (
            "line",
            "method",
            "sample",
            "value",
            "unit",
            "uncertainty",
            "convention",
            "status",
        )
        self.assertEqual(
            [tuple(m[k] for k in fields) for m in report["measurements"]],
            [
                (
                    14,
                    "Early extraction",
                    "Target",
                    "+7.03",
                    "m/s",
                    "0.30",
                    "standard error",
                    "superseded",
                ),
                (
                    15,
                    "Fixed calibration",
                    "Target",
                    "+7.30",
                    "m/s",
                    "0.20",
                    "standard error",
                    "provisional",
                ),
                (
                    16,
                    "Fixed calibration",
                    "Comparison",
                    "+7.50",
                    "m/s",
                    "0.20",
                    "standard error",
                    "provisional",
                ),
                (
                    17,
                    "Drift correction",
                    "Target",
                    "-0.20",
                    "m/s",
                    "0.28",
                    "standard error",
                    "current",
                ),
            ],
        )
        self.assertTrue(valid_links(self.plan, evidence_index(report)))
        places = {
            key: section["section_title"]
            for section in self.plan["section_plan"]
            for sub in section["subsections"]
            for link in sub["claim_links"]
            for key in link["evidence_ids"]
        }
        for p in report["passages"]:
            if p["source"] == "experimental_log.md" and not p["text"].startswith("|"):
                self.assertEqual(places[p["id"]], p["heading"])
        for item in report["measurements"] + report["figures"]:
            self.assertEqual(places[item["id"]], "Results")
        self.assertFalse(self.warnings())

    def test_unresolved_fields_remain_passages_and_correction_is_local(self):
        before = self.records(self.log)
        old = before["measurements"][1]
        original = self.log.splitlines()[old["line"] - 1]
        for field, value, replacement in (
            ("unit", "m/s", "m/s or km/s"),
            ("unit", "m/s", ""),
            ("uncertainty", "0.20", "unknown"),
            ("status", "provisional", "?"),
            ("status", "provisional", "provisional?"),
        ):
            with self.subTest(field=field, value=replacement):
                changed = self.log.replace(original, original.replace(value, replacement))
                report = self.records(changed)
                self.assertEqual(
                    report["questions"],
                    [f"Confirm the {field} at experimental_log.md line 15."],
                )
                self.assertEqual(len(report["measurements"]), 3)
                self.assertIn(changed.splitlines()[14], [p["text"] for p in report["passages"]])
        self.log = self.log.replace("+7.30", "+7.31")
        after = self.records(self.log)
        self.assertEqual(
            set(evidence_index(before)) - set(evidence_index(after)),
            {old["id"], old["passageId"]},
        )
        self.assertIn("stale evidence ID " + old["id"], str(self.warnings()))

    def test_swapped_method_or_sample(self):
        bullets = self.results["content_bullets"]
        original = bullets[1]
        for old, new in (
            ("Fixed calibration", "Drift correction"),
            ("Target", "Comparison"),
            ("0.20", "0.30"),
            ("provisional", "superseded"),
        ):
            with self.subTest(old=old):
                bullets[1] = original.replace(old, new)
                self.assertIn(
                    self.results["claim_links"][1]["evidence_ids"][1],
                    str(self.warnings()),
                )

    def test_missing_repeated_and_already_answered(self):
        original = self.log
        for field, value in (("Time standard", "UTC"), ("Passband", "optical")):
            self.log = original.replace(value, "unknown")
            report = self.records(self.log)
            self.assertEqual(len(report["questions"]), 1)
            self.assertIn(field, report["questions"][0])
            self.assertIn(f"missing {field.lower()}", dict(self.warnings())["outline: questions"])
        self.log = original
        for text in ("What was the passband?", "What was the PASSBAND ?"):
            self.results["content_bullets"].append(text)
            self.results["claim_links"].append({"kind": "question", "evidence_ids": []})
        warnings = str(self.warnings())
        self.assertIn("supplied passband", warnings)
        self.assertIn("Repeated author question", warnings)
        self.log = original.replace("optical", "unknown")
        self.assertNotIn("outline: questions", dict(self.warnings()))
        self.assertNotIn("supplied passband", str(self.warnings()))

    def test_interpretation_and_searches(self):
        intro = self.plan["intro_related_work_plan"]["introduction_strategy"]
        intro["hook_hypothesis"] = "What explains the confirmed planet signal?"
        intro["search_directions"] = ["our target hosts a planet"]
        discussion = self.plan["section_plan"][3]["subsections"][0]
        discussion["content_bullets"][0] = "The comparison shift suggests instrumental drift."
        warnings = dict(self.warnings())
        self.assertIn("assumed discovery", warnings["outline: hook_hypothesis"])
        self.assertIn("target property", warnings["outline: search 1"])
        for where in ("body", "searches"):
            self.assertIn("alternative", warnings["outline: " + where])
        intro["search_directions"] = ["planet detection methods", "instrumental drift"]
        self.assertNotIn("outline: search 1", dict(self.warnings()))

    def test_review_then_frozen_discovery(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError("network"),
            ),
        ):
            self.addCleanup(step_problems.clear)
            work = Workspace(tmp)
            drafting.init(work, materials=RAW, template=TEMPLATE, cutoff="2026-01")
            review.materials(work)
            self.assertEqual(
                (Path(tmp) / "materials.md").read_text(),
                (EXAMPLE / "materials.md").read_text(),
            )
            Path(work.outline).write_text(json.dumps(self.plan))
            review.outline(work)
            report = Path(tmp) / "outline-review.json"
            self.assertFalse(json.loads(report.read_text())["warnings"])
            self.assertEqual(
                [t["focus"] for t in search_tasks(self.plan)],
                ["instrumental drift", "stellar variability"],
            )
            research(work, mode="automatic", frozen=CATALOG / "catalog.json")
            expected = json.loads((CATALOG / "expected.json").read_text())["automatic"]
            self.assertCountEqual([r["title"] for r in selection(work).values()], expected)

            # A misleading title keeps every transcribed number and link intact.
            self.results["subsection_title"] = "Confirmed discovery of a planet"
            Path(work.outline).write_text(json.dumps(self.plan))
            review.outline(work)
            reviewed = json.loads(report.read_text())
            self.assertTrue(valid_links(self.plan, reviewed["evidence"]))
            self.assertEqual(len(reviewed["warnings"]), 1)
            self.assertIn("assumed discovery", reviewed["warnings"][0]["message"])
            Path(work.outline).write_text("{")
            with self.assertRaises(WorkspaceError):
                review.outline(work)
