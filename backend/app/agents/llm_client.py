"""LlamaIndex LLM client factory.

Supports local Ollama (default) and OpenAI-compatible endpoints via settings.
"""

from __future__ import annotations

import httpx

from app.core.config import settings


def get_ollama_status(base_url: str | None = None, preferred_model: str | None = None) -> dict:
    """Check Ollama availability and installed models."""
    url = (base_url or settings.llm_base_url or "http://127.0.0.1:11434").rstrip("/")
    want_model = preferred_model or settings.llm_model
    try:
        resp = httpx.get(f"{url}/api/tags", timeout=3.0)
        if resp.status_code != 200:
            return {"available": False, "base_url": url, "models": [], "model": want_model, "reason": f"HTTP {resp.status_code}"}
        data = resp.json()
        models = [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
        chosen = want_model
        if want_model not in models:
            # Match by prefix (e.g. qwen2.5-coder:3b vs latest tag).
            matches = [m for m in models if m.split(":")[0] == want_model.split(":")[0] or m.startswith(want_model.split(":")[0])]
            if matches:
                chosen = matches[0]
            elif models and want_model not in models:
                chosen = want_model
        reason = ""
        if want_model not in models and not [m for m in models if m.split(":")[0] == want_model.split(":")[0]]:
            reason = f"Model '{want_model}' is not pulled in Ollama yet. Run: ollama pull {want_model}"
        return {
            "available": True,
            "base_url": url,
            "models": models,
            "model": chosen,
            "model_installed": want_model in models or bool(reason == ""),
            "reason": reason,
        }
    except (httpx.HTTPError, ValueError) as error:
        return {
            "available": False,
            "base_url": url,
            "models": [],
            "model": want_model,
            "reason": f"Ollama is not reachable at {url} ({type(error).__name__}).",
        }


def build_llm(provider: str | None = None, model: str | None = None, base_url: str | None = None, api_key: str | None = None, timeout: float | None = None, json_mode: bool = True):
    """Build a LlamaIndex LLM instance and an availability metadata dict."""
    prov = (provider or settings.llm_provider or "ollama").lower()
    timeout_val = timeout or settings.llm_timeout_seconds

    if prov == "ollama":
        status = get_ollama_status(base_url, model)
        use_model = status.get("model") or model or settings.llm_model
        if not status["available"]:
            return None, {"provider": "ollama", "model": use_model, "enabled": False, "reason": status.get("reason", "Ollama unavailable")}
        if status.get("reason") and not status.get("model_installed", True):
            # Model missing even after fallback.
            pass
        if status.get("reason") and use_model == (model or settings.llm_model):
            # Requested model missing and no same-family fallback was found.
            if not any(m.split(":")[0] == (model or settings.llm_model).split(":")[0] for m in status.get("models", [])):
                return None, {"provider": "ollama", "model": use_model, "enabled": False, "reason": status["reason"], "models": status.get("models", [])}

        from llama_index.llms.ollama import Ollama

        base = (base_url or settings.llm_base_url or "http://127.0.0.1:11434").rstrip("/")
        llm = Ollama(
            model=use_model,
            base_url=base,
            temperature=0.05,
            request_timeout=timeout_val,
            json_mode=json_mode,
            context_window=8192,
            additional_kwargs={
                "num_predict": settings.llm_max_tokens,
                "num_ctx": 8192,
            },
            keep_alive="15m",
        )
        return llm, {
            "provider": "ollama",
            "model": use_model,
            "base_url": base,
            "enabled": True,
            "models": status.get("models", []),
        }

    # OpenAI-compatible provider (OpenAI, OpenRouter, vLLM, LM Studio, etc.).
    key = api_key or settings.llm_api_key
    if not key:
        return None, {"provider": prov, "enabled": False, "reason": "No LLM API key configured."}
    from llama_index.llms.openai import OpenAI

    use_model = model or settings.llm_model or "gpt-4o-mini"
    llm = OpenAI(
        model=use_model,
        api_key=key,
        api_base=base_url or settings.llm_base_url or None,
        temperature=0.05,
        timeout=timeout_val,
        max_tokens=settings.llm_max_tokens,
    )
    return llm, {"provider": prov, "model": use_model, "enabled": True}
