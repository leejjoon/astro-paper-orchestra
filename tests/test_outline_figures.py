"""The outline step is told about the authors' figures and checked against them.

Run from the repository root:  python -m unittest tests.test_outline_figures
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from methods.agents import outline_agent as oa  # noqa: E402
from utils import step_problems  # noqa: E402

FIGURES = [
    {"name": "fig_lblrtm_5000.pdf", "caption": "Residuals against LBLRTM at 5000 cm-1.", "source": "user"},
    {"name": "model_composition.png", "caption": "The components of tellurix.", "source": "user"},
    {"name": "fig_generated.jpg", "caption": "Made by the plotting agent.", "source": "plotting_agent"},
]


class OutlineFigures(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        self.tmp = tempfile.mkdtemp()
        for name in ("idea.md", "log.md", "template.tex", "guidelines.md"):
            with open(os.path.join(self.tmp, name), "w") as f:
                f.write(name)
        self.info = os.path.join(self.tmp, "info.json")
        with open(self.info, "w") as f:
            json.dump(FIGURES, f)

    def run_outline(self, plan, figures_info=True):
        call = mock.Mock(return_value={"parsed_response": plan})
        with mock.patch.object(oa, "call_gemini_with_contents", call):
            oa.OutlineAgent(model_name="some/model").run(
                *(os.path.join(self.tmp, n) for n in ("idea.md", "log.md", "template.tex", "guidelines.md")),
                figures_info_file=self.info if figures_info else None)
        return " ".join(p.text for p in call.call_args.kwargs["contents"])

    def plan(self, plotting=(), placed=("fig_lblrtm_5000.pdf", "model_composition.png")):
        bullets = [f"Discuss {n}: what it shows" for n in placed]
        return {"plotting_plan": [{"figure_id": f} for f in plotting], "intro_related_work_plan": {},
                "section_plan": [{"section_title": "Results",
                                  "subsections": [{"subsection_title": "4.1", "content_bullets": bullets}]}]}

    def test_prompt_lists_user_figures_only(self):
        prompt = self.run_outline(self.plan())
        self.assertIn("fig_lblrtm_5000.pdf: Residuals against LBLRTM", prompt)
        self.assertIn("model_composition.png", prompt)
        self.assertNotIn("fig_generated.jpg", prompt)
        self.assertIn("`plotting_plan` must be an empty list", prompt)

    def test_obeying_outline_records_nothing(self):
        self.run_outline(self.plan())
        self.assertEqual(step_problems.problems(), [])

    def test_planned_figures_are_flagged(self):
        self.run_outline(self.plan(plotting=["fig_lblrtm_5000", "fig_new_schematic"]))
        (p,) = step_problems.problems()
        self.assertEqual((p["level"], p["where"]), ("warning", "outline: plotting_plan"))
        self.assertIn("fig_new_schematic", p["message"])
        self.assertIn("Same name as a user figure: fig_lblrtm_5000", p["message"])

    def test_unplaced_user_figure_is_flagged(self):
        self.run_outline(self.plan(placed=["fig_lblrtm_5000.pdf"]))
        (p,) = step_problems.problems()
        self.assertEqual(p["where"], "outline: section_plan")
        self.assertIn("model_composition.png", p["message"])

    def test_placing_by_stem_counts(self):
        self.run_outline(self.plan(placed=["fig_lblrtm_5000", "model_composition"]))
        self.assertEqual(step_problems.problems(), [])

    def test_without_user_figures_the_prompt_is_unchanged(self):
        prompt = self.run_outline(self.plan(plotting=["fig_x"]), figures_info=False)
        self.assertNotIn("existing_figures", prompt)
        self.assertEqual(step_problems.problems(), [])


if __name__ == "__main__":
    unittest.main()
