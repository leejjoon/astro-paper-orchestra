# OpenAI-compatible gateway backend.
#
# Runs the pipeline's Gemini-style call sites (google.genai `types.Part` contents plus
# `generation_configs` dicts) against any OpenAI-compatible chat-completions API:
# BizRouter, OpenRouter, a vLLM/LiteLLM server, OpenAI itself, ...
#
#   * text / image parts      -> chat.completions content parts
#   * application/pdf parts   -> page images (+ extracted text): not every gateway
#                                accepts PDF input for every model
#   * system_instruction      -> system message
#   * tools=[GoogleSearch]    -> the provider's search strategy (see SEARCH below)
#   * image generation        -> POST /images/generations
#
# What differs between gateways lives in a Provider: model-name mapping, how web search
# is requested, parameter quirks and the image request. Everything else is shared.
#
# Configuration (.env); the same names whatever the gateway:
#   PAPER_ORCHESTRA_LLM_BACKEND      google            native google-genai (Gemini / Vertex AI)
#                                    openai-compatible any OpenAI-compatible gateway
#                                    bizrouter         BizRouter preset (model-name prefixes, ...)
#                                    default: openai-compatible when ..._BASE_URL is set, else google
#   PAPER_ORCHESTRA_LLM_BASE_URL     the gateway's /v1 URL (a preset may supply it)
#   PAPER_ORCHESTRA_LLM_API_KEY
#   PAPER_ORCHESTRA_LLM_SEARCH       see SEARCH below (a preset may supply it)
#   PAPER_ORCHESTRA_LLM_MAX_REQUEST_MB   shrink images to keep requests under this size
#   PAPER_ORCHESTRA_LLM_PDF_DPI, PAPER_ORCHESTRA_LLM_PDF_MAX_PAGES   PDF page images (100, 40)
#   PAPER_ORCHESTRA_LLM_MODEL_ALIASES    name=id,name=id: map pipeline model names to gateway ids
#
# SEARCH, used for calls that ask for Google Search grounding:
#   none (default)             fail: the literature step must not run ungrounded
#   suffix:<s>                 append <s> to the model id      (e.g. suffix::online)
#   model:<id>                 use a dedicated search model    (e.g. model:perplexity/sonar-pro)
#   body:<json>                merge <json> into the request   (e.g. body:{"web_search_options":{}}
#                                                               or body:{"plugins":[{"id":"web"}]})
# A gateway with other quirks is a Provider subclass registered in PRESETS.

import base64
import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv  # type: ignore
from google.genai import types  # type: ignore
from openai import OpenAI  # type: ignore

load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

ENV_PREFIX = "PAPER_ORCHESTRA_LLM_"
# Names read before the settings were vendor-agnostic; they now fail loudly.
_RENAMED = {"BIZROUTER_BASE_URL": "PAPER_ORCHESTRA_LLM_BASE_URL",
            "BIZROUTER_API_KEY": "PAPER_ORCHESTRA_LLM_API_KEY",
            "BIZROUTER_SEARCH_MODEL": "PAPER_ORCHESTRA_LLM_SEARCH=model:<id>",
            "BIZROUTER_MAX_REQUEST_MB": "PAPER_ORCHESTRA_LLM_MAX_REQUEST_MB",
            "BIZROUTER_PDF_DPI": "PAPER_ORCHESTRA_LLM_PDF_DPI",
            "BIZROUTER_PDF_MAX_PAGES": "PAPER_ORCHESTRA_LLM_PDF_MAX_PAGES"}

MIN_IMAGE_SCALE = 0.4  # below this, page text is no longer legible: fail instead


class NonRetryableError(ValueError):
    """A request that would fail the same way if sent again (callers must not retry)."""


# --------------------------------------------------------------------------- search


class Search:
    """How a provider turns a request for web search into a chat-completions request."""

    def apply(self, model: str, kwargs: Dict[str, Any]) -> str:
        """Change kwargs in place if needed; return the model id to call."""
        raise NotImplementedError


class SearchNotConfigured(NonRetryableError):
    """The selected gateway cannot perform a required literature search."""


