"""The OpenAI-compatible gateway: backend selection, provider hooks and search strategies.
Nothing reaches the network.

Run from the repository root:  python -m unittest tests.test_llm_gateway
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from google.genai import types  # noqa: E402

from utils import gemini_utils, llm_gateway  # noqa: E402

SEARCH_TOOL = types.Tool(google_search=types.GoogleSearch())


P = llm_gateway.ENV_PREFIX


def clean_env(**env):
    """os.environ without any gateway settings (the real .env is loaded on import), plus
    env given without the PAPER_ORCHESTRA_LLM_ prefix (raw=... for other names)."""
    raw = env.pop("raw", {})
    keep = {k: v for k, v in os.environ.items()
            if not k.startswith((P, "BIZROUTER_"))}
    return mock.patch.dict(os.environ, {**keep, **{P + k: v for k, v in env.items()}, **raw},
                           clear=True)


def provider(backend="openai-compatible", **env):
    env = {"BASE_URL": "https://gateway.invalid/v1", "API_KEY": "k", **env}
    with clean_env(**env):
        return llm_gateway.make_provider(backend)


def sent(p, model="m", configs=None):
    """Call generate_text with a mocked client; return the create() kwargs."""
    choice = mock.Mock(finish_reason="stop", message=mock.Mock(content="ok"))
    client = mock.Mock()
    client.chat.completions.create.return_value = mock.Mock(choices=[choice])
    with mock.patch.object(p, "client", return_value=client):
        p.generate_text("hello", model, configs)
    return client.chat.completions.create.call_args.kwargs


class Selection(unittest.TestCase):
    def test_nothing_set_is_google(self):
        with clean_env():
            self.assertEqual(llm_gateway.backend_name(), "google")

    def test_base_url_alone_is_a_generic_gateway(self):
        with clean_env(BASE_URL="https://gateway.invalid/v1", API_KEY="k"):
            self.assertEqual(llm_gateway.backend_name(), "openai-compatible")
        p = provider()
        self.assertIs(type(p), llm_gateway.Provider)
        self.assertEqual(p.base_url, "https://gateway.invalid/v1")

    def test_bizrouter_preset_supplies_its_url(self):
        with clean_env(BACKEND="bizrouter", API_KEY="k"):
            self.assertEqual(llm_gateway.backend_name(), "bizrouter")
            p = llm_gateway.make_provider("bizrouter")
        self.assertIsInstance(p, llm_gateway.BizRouterProvider)
        self.assertEqual(p.base_url, "https://api.bizrouter.ai/v1")

    def test_explicit_google_wins(self):
        with clean_env(BACKEND="google", BASE_URL="https://gateway.invalid/v1"):
            self.assertEqual(llm_gateway.backend_name(), "google")

    def test_unknown_backend(self):
        with clean_env(BACKEND="myproxy"):
            with self.assertRaisesRegex(ValueError, "openai-compatible"):
                llm_gateway.backend_name()

    def test_old_names_fail_loudly(self):
        with clean_env(raw={"BIZROUTER_API_KEY": "k"}):
            with self.assertRaisesRegex(ValueError, "BIZROUTER_API_KEY -> PAPER_ORCHESTRA_LLM_API_KEY"):
                llm_gateway.backend_name()

    def test_generic_gateway_needs_a_base_url(self):
        with clean_env(API_KEY="k"):
            with self.assertRaisesRegex(ValueError, "PAPER_ORCHESTRA_LLM_BASE_URL"):
                llm_gateway.make_provider("openai-compatible")

    def test_set_active(self):
        p = provider()
        try:
            llm_gateway.set_active(p)
            self.assertIs(llm_gateway.active(), p)
        finally:
            llm_gateway._active_resolved = False
            llm_gateway._active = None


class Generic(unittest.TestCase):
    def test_model_names_pass_through_or_alias(self):
        p = provider(MODEL_ALIASES="gemini-x=vendor/gemini-x,b=c")
        self.assertEqual(p.resolve_model("llama-4"), "llama-4")
        self.assertEqual(p.resolve_model("gemini-x"), "vendor/gemini-x")

    def test_parameters_are_mapped(self):
        kw = sent(provider(), "gpt-x",
                  {"temperature": 0.2, "max_output_tokens": 100, "system_instruction": "be brief"})
        self.assertEqual(kw["temperature"], 0.2)
        self.assertEqual(kw["max_tokens"], 100)
        self.assertEqual(kw["messages"][0], {"role": "system", "content": "be brief"})

    def test_no_request_size_limit_by_default(self):
        self.assertIsNone(provider().max_request_mb)

    def test_search_without_strategy_fails_and_is_not_retried(self):
        p = provider()
        client = mock.Mock()
        with mock.patch.object(llm_gateway, "active", return_value=p), \
             mock.patch.object(p, "client", return_value=client), \
             mock.patch.object(gemini_utils.time, "sleep"):
            with self.assertRaisesRegex(llm_gateway.NonRetryableError, "PAPER_ORCHESTRA_LLM_SEARCH"):
                gemini_utils.call_gemini_with_contents(
                    "x", "m", generation_configs={"tools": [SEARCH_TOOL]},
                    result_parsing_func=lambda r: r)
        client.chat.completions.create.assert_not_called()

    def test_image_request_uses_openai_size(self):
        body = provider().image_request("img", "a cat", "16:9")
        self.assertEqual(body["size"], "1536x1024")
        self.assertNotIn("aspect_ratio", body)


class Search(unittest.TestCase):
    def test_suffix(self):
        kw = sent(provider(SEARCH="suffix::online"), "m", {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "m:online")

    def test_model(self):
        kw = sent(provider(SEARCH="model:perplexity/sonar-pro"), "m",
                  {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "perplexity/sonar-pro")

    def test_body(self):
        kw = sent(provider(SEARCH='body:{"web_search_options": {}}'), "m",
                  {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "m")
        self.assertEqual(kw["extra_body"], {"web_search_options": {}})

    def test_not_applied_without_the_tool(self):
        kw = sent(provider(SEARCH="suffix::online"), "m")
        self.assertEqual(kw["model"], "m")

    def test_bad_spec(self):
        with self.assertRaisesRegex(ValueError, "PAPER_ORCHESTRA_LLM_SEARCH"):
            provider(SEARCH="google")


class BizRouter(unittest.TestCase):
    def bizrouter(self, **env):
        p = provider("bizrouter", **env)
        p._model_ids = set()  # skip the model-list check
        return p

    def test_defaults(self):
        p = self.bizrouter()
        self.assertEqual(p.base_url, "https://gateway.invalid/v1")
        self.assertEqual(p.max_request_mb, 8.0)

    def test_vendor_prefixes(self):
        p = self.bizrouter()
        self.assertEqual(p.resolve_model("gemini-3-flash"), "google/gemini-3-flash")
        self.assertEqual(p.resolve_model("gpt-5.5"), "openai/gpt-5.5")
        self.assertEqual(p.resolve_model("claude-x"), "anthropic/claude-x")
        self.assertEqual(p.resolve_model("gemini-3-pro-image-preview"), "google/gemini-3-pro-image")

    def test_unknown_model_is_not_retried(self):
        p = self.bizrouter()
        p._model_ids = {"google/gemini-3-flash"}
        with self.assertRaises(llm_gateway.NonRetryableError):
            p.resolve_model("gemini-nope")

    def test_search_model_default_and_suffix(self):
        kw = sent(self.bizrouter(), "gemini-3-flash", {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "google/gemini-3.1-pro-preview:search")
        kw = sent(self.bizrouter(SEARCH="suffix::search"), "gemini-3-flash", {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "google/gemini-3-flash:search")
        kw = sent(self.bizrouter(SEARCH="model:perplexity/sonar-pro"), "gemini-3-flash",
                  {"tools": [SEARCH_TOOL]})
        self.assertEqual(kw["model"], "perplexity/sonar-pro")

    def test_openai_models_drop_temperature(self):
        self.assertNotIn("temperature", sent(self.bizrouter(), "gpt-5.5", {"temperature": 0.3}))
        self.assertEqual(sent(self.bizrouter(), "gemini-3-flash", {"temperature": 0.3})["temperature"], 0.3)

    def test_image_request_uses_aspect_ratio(self):
        self.assertEqual(self.bizrouter().image_request("m", "p", "16:9")["aspect_ratio"], "16:9")


if __name__ == "__main__":
    unittest.main()
