"""The same local checks apply before either staged outline is published."""

import copy
import unittest

from methods.plan_validation import search_concepts, staged_plan_issue, text_issue


VALID = (
    "2MASS source detection completeness", "21 cm neutral hydrogen surveys",
    "H I 21 cm limits", "6dFGS catalog", "21-cm emission surveys through 2026-10",
)
INVALID = (
    "The target shows 21 cm emission", "21 cm emission appeared toward the target",
    "2MASS sample of 21 stars", "2MASS 2. Sources", "21 cm line 7.3 m/s",
    "2MASS through 2026-11", "2MASS yielded a detection", "The target exhibits emission",
    "2MASS 21) sources", "21 cm emission from 2 stars",
)


class PlanChecks(unittest.TestCase):
    def test_search_concepts_do_not_authorize_result_claims(self):
        for phrase in ("Direct detection of exoplanets", "Observed scaling relations"):
            self.assertIsNone(text_issue(phrase, search=True))
            self.assertIsNotNone(text_issue(phrase + " for 12 objects", search=True))
        for claim in ("We observed scaling relations", "Direct detection of 21 cm emission",
                      "Direct detection of exoplanets around the target",
                      "Observed scaling relations show a trend", "Detection of exoplanets in our sample"):
            self.assertIsNotNone(text_issue(claim, search=True))

    def test_search_phrases(self):
        for phrase in (*VALID, *INVALID):
            with self.subTest(phrase=phrase):
                issue = text_issue(phrase, search=True, cutoff="2026-10")
                self.assertEqual(issue is None, phrase in VALID)

    def test_evidence_cannot_be_reassigned_or_edited(self):
        cards = {
            "e1": ("Velocity offset for Cross correlation = -2.40 km/s.", ["p1", "m1"]),
            "e2": ("Velocity offset for Line centroid = +1.20 km/s.", ["p2", "m2"]),
        }
        sub = {
            "content_bullets": [cards["e1"][0] + " " + cards["e2"][0], "What is missing?"],
            "claim_links": [
                {"kind": "source", "evidence_ids": ["p1", "m1", "p2", "m2"]},
                {"kind": "question", "evidence_ids": []},
            ],
        }
        plan = {
            "section_plan": [{"subsections": [sub]}],
            "intro_related_work_plan": {
                "introduction_strategy": {
                    "hook_hypothesis": "How does drift affect the velocities?",
                    "problem_gap_hypothesis": "Which controls are missing?",
                    "search_directions": list(VALID[:3]),
                },
                "related_work_strategy": {"subsections": [{
                    "subsection_title": VALID[3],
                    "limitation_search_queries": [VALID[4]],
                    "limitation_hypothesis": "What limits sensitivity?",
                }]},
            },
        }
        original = copy.deepcopy(plan)
        self.assertIsNone(staged_plan_issue(plan, cards, "2026-10"))
        self.assertEqual(tuple(search_concepts(plan)), VALID)
        self.assertEqual(plan, original)
        for changed in (
            {"content_bullets": ["Velocity offset = -2400 m/s.", "What is missing?"]},
            {"content_bullets": [sub["content_bullets"][0], "What limits 21 targets?"]},
            {"claim_links": [
                {"kind": "source", "evidence_ids": ["p1", "m2", "p2", "m1"]},
                sub["claim_links"][1],
            ]},
            {"content_bullets": ["Open question?"], "claim_links": [sub["claim_links"][1]]},
        ):
            candidate = copy.deepcopy(plan)
            candidate["section_plan"][0]["subsections"][0].update(changed)
            self.assertIsNotNone(staged_plan_issue(candidate, cards, "2026-10"))
