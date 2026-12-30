"""Sub-step failures are recorded and make the step fail; gateway requests fit its size
limit. Nothing reaches the network.

Run from the repository root:  python -m unittest tests.test_fail_loudly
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
from utils import gemini_utils, llm_gateway, step_problems  # noqa: E402
from methods.agents import content_refinement_agent as cra  # noqa: E402


import httpx2  # noqa: E402  (the HTTP library of the installed openai SDK)
import openai  # noqa: E402


def HTTPError(status_code):
    """The exception the OpenAI SDK (the gateway client) raises for an HTTP error status."""
    rsp = httpx2.Response(status_code, request=httpx2.Request("POST", "https://gateway.invalid/v1"))
    return openai.APIStatusError("Request body exceeds the permitted size", response=rsp, body=None)


def fake_provider():
    """A generic gateway built from test settings, without reading the real .env."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(llm_gateway.ENV_PREFIX)}
    env.update({llm_gateway.ENV_PREFIX + "BASE_URL": "https://gateway.invalid/v1",
                llm_gateway.ENV_PREFIX + "API_KEY": "k"})
    with mock.patch.dict(os.environ, env, clear=True):
        return llm_gateway.make_provider("openai-compatible")


class Retries(unittest.TestCase):
    def call(self, side_effect):
        gen = mock.Mock(side_effect=side_effect)
        with mock.patch.object(llm_gateway, "active", return_value=mock.Mock(generate_text=gen)), \
             mock.patch.object(gemini_utils, "get_genai_client", return_value=None), \
             mock.patch.object(gemini_utils.time, "sleep"):
            try:
                gemini_utils.call_gemini_with_contents("x", "some/model",
                                                       result_parsing_func=lambda r: r)
            except openai.APIStatusError:
                pass
        return gen.call_count

    def test_413_is_not_retried(self):
        self.assertEqual(self.call(HTTPError(413)), 1)

    def test_429_and_5xx_are_retried(self):
        self.assertEqual(self.call(HTTPError(429)), 5)
        self.assertEqual(self.call(HTTPError(503)), 5)

    def test_content_filter_is_a_refusal_not_retried(self):
        choice = mock.Mock(finish_reason="content_filter", message=mock.Mock(content=""))
        client = mock.Mock()
        client.chat.completions.create.return_value = mock.Mock(choices=[choice])
        gw = fake_provider()
        with mock.patch.object(llm_gateway, "active", return_value=gw), \
             mock.patch.object(gw, "client", return_value=client), \
             mock.patch.object(gemini_utils, "get_genai_client", return_value=None), \
             mock.patch.object(gemini_utils.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "content filter"):
                gemini_utils.call_gemini_with_contents("x", "anthropic/model", result_parsing_func=lambda r: r)
        self.assertEqual(client.chat.completions.create.call_count, 1)

    def test_status_from_genai_code(self):
        e = Exception("boom")
        e.code = 404
        self.assertEqual(gemini_utils.http_status(e), 404)
        self.assertIsNone(gemini_utils.http_status(Exception("no status")))


class RequestSize(unittest.TestCase):
    """Images are shrunk so a gateway request stays under its body limit."""

    def png(self, w=1200, h=1600, seed=0):
        import cv2
        import numpy as np
        img = np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)  # incompressible
        return cv2.imencode(".png", img)[1].tobytes()

    def content(self, n):
        return [{"type": "text", "text": "prompt"}] + \
               [llm_gateway.image_part(self.png(seed=i)) for i in range(n)]

    def test_small_request_is_unchanged(self):
        c = self.content(1)
        self.assertIs(llm_gateway.fit_images(c, max_bytes=10**8), c)

    def test_large_request_is_shrunk_under_the_limit(self):
        c = self.content(3)
        limit = llm_gateway.request_bytes(c, []) // 4
        out = llm_gateway.fit_images(c, max_bytes=limit)
        self.assertLessEqual(llm_gateway.request_bytes(out, []), limit)
        self.assertEqual(len(out), len(c))
        self.assertTrue(all(p["image_url"]["url"].startswith("data:image/jpeg") for p in out[1:]))

    def test_impossible_limit_fails_before_sending(self):
        with self.assertRaisesRegex(llm_gateway.NonRetryableError, "Request too large for BizRouter"):
            llm_gateway.fit_images(self.content(2), max_bytes=10_000, gateway="BizRouter")

    def test_too_large_is_not_retried(self):
        gen = mock.Mock(side_effect=llm_gateway.NonRetryableError("Request too large: 40 MB"))
        with mock.patch.object(llm_gateway, "active", return_value=mock.Mock(generate_text=gen)), \
             mock.patch.object(gemini_utils, "get_genai_client", return_value=None), \
             mock.patch.object(gemini_utils.time, "sleep"):
            with self.assertRaises(ValueError):
                gemini_utils.call_gemini_with_contents("x", "some/model", result_parsing_func=lambda r: r)
        self.assertEqual(gen.call_count, 1)