class NoSearch(Search):
    def __init__(self, provider_name: str, env_var: str):
        self.provider_name, self.env_var = provider_name, env_var

    def apply(self, model, kwargs):
        raise SearchNotConfigured(
            f"This call needs web search, but no search is configured for {self.provider_name}. "
            f"Set {self.env_var} (suffix:<s>, model:<id> or body:<json>).")


class SuffixSearch(Search):
    def __init__(self, suffix: str):
        self.suffix = suffix

    def apply(self, model, kwargs):
        return model if model.endswith(self.suffix) else model + self.suffix


class ModelSearch(Search):
    def __init__(self, model: str):
        self.model = model

    def apply(self, model, kwargs):
        return self.model


class BodySearch(Search):
    def __init__(self, body: Dict[str, Any]):
        self.body = body

    def apply(self, model, kwargs):
        kwargs.setdefault("extra_body", {}).update(self.body)
        return model


def parse_search(spec: Optional[str], provider_name: str,
                 env_var: str = ENV_PREFIX + "SEARCH") -> Search:
    spec = (spec or "").strip()
    if not spec or spec == "none":
        return NoSearch(provider_name, env_var)
    kind, _, arg = spec.partition(":")
    if kind == "suffix" and arg:
        return SuffixSearch(arg)
    if kind == "model" and arg:
        return ModelSearch(arg)
    if kind == "body" and arg:
        return BodySearch(json.loads(arg))
    raise ValueError(f"{env_var}={spec!r}: expected none, suffix:<s>, model:<id> or body:<json>")


# --------------------------------------------------------------------------- providers


def env(key: str) -> Optional[str]:
    return os.environ.get(ENV_PREFIX + key)


