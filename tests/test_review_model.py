"""refine's reviews use review_model; the rewrite uses the reflection model.

Run from the repository root:  python -m unittest tests.test_review_model
"""

import argparse
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run_steps  # noqa: E402
from methods.agents import content_refinement_agent as cra  # noqa: E402
from utils import step_problems  # noqa: E402


class AgentModels(unittest.TestCase):
    def test_reviews_use_the_review_model(self):
        tmp = tempfile.mkdtemp()
        for name in ("log.md", "map.json", "guidelines.md"):
            with open(os.path.join(tmp, name), "w") as f:
                f.write("x")
        tex = os.path.join(tmp, "in.tex")
        with open(tex, "w") as f:
            f.write("ORIGINAL")

        def compile_latex(work_dir, pdf_path, name, *a, **k):
            with open(pdf_path, "wb") as f:
                f.write(b"%PDF")

        review = mock.Mock(side_effect=[{"Overall": 7}, {"Overall": 8}])
        rewrite = mock.Mock(return_value={"parsed_response": json.dumps({"json": {}, "latex": "NEW"})})
        fmt = mock.Mock(return_value={"parsed_response": {"other_issues": []}})
        agent = cra.ContentRefinementAgent(os.path.join(tmp, "log.md"), os.path.join(tmp, "map.json"),
                                           os.path.join(tmp, "guidelines.md"), model_name="writer/neon",
                                           max_reflections=1, work_dir=os.path.join(tmp, "r"),
                                           review_model_name="other/reviewer")
        with mock.patch.object(cra, "compile_latex", side_effect=compile_latex), \
             mock.patch.object(cra, "pdf_to_grid_images", return_value=[]), \
             mock.patch.object(cra, "load_paper", return_value="text"), \
             mock.patch.object(cra, "perform_review_agentreview", review), \
             mock.patch.object(cra, "call_gemini_with_contents", rewrite), \
             mock.patch.object(cra, "call_gemini_with_images", fmt), \
             mock.patch("builtins.print"):
            agent.run(tex)
        self.assertEqual({c.kwargs["model_name"] for c in review.call_args_list}, {"other/reviewer"})
        self.assertEqual(fmt.call_args.kwargs["model_name"], "other/reviewer")
        self.assertEqual(rewrite.call_args.kwargs["model_name"], "writer/neon")

    def test_default_review_model_is_the_rewriting_model(self):
        agent = cra.ContentRefinementAgent("l", "m", "g", model_name="writer/neon",
                                           work_dir=tempfile.mkdtemp())
        self.assertEqual(agent.review_model_name, "writer/neon")


class RunnerChoice(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        self.root = tempfile.mkdtemp()
        self.work = run_steps.Work(self.root)
        os.makedirs(self.work.latex)
        with open(self.work.draft, "w") as f:
            f.write("draft")

    def refine(self, config, cli=None):
        with open(os.path.join(self.root, "config.json"), "w") as f:
            json.dump(config, f)
        agent = mock.Mock()
        def render(texfile_path):
            folder = os.path.dirname(texfile_path)
            for name in ("final_refined_paper.tex", "final_refined_paper.pdf",
                         "content_refinement_worklog.json"):
                with open(os.path.join(folder, name), "w") as f:
                    f.write("draft")
            return os.path.join(folder, "final_refined_paper.pdf")

        agent.return_value.run.side_effect = render
        args = argparse.Namespace(workdir=self.root, model=None, review_model=cli, from_tex=None, rounds=1)
        with mock.patch.object(cra, "ContentRefinementAgent", agent), mock.patch("builtins.print"):
            run_steps.cmd_refine(args)
        return agent.call_args.kwargs["review_model_name"]

    def test_config_review_model_is_used(self):
        got = self.refine({"reflection_model": "writer/neon", "review_model": "other/reviewer"})
        self.assertEqual(got, "other/reviewer")
        self.assertFalse([p for p in step_problems.problems() if p["where"] == "refine: review model"])

    def test_cli_overrides_config(self):
        got = self.refine({"reflection_model": "writer/neon", "review_model": "other/reviewer"}, cli="third/model")
        self.assertEqual(got, "third/model")

    def test_same_model_is_a_warning(self):
        got = self.refine({"reflection_model": "writer/neon"})
        self.assertEqual(got, "writer/neon")
        (p,) = [p for p in step_problems.problems() if p["where"] == "refine: review model"]
        self.assertEqual(p["level"], "warning")


if __name__ == "__main__":
    unittest.main()
