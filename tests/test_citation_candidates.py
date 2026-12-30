"""Every section whose search finds a paper lists it in the outline's citation_candidates.

Before: a paper kept only the section it was first registered under. Must-cite papers are
registered before any search (section "must_cite"), so a targeted search that found one
added nothing, and the writer saw almost no candidates.

Run from the repository root:  python -m unittest tests.test_citation_candidates
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from methods.agents import literature_review_agent as lra  # noqa: E402
from utils import step_problems  # noqa: E402


def paper(title, section, seed=None, key=None):
    return lra.PaperData(citation_key=key or title.split()[0] + "2020", title=title, authors=["A"],
                         venue="v", year=2020, abstract="abs", citation_count=0,
                         found_in_section=section, reason="", seed_section=seed)


OUTLINE = {
    "intro_related_work_plan": {"introduction_strategy": {}, "related_work_strategy": {"subsections": []}},
    "section_plan": [{"section_title": "2. Model", "subsections": [
        {"subsection_title": "2.1 Lines", "content_bullets": ["x"], "citation_hints": ["Smith (2020)"]},
        {"subsection_title": "2.2 Continuum", "content_bullets": ["y"]}]}],
}


class Candidates(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        self.agent = lra.HybridLiteratureAgent.__new__(lra.HybridLiteratureAgent)
        self.agent.registry_lock = __import__("threading").Lock()
        self.agent._safe_print = lambda *a, **k: None
        # No network: a lookup that is not expected fails the test.
        patcher = mock.patch.object(lra, "paper_title_search", side_effect=AssertionError("network lookup"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def reg(self, *papers):
        return {self.agent._normalize_title(p.title): p for p in papers}

    def outline(self):
        import copy
        return copy.deepcopy(OUTLINE)

    def subs(self, out):
        return {s["subsection_title"]: s["citation_candidates"] for s in out["section_plan"][0]["subsections"]}

    def test_must_cite_found_by_a_section_search_is_a_candidate_there(self):
        reg = self.reg(paper("Smith lines", "must_cite", seed="body", key="Smith2020"))
        cand = {"title": "Smith lines", "year": 2020, "reason": "r"}
        task = {"section": "2. Model - 2.1 Lines", "focus": "Smith (2020)"}
        self.agent._enrich_and_register_paper(cand, task, reg, None)
        out = self.agent._inject_citations_into_outline(self.outline(), reg)
        self.assertEqual(self.subs(out)["2.1 Lines"], ["Smith2020"])

    def test_duplicate_found_after_lookup_adds_the_section(self):
        # The candidate's title differs; the looked-up title matches a registered paper.
        reg = self.reg(paper("Jones continuum", "2. Model - 2.1 Lines", key="Jones2020"))
        cand = {"title": "Jones: the continuum", "year": 2020, "reason": "r"}
        s2 = {"title": "Jones continuum", "abstract": "abs", "authors": [{"name": "Jones"}], "year": 2020}
        with mock.patch.object(lra, "paper_title_search", return_value=s2):
            self.agent._enrich_and_register_paper(cand, {"section": "2. Model - 2.2 Continuum", "focus": "f"},
                                                  reg, None)
        out = self.agent._inject_citations_into_outline(self.outline(), reg)
        self.assertEqual(self.subs(out), {"2.1 Lines": ["Jones2020"], "2.2 Continuum": ["Jones2020"]})

    def test_intro_must_cite_is_an_introduction_candidate(self):
        reg = self.reg(paper("Alpha", "must_cite", seed="intro", key="Alpha2020"))
        out = self.agent._inject_citations_into_outline(self.outline(), reg)
        self.assertEqual(out["intro_related_work_plan"]["introduction_strategy"]["citation_candidates"],
                         ["Alpha2020"])

    def test_unplaced_body_must_cite_is_a_warning(self):
        reg = self.reg(paper("Beta", "must_cite", seed="body", key="Beta2020"))
        self.agent._inject_citations_into_outline(self.outline(), reg)
        (p,) = step_problems.problems()
        self.assertEqual((p["level"], p["where"]), ("warning", "literature: citation_candidates"))
        self.assertIn("Beta2020", p["message"])

    def test_candidates_have_no_duplicates(self):
        reg = self.reg(paper("Smith lines", "2. Model - 2.1 Lines", key="Smith2020"))
        for _ in range(2):
            self.agent._enrich_and_register_paper({"title": "Smith lines", "year": 2020},
                                                  {"section": "2. Model - 2.1 Lines", "focus": "f"}, reg, None)
        out = self.agent._inject_citations_into_outline(self.outline(), reg)
        self.assertEqual(self.subs(out)["2.1 Lines"], ["Smith2020"])


if __name__ == "__main__":
    unittest.main()