class Provider:
    """An OpenAI-compatible gateway, configured by PAPER_ORCHESTRA_LLM_*.

    Subclass to change model names, search or other quirks; the class attributes
    below are the defaults a subclass (preset) supplies.
    """

    name = "openai-compatible"
    display_name = "the OpenAI-compatible gateway"
    default_base_url: Optional[str] = None
    default_search: Optional[str] = None
    default_max_request_mb: Optional[float] = None  # None: no limit

    def __init__(self):
        backend = f"{ENV_PREFIX}BACKEND={self.name}"
        self.api_key = env("API_KEY")
        self.base_url = (env("BASE_URL") or self.default_base_url or "").rstrip("/")
        if not self.base_url:
            raise ValueError(f"{backend} requires {ENV_PREFIX}BASE_URL to be set.")
        if not self.api_key:
            raise ValueError(f"{backend} requires {ENV_PREFIX}API_KEY to be set.")
        mb = env("MAX_REQUEST_MB")
        self.max_request_mb = float(mb) if mb else self.default_max_request_mb
        self.pdf_dpi = int(env("PDF_DPI") or 100)
        self.pdf_max_pages = int(env("PDF_MAX_PAGES") or 40)
        self.model_aliases = dict(
            kv.strip().split("=", 1) for kv in (env("MODEL_ALIASES") or "").split(",") if "=" in kv)
        spec = env("SEARCH")
        self.search = parse_search(self.default_search if spec is None else spec, self.display_name)
        self._client: Optional[OpenAI] = None
        self._lock = threading.Lock()

    def client(self) -> OpenAI:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    self._client = OpenAI(base_url=self.base_url, api_key=self.api_key)
        return self._client

    # Hooks ------------------------------------------------------------------

    def resolve_model(self, model_name: str) -> str:
        """Map a pipeline model name (e.g. 'gemini-3.1-pro-preview') to the gateway's id."""
        return self.model_aliases.get(model_name, model_name)

    def adjust_params(self, model: str, kwargs: Dict[str, Any]) -> None:
        """Drop or rename request parameters a model does not accept."""

    def image_request(self, model: str, prompt: str, aspect_ratio: str) -> Dict[str, Any]:
        """Body of POST /images/generations (OpenAI style: a size, not an aspect ratio)."""
        sizes = {"1:1": "1024x1024", "16:9": "1536x1024", "4:3": "1536x1024",
                 "9:16": "1024x1536", "3:4": "1024x1536"}
        return {"model": model, "prompt": prompt, "n": 1,
                "size": sizes.get(aspect_ratio, "1024x1024")}

    # Calls ------------------------------------------------------------------

    def generate_text(self, contents: Any, model_name: str,
                      generation_configs: Optional[Dict] = None) -> str:
        """One chat completion; returns the response text."""
        cfg = dict(generation_configs or {})
        system_instruction = cfg.pop("system_instruction", None)
        tools = cfg.pop("tools", None)

        kwargs: Dict[str, Any] = {}
        model = self.resolve_model(model_name)
        if _wants_search(tools):
            model = self.search.apply(model, kwargs)
        for src, dst in (("temperature", "temperature"), ("max_output_tokens", "max_tokens"),
                         ("top_p", "top_p")):
            if src in cfg:
                kwargs[dst] = cfg.pop(src)
        self.adjust_params(model, kwargs)
        if cfg:
            print(f"Warning: ignoring generation configs not supported via {self.display_name}: "
                  f"{sorted(cfg)}")

        response = self.client().chat.completions.create(
            model=model,
            messages=self.contents_to_messages(contents, system_instruction),
            **kwargs,
        )
        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            # The provider refused the input before writing anything (seen with Anthropic models
            # on a whole paper); the same request is refused again.
            raise NonRetryableError(
                f"Refused by the provider's content filter (model={model}, "
                f"finish_reason=content_filter); use another model for this call")
        text = choice.message.content
        if isinstance(text, list):  # multimodal content array
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        if not text:
            raise ValueError(f"Empty response from {self.display_name} (model={model})")
        return text

    def generate_image(self, model_name: str, prompt: str, aspect_ratio: str = "16:9",
                       system_instruction: Optional[str] = None) -> Optional[bytes]:
        """Generate one image via /images/generations. Returns raw bytes."""
        full_prompt = f"{system_instruction}\n\n{prompt}" if system_instruction else prompt
        rsp = requests.post(
            f"{self.base_url}/images/generations",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=self.image_request(self.resolve_model(model_name), full_prompt, aspect_ratio),
            timeout=300,
        )
        if rsp.status_code != 200:
            raise RuntimeError(f"{self.display_name} image generation HTTP {rsp.status_code}: "
                               f"{rsp.text[:300]}")
        data = rsp.json()["data"][0]
        if data.get("b64_json"):
            return base64.b64decode(data["b64_json"])
        if data.get("url"):
            return requests.get(data["url"], timeout=60).content
        return None

    # Messages ---------------------------------------------------------------

    def contents_to_messages(self, contents: Any,
                             system_instruction: Optional[Any] = None) -> List[Dict[str, Any]]:
        items = contents if isinstance(contents, (list, tuple)) else [contents]
        content: List[Dict[str, Any]] = []
        for item in items:
            content.extend(self._part_to_openai(item))

        messages: List[Dict[str, Any]] = []
        if system_instruction:
            sys_parts = self._part_to_openai(system_instruction)
            sys_text = "\n\n".join(p["text"] for p in sys_parts if p.get("type") == "text")
            if sys_text:
                messages.append({"role": "system", "content": sys_text})
        max_bytes = int(self.max_request_mb * 1e6) if self.max_request_mb else None
        messages.append({"role": "user",
                         "content": fit_images(content, messages, max_bytes, self.display_name,
                                               ENV_PREFIX + "MAX_REQUEST_MB")})
        return messages

    def _part_to_openai(self, part: Any) -> List[Dict[str, Any]]:
        if part is None:
            return []
        if isinstance(part, str):
            return [{"type": "text", "text": part}]
        if isinstance(part, types.Content):
            out: List[Dict[str, Any]] = []
            for p in part.parts or []:
                out.extend(self._part_to_openai(p))
            return out
        if isinstance(part, types.Part):
            if part.text is not None:
                return [{"type": "text", "text": part.text}]
            if part.inline_data is not None:
                data = part.inline_data.data
                mime = (part.inline_data.mime_type or "").lower()
                if mime == "application/pdf":
                    return pdf_parts(data, self.pdf_dpi, self.pdf_max_pages)
                if mime.startswith("image/") or not mime:
                    return [image_part(data, mime or None)]
                raise ValueError(f"Unsupported inline data type for {self.display_name}: {mime}")
            raise ValueError(f"Unsupported google.genai Part for {self.display_name}: {part!r}"[:300])
        if isinstance(part, dict) and "type" in part:
            return [part]  # already OpenAI-format
        raise ValueError(f"Unsupported content item for {self.display_name}: {type(part)}")