class RefineReviews(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        self.tmp = tempfile.mkdtemp()
        self.agent = cra.ContentRefinementAgent.__new__(cra.ContentRefinementAgent)
        self.agent.work_dir = self.tmp
        self.agent.guidelines_path = os.path.join(self.tmp, "guidelines.md")
        with open(self.agent.guidelines_path, "w") as f:
            f.write("guidelines")
        self.agent.model_name = "some/model"
        self.agent.review_model_name = "some/model"

    def test_failed_formatting_review_is_an_error_not_no_issues(self):
        with mock.patch.object(cra, "pdf_to_grid_images", return_value=[]), \
             mock.patch.object(cra, "call_gemini_with_images", side_effect=HTTPError(413)):
            review = self.agent._get_formatting_review("paper.pdf", "fmt_loop_1")
        self.assertIsNone(review)
        self.assertEqual(step_problems.count("error"), 1)
        self.assertIn("413", step_problems.problems()[0]["message"])

    def test_formatting_review_without_its_keys_is_an_error(self):
        with mock.patch.object(cra, "pdf_to_grid_images", return_value=[]), \
             mock.patch.object(cra, "call_gemini_with_images",
                               return_value={"parsed_response": {"Error": "upstream"}}):
            self.assertIsNone(self.agent._get_formatting_review("paper.pdf", "fmt_loop_1"))
        self.assertEqual(step_problems.count("error"), 1)

    def test_peer_review_without_overall_is_an_error(self):
        with mock.patch.object(cra, "load_paper", return_value="text"), \
             mock.patch.object(cra, "perform_review_agentreview", return_value={"Clarity": 3}):
            self.assertEqual(self.agent._get_peer_review("paper.pdf", "initial"), (None, None))
        self.assertEqual(step_problems.count("error"), 1)

    def test_failed_peer_review_is_not_a_score_of_zero(self):
        with mock.patch.object(cra, "load_paper", side_effect=HTTPError(413)):
            review, score = self.agent._get_peer_review("paper.pdf", "initial")
        self.assertIsNone(review)
        self.assertIsNone(score)
        self.assertEqual(step_problems.count("error"), 1)

    def test_formatting_has_issues(self):
        self.assertFalse(cra.formatting_has_issues({}))
        self.assertFalse(cra.formatting_has_issues(
            {"figure_and_tables": {"Figure 1": {"detected_issue": "None"}}, "other_issues": []}))
        self.assertTrue(cra.formatting_has_issues(
            {"figure_and_tables": {"Table 2": {"detected_issue": "overflows the margin"}}}))
        self.assertTrue(cra.formatting_has_issues(
            {"other_issues": [{"detected_issue": "widow line"}]}))


class RefineRun(unittest.TestCase):
    """ContentRefinementAgent.run() with compilation, screenshots and model calls patched."""

    REVIEW = {"Overall": 7, "Clarity": 3, "Soundness": 3}

    def setUp(self):
        step_problems.clear()
        self.tmp = tempfile.mkdtemp()
        for name, text in [("log.md", "log"), ("map.json", "{}"), ("guidelines.md", "g")]:
            with open(os.path.join(self.tmp, name), "w") as f:
                f.write(text)
        self.tex = os.path.join(self.tmp, "input_paper.tex")
        with open(self.tex, "w") as f:
            f.write("ORIGINAL")
        self.work = os.path.join(self.tmp, "round_1")

    def run_agent(self, reviews, formatting):
        def compile_latex(work_dir, pdf_path, name, *a, **k):
            with open(pdf_path, "wb") as f:
                f.write(b"%PDF")

        revision = {"parsed_response": json.dumps({"json": {"plan": "x"}, "latex": "REVISED"})}
        agent = cra.ContentRefinementAgent(os.path.join(self.tmp, "log.md"),
                                           os.path.join(self.tmp, "map.json"),
                                           os.path.join(self.tmp, "guidelines.md"),
                                           model_name="some/model", max_reflections=1,
                                           work_dir=self.work)
        with mock.patch.object(cra, "compile_latex", side_effect=compile_latex), \
             mock.patch.object(cra, "pdf_to_grid_images", return_value=[]), \
             mock.patch.object(cra, "load_paper", return_value="text"), \
             mock.patch.object(cra, "perform_review_agentreview", side_effect=reviews), \
             mock.patch.object(cra, "call_gemini_with_contents", return_value=revision), \
             mock.patch.object(cra, "call_gemini_with_images", side_effect=formatting), \
             mock.patch("builtins.print") as printed:
            agent.run(self.tex)
        out = " ".join(str(c.args[0]) for c in printed.call_args_list if c.args)
        with open(os.path.join(self.work, "final_refined_paper.tex")) as f:
            return f.read(), out, agent

    def test_baseline_review_and_formatting_review_fail(self):
        tex, out, _ = self.run_agent(reviews=HTTPError(413), formatting=HTTPError(413))
        self.assertEqual(tex, "ORIGINAL")
        wheres = [p["where"] for p in step_problems.problems() if p["level"] == "error"]
        self.assertIn("refine: peer review of initial", wheres)
        self.assertIn("refine: content loop", wheres)
        self.assertIn("refine: formatting review (fmt_loop_1)", wheres)
        self.assertNotIn("No critical formatting issues", out)

    def test_revision_review_fails(self):
        tex, out, agent = self.run_agent(reviews=[self.REVIEW, HTTPError(413)],
                                         formatting=[{"parsed_response": {"other_issues": []}}])
        self.assertEqual(tex, "ORIGINAL")
        self.assertEqual(agent.worklogs["v1"]["outcome"], "REVIEW_FAILED")
        self.assertEqual(step_problems.count("error"), 1)
        self.assertIn("No critical formatting issues", out)  # that review did run

    def test_clean_run_records_nothing(self):
        better = {"Overall": 8, "Clarity": 4, "Soundness": 3}
        tex, _, _ = self.run_agent(reviews=[self.REVIEW, better],
                                   formatting=[{"parsed_response": {"other_issues": []}}])
        self.assertEqual(tex, "REVISED")
        self.assertEqual(step_problems.problems(), [])


class StepStatus(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        run_steps._last_mark = None
        self.workdir = tempfile.mkdtemp()
        with open(os.path.join(self.workdir, "config.json"), "w") as f:
            json.dump({}, f)

    def run_step(self, func):
        args = argparse.Namespace(step="write", workdir=self.workdir, func=func)
        return run_steps.run_with_status(args)

    def status(self):
        logs = os.path.join(self.workdir, "logs")
        (name,) = os.listdir(logs)
        with open(os.path.join(logs, name)) as f:
            return json.load(f)

    def test_clean_step_exits_0(self):
        def step(args):
            run_steps.Work(args.workdir).mark("write")
            step_problems.warning("write: figure preview", "fallback used")

        self.assertEqual(self.run_step(step), 0)
        st = self.status()
        self.assertEqual((st["status"], st["errors"], st["warnings"]), ("ok", 0, 1))

    def test_recorded_error_fails_the_step(self):
        def step(args):
            run_steps.Work(args.workdir).mark("write")
            step_problems.error("refine: formatting review (fmt_loop_1)", "HTTP 413")

        self.assertEqual(self.run_step(step), run_steps.EXIT_STEP_ERRORS)
        st = self.status()
        self.assertEqual((st["status"], st["errors"]), ("failed", 1))
        self.assertEqual(st["problems"][0]["where"], "refine: formatting review (fmt_loop_1)")
        state = run_steps.Work(self.workdir).load_state()
        self.assertEqual(state["write"]["errors"], 1)
        self.assertTrue(state["write"]["status_file"].startswith("logs/"))

    def test_crash_is_recorded(self):
        def step(args):
            raise RuntimeError("model returned garbage")

        with self.assertRaises(RuntimeError):
            self.run_step(step)
        st = self.status()
        self.assertEqual(st["status"], "crashed")
        self.assertIn("model returned garbage", st["detail"])

    def test_require_is_aborted(self):
        def step(args):
            run_steps.require(os.path.join(args.workdir, "missing.tex"), "Run `write` first.")

        with self.assertRaises(SystemExit):
            self.run_step(step)
        self.assertEqual(self.status()["status"], "aborted")


if __name__ == "__main__":
    unittest.main()
