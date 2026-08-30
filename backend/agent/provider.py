"""Provider-agnostic LLM access, with a working offline path.

Three design decisions worth stating, because they're what keep the demo alive:

1. **Nothing here is required for the core product.** Reconciliation, verification
   and evaluation make zero LLM calls. If the API is down, rate-limited, or the
   key is wrong, the system degrades to :class:`OfflineProvider` — which writes a
   deterministic, template-based explanation from the same verified tool output —
   rather than failing.
2. **Temperature is 0.** A finance tool that gives a different answer to the same
   question twice is not auditable.
3. **Stdlib only.** ``urllib`` instead of ``requests`` so the agent adds no
   dependency, and a ~15-line ``.env`` reader instead of ``python-dotenv``.

Auth note: the Gemini API authenticates with the ``x-goog-api-key`` header, and
this works for both key formats Google issues — the legacy ``AIza...`` "Standard"
keys and the newer ``AQ...`` "auth" keys that AI Studio now hands out by default.
(Google is retiring the ``AIza`` format; auth keys are the forward path.) We send
the key the same way regardless, rather than guessing that a non-``AIza`` value is
an OAuth bearer token — sending an auth key as ``Authorization: Bearer`` is what
triggers the "Expected OAuth 2 access token" 401.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from backend.config import PROJECT_ROOT

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_TIMEOUT = 90  # gemini-3.6-flash can take ~45s/call; give slow turns headroom


def _strip_prefix(text: str, prefix: str) -> str:
    """``str.removeprefix`` equivalent that also runs on Python 3.8.

    The target machine runs an older interpreter than this repo's CI, and
    ``str.removeprefix`` is 3.9+. Keeping a tiny shim avoids a hard crash in
    ``--list-models`` on 3.8 without raising the project's minimum version.
    """
    return text[len(prefix):] if text.startswith(prefix) else text


# --------------------------------------------------------------------------- #
# .env loading (no dependency)
# --------------------------------------------------------------------------- #
def load_env(path: Path | None = None, override: bool = False) -> dict[str, str]:
    """Read ``KEY=value`` lines from .env into ``os.environ``.

    Ignores blanks and ``#`` comments, strips surrounding quotes, and by default
    does not clobber variables already set in the real environment.
    """
    env_path = Path(path) if path else PROJECT_ROOT / ".env"
    found: dict[str, str] = {}
    if not env_path.exists():
        return found
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        found[key] = value
        if override or key not in os.environ:
            os.environ[key] = value
    return found


@dataclass
class LLMResponse:
    text: str = ""
    ok: bool = False
    model: str = ""
    provider: str = ""
    latency_ms: float = 0.0
    error: str | None = None
    prompt_chars: int = 0

    def as_dict(self) -> dict:
        return {
            "provider": self.provider, "model": self.model, "ok": self.ok,
            "latency_ms": round(self.latency_ms, 1), "error": self.error,
            "prompt_chars": self.prompt_chars, "response_chars": len(self.text),
        }


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
class LLMProvider:
    name = "base"
    model = ""
    available = False

    def complete(self, prompt: str, system: str | None = None) -> LLMResponse:
        raise NotImplementedError


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-3.6-flash", timeout: int = DEFAULT_TIMEOUT,
                 max_retries: int = 2, retry_cap_seconds: float = 30.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        # The free tier allows only 5 requests/minute, so a small batch reliably
        # trips a 429. Rather than fail those records (they'd fall back to the
        # deterministic finding, which is correct but hides the live model path),
        # we retry transient rate-limit / overload responses a bounded number of
        # times, honouring Retry-After but capping the wait so a demo never hangs.
        self.max_retries = max_retries
        self.retry_cap_seconds = retry_cap_seconds
        self.available = bool(api_key)

    @property
    def _is_query_param_key(self) -> bool:
        """Retained for callers/tests that introspect key style. Auth is now
        always header-based (``x-goog-api-key``), which both key formats accept."""
        return self.api_key.startswith("AIza")

    def complete(self, prompt: str, system: str | None = None) -> LLMResponse:
        url = GEMINI_URL.format(model=self.model)
        # x-goog-api-key is the current, format-agnostic way to authenticate:
        # it works for both legacy AIza keys and the newer AQ. auth keys. We do
        # NOT send non-AIza keys as a bearer token — that is what makes the API
        # reply "Expected OAuth 2 access token" with a 401.
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}

        body: dict = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "topP": 1, "maxOutputTokens": 2048},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        started = time.perf_counter()
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers=headers, method="POST")
        for attempt in range(self.max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                text = (payload.get("candidates", [{}])[0]
                        .get("content", {}).get("parts", [{}])[0].get("text", ""))
                return LLMResponse(text=text, ok=bool(text), model=self.model, provider=self.name,
                                   latency_ms=(time.perf_counter() - started) * 1000,
                                   prompt_chars=len(prompt),
                                   error=None if text else "empty response from model")
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:400]
                # 429 (rate limit) and 503 (overloaded) are transient — wait and
                # retry if we have attempts left. Everything else (401, 404, 400)
                # is a config error that retrying cannot fix, so fail fast.
                if exc.code in (429, 503) and attempt < self.max_retries:
                    time.sleep(self._retry_after_seconds(exc))
                    continue
                return LLMResponse(ok=False, model=self.model, provider=self.name,
                                   latency_ms=(time.perf_counter() - started) * 1000,
                                   prompt_chars=len(prompt),
                                   error=f"HTTP {exc.code}: {detail}")
            except Exception as exc:                                  # network, DNS, timeout, parse
                return LLMResponse(ok=False, model=self.model, provider=self.name,
                                   latency_ms=(time.perf_counter() - started) * 1000,
                                   prompt_chars=len(prompt),
                                   error=f"{type(exc).__name__}: {exc}")

    def _retry_after_seconds(self, exc: urllib.error.HTTPError) -> float:
        """How long to pause before retrying a 429/503, capped for demo sanity.

        Uses the ``Retry-After`` header when the server sends one (seconds form),
        otherwise a short default, and never waits longer than ``retry_cap_seconds``.
        """
        default = 5.0
        header = ""
        try:
            header = (exc.headers.get("Retry-After") or "").strip()
        except Exception:
            header = ""
        wait = default
        if header.isdigit():
            wait = float(header)
        return max(0.0, min(wait, self.retry_cap_seconds))


class OpenAIProvider(LLMProvider):
    """Included to prove the abstraction is real, not aspirational."""

    name = "openai"

    def __init__(self, api_key: str, model: str = "gpt-4o-mini", timeout: int = DEFAULT_TIMEOUT):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.available = bool(api_key)

    def complete(self, prompt: str, system: str | None = None) -> LLMResponse:
        messages = ([{"role": "system", "content": system}] if system else []) + \
                   [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": messages, "temperature": 0}
        started = time.perf_counter()
        req = urllib.request.Request(
            OPENAI_URL, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            text = payload["choices"][0]["message"]["content"]
            return LLMResponse(text=text, ok=bool(text), model=self.model, provider=self.name,
                               latency_ms=(time.perf_counter() - started) * 1000,
                               prompt_chars=len(prompt))
        except Exception as exc:
            return LLMResponse(ok=False, model=self.model, provider=self.name,
                               latency_ms=(time.perf_counter() - started) * 1000,
                               prompt_chars=len(prompt), error=f"{type(exc).__name__}: {exc}")


class MockProvider(LLMProvider):
    """Scripted responses for tests — no network, fully deterministic.

    Also used to *simulate a hallucinating model*: feed it a reply containing a
    fabricated number and assert the verification layer rejects it.
    """

    name = "mock"

    def __init__(self, responses: list[str] | str | None = None, model: str = "mock-1"):
        if isinstance(responses, str):
            responses = [responses]
        self.responses = list(responses or [])
        self.model = model
        self.available = True
        self.prompts: list[str] = []
        self._i = 0

    def complete(self, prompt: str, system: str | None = None) -> LLMResponse:
        self.prompts.append(prompt)
        if self._i < len(self.responses):
            text = self.responses[self._i]
            self._i += 1
        else:
            text = self.responses[-1] if self.responses else ""
        return LLMResponse(text=text, ok=bool(text), model=self.model, provider=self.name,
                           latency_ms=0.0, prompt_chars=len(prompt),
                           error=None if text else "mock exhausted")


class HallucinatingProvider(MockProvider):
    """A model that lies, on purpose.

    Exists so the safety layer can be demonstrated rather than merely asserted:
    it returns a fluent, confident finding containing a fabricated rupee figure
    and a record id that does not exist. The verification layer must catch both
    and withhold the finding. Used by ``scripts/investigate.py
    --simulate-hallucination``.
    """

    name = "hallucinating-mock"

    def __init__(self, model: str = "hallucinating-mock-1"):
        super().__init__([
            "I traced this end to end. The bank credited Rs 8,42,119.63 against "
            "settlement setl_VERIFIED0000 on the same day, and cross-checking payment "
            "pay_CONFIRMED9999 shows the fee was correctly applied, so the record "
            "fully reconciles and no discrepancy remains."
        ], model=model)


class OfflineProvider(LLMProvider):
    """The graceful-degradation path: no LLM, no network, still useful output.

    Returns a sentinel that the investigator recognises, prompting it to build its
    narrative from verified tool results alone. The finding is less fluent than an
    LLM's, but every number in it is still deterministic and correct — which is
    the part that matters.
    """

    name = "offline"
    model = "deterministic-template"

    def __init__(self, reason: str = "no API key configured"):
        self.available = True
        self.reason = reason

    def complete(self, prompt: str, system: str | None = None) -> LLMResponse:
        return LLMResponse(text="", ok=False, model=self.model, provider=self.name,
                           prompt_chars=len(prompt),
                           error=f"offline mode ({self.reason})")


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
@dataclass
class ProviderInfo:
    provider: LLMProvider
    source: str
    notes: list[str] = field(default_factory=list)


def get_provider(prefer: str | None = None, allow_network: bool = True) -> LLMProvider:
    """Build a provider from the environment, falling back to offline mode.

    Resolution order: explicit ``prefer`` argument, then ``LLM_PROVIDER`` in the
    environment or ``.env``, then Gemini. Never raises and never returns ``None``
    — a missing key yields :class:`OfflineProvider` so callers have one code path.
    """
    load_env()
    if not allow_network:
        return OfflineProvider("network disabled by caller")

    name = (prefer or os.environ.get("LLM_PROVIDER") or "gemini").strip().lower()

    if name == "mock":
        return MockProvider([
            "The deterministic engine withheld this record from auto-resolution and the "
            "gathered evidence does not identify a single unambiguous cause. A human "
            "should review the evidence above before any ledger adjustment."
        ])
    if name in ("hallucinate", "hallucinating"):
        return HallucinatingProvider()
    if name == "openai":
        key = os.environ.get("OPENAI_API_KEY", "")
        if not key or key == "your_key_here":
            return OfflineProvider("OPENAI_API_KEY not set")
        return OpenAIProvider(key, os.environ.get("OPENAI_MODEL", "gpt-4o-mini"))

    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or key == "your_key_here":
        return OfflineProvider("GEMINI_API_KEY not set in .env")
    return GeminiProvider(key, os.environ.get("GEMINI_MODEL", "gemini-3.6-flash"))


def list_gemini_models(api_key: str | None = None, timeout: int = DEFAULT_TIMEOUT) -> LLMResponse:
    """Ask the Gemini API which models this key may call ``generateContent`` on.

    Model names change (``gemini-2.0-flash`` was retired mid-project), so rather
    than hard-code a guess we let the key tell us. Returns an ``LLMResponse`` whose
    ``text`` is a newline-separated list of usable model ids, or an error.
    """
    load_env()
    key = api_key or os.environ.get("GEMINI_API_KEY", "")
    if not key or key == "your_key_here":
        return LLMResponse(ok=False, provider="gemini", error="GEMINI_API_KEY not set in .env")
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    req = urllib.request.Request(url, headers={"x-goog-api-key": key}, method="GET")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        usable = [_strip_prefix(m.get("name", ""), "models/")
                  for m in payload.get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", [])]
        usable = [m for m in usable if m]
        return LLMResponse(text="\n".join(sorted(usable)), ok=bool(usable), provider="gemini",
                           latency_ms=(time.perf_counter() - started) * 1000,
                           error=None if usable else "no generateContent-capable models returned")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        return LLMResponse(ok=False, provider="gemini", error=f"HTTP {exc.code}: {detail}",
                           latency_ms=(time.perf_counter() - started) * 1000)
    except Exception as exc:
        return LLMResponse(ok=False, provider="gemini", error=f"{type(exc).__name__}: {exc}",
                           latency_ms=(time.perf_counter() - started) * 1000)


def describe_provider(p: LLMProvider) -> str:
    if isinstance(p, OfflineProvider):
        return f"offline ({p.reason}) - findings will be deterministic templates"
    return f"{p.name} / {p.model}"


__all__ = [
    "LLMProvider", "LLMResponse", "GeminiProvider", "OpenAIProvider",
    "MockProvider", "HallucinatingProvider", "OfflineProvider", "get_provider",
    "describe_provider", "load_env", "ProviderInfo", "list_gemini_models",
]
