"""LLM provider adapters. Local-first (Ollama), optional OpenAI-compatible endpoint (e.g. Groq)."""

import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from ballast.config import get_settings


class ProviderUnavailable(Exception):
    """The model endpoint could not be reached or returned an unusable response."""


@dataclass
class LLMResponse:
    data: dict[str, Any]
    provider: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse: ...


def _parse_json(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        content = content[content.find("{") :]
    start, end = content.find("{"), content.rfind("}")
    if start == -1 or end == -1:
        raise ProviderUnavailable("Model did not return a JSON object")
    try:
        parsed = json.loads(content[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ProviderUnavailable(f"Model returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ProviderUnavailable("Model JSON is not an object")
    return parsed


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        payload = {
            "model": self.model,
            "stream": False,
            "format": schema,  # Ollama >= 0.5 constrains decoding to this JSON schema
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Ollama unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise ProviderUnavailable(f"Ollama returned HTTP {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        return LLMResponse(
            data=_parse_json(body.get("message", {}).get("content", "")),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            prompt_tokens=body.get("prompt_eval_count"),
            completion_tokens=body.get("eval_count"),
        )


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        if not self.api_key:
            raise ProviderUnavailable("No API key configured for OpenAI-compatible provider")
        sys_prompt = system + "\n\nRespond ONLY with a JSON object matching this JSON schema:\n" + json.dumps(schema)
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}],
        }
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"LLM endpoint unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise ProviderUnavailable(f"LLM endpoint returned HTTP {resp.status_code}")
        body = resp.json()
        usage = body.get("usage") or {}
        return LLMResponse(
            data=_parse_json(body["choices"][0]["message"]["content"]),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )


def get_primary_provider() -> LLMProvider | None:
    s = get_settings()
    if s.llm_provider == "ollama":
        return OllamaProvider(s.ollama_base_url, s.ollama_model, s.llm_timeout_seconds)
    if s.llm_provider == "openai":
        return OpenAICompatibleProvider(s.openai_base_url, s.openai_api_key, s.openai_model, s.llm_timeout_seconds)
    return None  # "heuristic" -> deterministic only


async def provider_health() -> dict[str, Any]:
    s = get_settings()
    info: dict[str, Any] = {"provider": s.llm_provider, "fallback": s.llm_fallback}
    if s.llm_provider == "ollama":
        info["model"] = s.ollama_model
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                resp = await client.get(f"{s.ollama_base_url.rstrip('/')}/api/tags")
            models = [m.get("name") for m in resp.json().get("models", [])]
            info["reachable"] = True
            info["models"] = models
            info["model_available"] = any(m == s.ollama_model or m.startswith(s.ollama_model + ":") for m in models)
        except Exception as exc:  # noqa: BLE001
            info["reachable"] = False
            info["error"] = exc.__class__.__name__
    elif s.llm_provider == "openai":
        info["model"] = s.openai_model
        info["reachable"] = bool(s.openai_api_key)
    else:
        info["reachable"] = True
        info["model"] = "deterministic-rules"
    return info


_PROBE: dict[str, float | bool] = {"at": 0.0, "ok": False}


async def model_reachable(ttl_s: float = 30.0) -> bool:
    """Cheap, cached reachability probe (~1 s worst case) so a down model server never stalls a live call
    for the full LLM timeout. OpenAI-compatible providers are assumed reachable when a key is configured."""
    s = get_settings()
    if s.llm_provider != "ollama":
        return True
    now = time.monotonic()
    if now - float(_PROBE["at"]) < ttl_s:
        return bool(_PROBE["ok"])
    ok = False
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{s.ollama_base_url.rstrip('/')}/api/tags")
        models = [m.get("name", "") for m in resp.json().get("models", [])]
        ok = any(m == s.ollama_model or m.startswith(s.ollama_model + ":") for m in models)
    except Exception:  # noqa: BLE001
        ok = False
    _PROBE.update(at=now, ok=ok)
    return ok