class BizRouterProvider(Provider):
    """BizRouter (https://bizrouter.ai): vendor-prefixed model ids, ':search' models."""

    name = "bizrouter"
    display_name = "BizRouter"
    default_base_url = "https://api.bizrouter.ai/v1"
    # BizRouter rejects large request bodies with HTTP 413 ("Request body exceeds the permitted
    # size"). A ~8.2 MB request (26 PDF pages at 100 dpi plus the paper source) went through;
    # 32 MB of page-grid PNGs did not.
    default_max_request_mb = 8.0
    # Gemini's native grounding tool is not available through BizRouter; its ":search" models
    # are used. In tests on an astronomy topic, gemini-3.1-pro with search returned far more
    # ADS-verifiable titles (12/14) than gemini-3-flash (1/13) or perplexity/sonar-pro (6/10).
    # suffix::search would search with the calling model instead.
    default_search = "model:google/gemini-3.1-pro-preview:search"

    _ALIASES = {"gemini-3-pro-image-preview": "google/gemini-3-pro-image"}

    def __init__(self):
        super().__init__()
        self._model_ids: Optional[set] = None

    def _available_models(self) -> set:
        if self._model_ids is None:
            try:
                self._model_ids = {m.id for m in self.client().models.list().data}
            except Exception as e:
                print(f"Warning: could not list BizRouter models ({e}); skipping validation.")
                self._model_ids = set()
        return self._model_ids

    def resolve_model(self, model_name: str) -> str:
        if model_name in self.model_aliases:
            return self.model_aliases[model_name]
        if model_name in self._ALIASES:
            return self._ALIASES[model_name]
        if "/" in model_name:
            return model_name
        lower = model_name.lower()
        if lower.startswith("gemini"):
            candidate = f"google/{model_name}"
        elif lower.startswith(("gpt", "o1", "o3", "o4")):
            candidate = f"openai/{model_name}"
        elif lower.startswith("claude"):
            candidate = f"anthropic/{model_name}"
        else:
            candidate = model_name

        available = self._available_models()
        if available and candidate not in available:
            stripped = candidate.removesuffix("-preview")
            if stripped in available:
                return stripped
            raise NonRetryableError(
                f"Model '{model_name}' (resolved to '{candidate}') is not offered by BizRouter. "
                f"Use a full id such as 'google/gemini-3.1-pro-preview'.")
        return candidate

    def adjust_params(self, model, kwargs):
        # OpenAI reasoning models only accept the default temperature.
        if model.startswith("openai/"):
            kwargs.pop("temperature", None)

    def image_request(self, model, prompt, aspect_ratio):
        return {"model": model, "prompt": prompt, "n": 1, "aspect_ratio": aspect_ratio}


# PAPER_ORCHESTRA_LLM_BACKEND values served by a gateway; "google" is not a gateway.
PRESETS = {p.name: p for p in (Provider, BizRouterProvider)}
GOOGLE = "google"


# --------------------------------------------------------------------------- selection

_active: Optional[Provider] = None
_active_resolved = False
_active_lock = threading.Lock()


def backend_name() -> str:
    old = [k for k in _RENAMED if k in os.environ]
    if old:
        raise ValueError("These settings were renamed: "
                         + ", ".join(f"{k} -> {_RENAMED[k]}" for k in old) + " (see README).")
    name = (env("BACKEND") or "").strip().lower().replace("_", "-")
    if not name:
        name = Provider.name if env("BASE_URL") else GOOGLE
    if name != GOOGLE and name not in PRESETS:
        raise ValueError(f"{ENV_PREFIX}BACKEND={name}: expected one of "
                         f"{', '.join([GOOGLE, *PRESETS])}.")
    return name


def make_provider(name: str) -> Provider:
    return PRESETS[name]()


def active() -> Optional[Provider]:
    """The configured gateway, or None when calls go to google-genai directly."""
    global _active, _active_resolved
    if not _active_resolved:
        with _active_lock:
            if not _active_resolved:
                name = backend_name()
                _active = None if name == GOOGLE else make_provider(name)
                _active_resolved = True
    return _active


def set_active(provider: Optional[Provider]) -> None:
    """Use this provider (None: google-genai) instead of the configured one."""
    global _active, _active_resolved
    _active, _active_resolved = provider, True


# --------------------------------------------------------------------------- shared helpers


def _wants_search(tools: Optional[List[Any]]) -> bool:
    for t in tools or []:
        if isinstance(t, types.Tool) and t.google_search is not None:
            return True
        if isinstance(t, dict) and ("google_search" in t or t.get("type") == "google_search"):
            return True
    return False


def _sniff_image_mime(data: bytes, declared: Optional[str]) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return declared or "image/png"


def image_part(data: bytes, mime: Optional[str] = None) -> Dict[str, Any]:
    mime = _sniff_image_mime(data, mime)
    b64 = base64.b64encode(data).decode("utf-8")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def pdf_parts(pdf_bytes: bytes, dpi: int = 100, max_pages: int = 40) -> List[Dict[str, Any]]:
    """Render a PDF as page images plus its extracted text."""
    import pymupdf  # type: ignore

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    n_pages = doc.page_count
    n_send = min(n_pages, max_pages)
    text = "\n\n".join(f"--- page {i + 1} ---\n{doc[i].get_text()}" for i in range(n_pages))
    parts: List[Dict[str, Any]] = [{
        "type": "text",
        "text": (f"[Attached PDF document: {n_pages} pages. Extracted text follows, then "
                 f"images of {'all' if n_send == n_pages else f'the first {n_send}'} pages.]\n"
                 f"{text}"),
    }]
    for i in range(n_send):
        pix = doc[i].get_pixmap(dpi=dpi)
        parts.append(image_part(pix.tobytes("jpeg", jpg_quality=85), "image/jpeg"))
    doc.close()
    return parts


def request_bytes(content: List[Dict[str, Any]], other: List[Dict[str, Any]]) -> int:
    return sum(len(p["image_url"]["url"]) if p.get("type") == "image_url" else len(p.get("text", ""))
               for p in content) + sum(len(str(m.get("content", ""))) for m in other)


def fit_images(content: List[Dict[str, Any]], other_messages=(), max_bytes: Optional[int] = None,
               gateway: str = "the gateway", limit_var: str = "MAX_REQUEST_MB"
               ) -> List[Dict[str, Any]]:
    """Shrink the images in a message until the request is under max_bytes (None: no limit).

    Images are re-encoded as JPEG (quality 85), then all scaled by one factor, so pages
    stay equally legible. Raises NonRetryableError when even MIN_IMAGE_SCALE does not fit,
    rather than sending a request the gateway will refuse.
    """
    images = [i for i, p in enumerate(content) if p.get("type") == "image_url"]
    if not max_bytes or not images or request_bytes(content, list(other_messages)) <= max_bytes:
        return content

    import cv2  # type: ignore
    import numpy as np  # type: ignore

    decoded = {}
    for i in images:
        url = content[i]["image_url"]["url"]
        data = base64.b64decode(url.split(",", 1)[1])
        decoded[i] = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)

    before = request_bytes(content, list(other_messages))
    scale = 1.0
    while True:
        out = list(content)
        for i, img in decoded.items():
            if scale < 1.0:
                img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            out[i] = image_part(buf.tobytes(), "image/jpeg")
        size = request_bytes(out, list(other_messages))
        if size <= max_bytes:
            print(f" >> {gateway} request {before / 1e6:.1f} MB -> {size / 1e6:.1f} MB: "
                  f"{len(images)} image(s) as JPEG at {scale:.2f}x", flush=True)
            return out
        image_bytes = sum(len(out[i]["image_url"]["url"]) for i in images)
        room = max_bytes - (size - image_bytes)
        next_scale = scale * 0.95 * (max(room, 1) / image_bytes) ** 0.5
        if next_scale < MIN_IMAGE_SCALE:
            raise NonRetryableError(
                f"Request too large for {gateway}: {size / 1e6:.1f} MB with {len(images)} image(s) "
                f"at {scale:.2f}x; the limit is {max_bytes / 1e6:.1f} MB ({limit_var}). "
                f"Send fewer images per call.")
        scale = min(next_scale, scale * 0.95)
