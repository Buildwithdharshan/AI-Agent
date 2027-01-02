"""Unified LLM Provider Registry for Nexora AI.

Preserves existing Ollama local inference unchanged and adds Groq's
OpenAI-compatible Chat Completions API (`openai/gpt-oss-120b`) using
`httpx` (already installed, zero extra heavyweight dependencies).

Security:
- API keys are read strictly from backend environment settings (`GROQ_API_KEY`).
- Keys are never hardcoded, logged, or exposed to the frontend.
- Model availability is verified via the actual provider API before reporting available.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.services.llm_service import llm_service

logger = logging.getLogger(__name__)

ProviderId = Literal["ollama", "groq"]


@dataclass(frozen=True)
class ModelSpec:
    id: str  # unique registry key: "{provider}:{model_id}"
    provider: ProviderId
    provider_label: str
    display_name: str
    model_id: str
    inference: Literal["local", "cloud"]


class GroqLLMService:
    """Async client for Groq OpenAI-compatible Chat Completions API."""

    @property
    def base_url(self) -> str:
        return get_settings().groq_base_url.rstrip("/")

    @property
    def api_key(self) -> str:
        return (get_settings().groq_api_key or "").strip()

    @property
    def timeout_seconds(self) -> float:
        return float(get_settings().groq_timeout_seconds)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _ensure_api_key(self) -> None:
        if not self.api_key:
            raise ServiceUnavailableError(
                "Groq API key is not configured. Set GROQ_API_KEY in the backend .env file.",
                code="groq_api_key_missing",
            )

    def _handle_http_status(self, status_code: int, detail: str = "") -> None:
        if status_code == 401 or status_code == 403:
            raise ServiceUnavailableError(
                "Groq authentication failed. Verify GROQ_API_KEY is valid and active.",
                code="groq_auth_error",
            )
        if status_code == 404:
            raise ServiceUnavailableError(
                f"Requested Groq model was not found or is unavailable. {detail}".strip(),
                code="groq_model_not_found",
            )
        if status_code == 429:
            raise AppError(
                "Groq rate limit reached. Please wait a moment and try again.",
                status_code=429,
                code="groq_rate_limited",
            )
        if status_code >= 500:
            raise ServiceUnavailableError(
                "Groq cloud service is temporarily unavailable. Please try again shortly.",
                code="groq_upstream_error",
            )
        raise ServiceUnavailableError(
            f"Groq request failed (HTTP {status_code}).",
            code="groq_error",
        )

    async def check_model_availability(self, model_id: str) -> dict[str, Any]:
        """Verify live availability of a Groq model through the actual /models API."""
        if not self.api_key:
            return {
                "available": False,
                "status": "not_configured",
                "error": "GROQ_API_KEY is not configured on the backend.",
            }
        url = f"{self.base_url}/models"
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                response = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
            if response.status_code in (401, 403):
                return {
                    "available": False,
                    "status": "auth_error",
                    "error": "Invalid or unauthorized GROQ_API_KEY.",
                }
            if response.status_code == 429:
                return {
                    "available": False,
                    "status": "rate_limited",
                    "error": "Groq API rate limit hit while checking availability.",
                }
            response.raise_for_status()
            payload = response.json()
            model_ids = {
                str(m.get("id", "")).strip()
                for m in (payload.get("data") or [])
                if isinstance(m, dict) and m.get("id")
            }
            if model_id in model_ids:
                return {"available": True, "status": "available", "error": None}
            return {
                "available": False,
                "status": "model_unavailable",
                "error": f"Model '{model_id}' is not enabled or available for this Groq API key.",
            }
        except httpx.TimeoutException:
            return {
                "available": False,
                "status": "timeout",
                "error": "Timed out while contacting Groq API.",
            }
        except httpx.HTTPError as exc:
            logger.warning("Groq availability check failed: %s", type(exc).__name__)
            return {
                "available": False,
                "status": "unreachable",
                "error": "Could not reach Groq API.",
            }

    def _adapter_name(self) -> str:
        return "GroqLLMService"

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model_id: str,
        temperature: float | None = None,
    ) -> str:
        """Send a non-streaming Chat Completions request to Groq."""
        self._ensure_api_key()
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "stream": False,
            "temperature": get_settings().ollama_temperature if temperature is None else temperature,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(url, headers=self._headers(), json=payload)
            logger.info(
                "provider_response adapter=%s provider=groq model_id=%s stream=false http_status=%d",
                self._adapter_name(),
                model_id,
                response.status_code,
            )
            if response.status_code >= 400:
                self._handle_http_status(response.status_code)
            data = response.json()
        except (AppError, ServiceUnavailableError):
            raise
        except httpx.TimeoutException as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s code=groq_timeout", self._adapter_name(), model_id)
            raise ServiceUnavailableError(
                "Groq request timed out while generating a response.",
                code="groq_timeout",
            ) from exc
        except httpx.ConnectError as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s code=groq_unavailable", self._adapter_name(), model_id)
            raise ServiceUnavailableError(
                "Cannot connect to Groq API. Check your internet connection.",
                code="groq_unavailable",
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s exc=%s", self._adapter_name(), model_id, type(exc).__name__)
            raise ServiceUnavailableError(
                "Groq returned an unexpected HTTP error.",
                code="groq_error",
            ) from exc

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return ""
        content = (choices[0].get("message") or {}).get("content") or ""
        return str(content).strip()

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        model_id: str,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        """Yield streamed tokens from Groq's OpenAI-compatible SSE endpoint."""
        self._ensure_api_key()
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "stream": True,
            "temperature": get_settings().ollama_temperature if temperature is None else temperature,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                async with client.stream("POST", url, headers=self._headers(), json=payload) as response:
                    logger.info(
                        "provider_response adapter=%s provider=groq model_id=%s stream=true http_status=%d",
                        self._adapter_name(),
                        model_id,
                        response.status_code,
                    )
                    if response.status_code >= 400:
                        self._handle_http_status(response.status_code)
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            err_msg = chunk["error"].get("message", "Groq streaming error.") if isinstance(chunk["error"], dict) else str(chunk["error"])
                            raise ServiceUnavailableError(err_msg, code="groq_error")
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        token = delta.get("content") or ""
                        if token:
                            yield str(token)
        except (AppError, ServiceUnavailableError):
            raise
        except httpx.TimeoutException as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s code=groq_timeout", self._adapter_name(), model_id)
            raise ServiceUnavailableError(
                "Groq timed out while streaming a response.",
                code="groq_timeout",
            ) from exc
        except httpx.ConnectError as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s code=groq_unavailable", self._adapter_name(), model_id)
            raise ServiceUnavailableError(
                "Cannot connect to Groq API. Check your internet connection.",
                code="groq_unavailable",
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("provider_error adapter=%s provider=groq model_id=%s exc=%s", self._adapter_name(), model_id, type(exc).__name__)
            raise ServiceUnavailableError(
                "Groq streaming request failed.",
                code="groq_error",
            ) from exc

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        content_type: str,
        model_id: str | None = None,
    ) -> dict[str, Any]:
        """Transcribe spoken audio with automatic language detection via Groq Whisper.

        Intentionally omits the `language` parameter so Whisper detects English, Tamil,
        Hindi, and other supported languages (including natural code-switching) automatically.
        Audio is processed strictly in memory and never logged or persisted to disk.
        """
        self._ensure_api_key()
        target_model = (model_id or get_settings().groq_transcription_model or "whisper-large-v3-turbo").strip()
        url = f"{self.base_url}/audio/transcriptions"
        timeout = min(self.timeout_seconds, 60.0)
        files = {"file": (filename, audio_bytes, content_type)}
        data = {
            "model": target_model,
            "response_format": "verbose_json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    files=files,
                    data=data,
                )
            logger.info(
                "transcription_response adapter=%s provider=groq model_id=%s bytes=%d http_status=%d",
                self._adapter_name(),
                target_model,
                len(audio_bytes),
                response.status_code,
            )
            if response.status_code >= 400:
                self._handle_http_status(response.status_code)
            payload = response.json()
        except (AppError, ServiceUnavailableError):
            raise
        except httpx.TimeoutException as exc:
            logger.warning(
                "transcription_error adapter=%s provider=groq model_id=%s code=groq_timeout",
                self._adapter_name(),
                target_model,
            )
            raise ServiceUnavailableError(
                "Speech transcription timed out. Please try a shorter recording.",
                code="groq_timeout",
            ) from exc
        except httpx.ConnectError as exc:
            logger.warning(
                "transcription_error adapter=%s provider=groq model_id=%s code=groq_unavailable",
                self._adapter_name(),
                target_model,
            )
            raise ServiceUnavailableError(
                "Cannot connect to the speech transcription service. Check your internet connection.",
                code="groq_unavailable",
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning(
                "transcription_error adapter=%s provider=groq model_id=%s exc=%s",
                self._adapter_name(),
                target_model,
                type(exc).__name__,
            )
            raise ServiceUnavailableError(
                "Speech transcription failed. Please try again.",
                code="groq_error",
            ) from exc

        text = str(payload.get("text") or "").strip()
        detected_language = str(payload.get("language") or "").strip() or None
        raw_duration = payload.get("duration")
        duration = float(raw_duration) if isinstance(raw_duration, (int, float)) else None
        logger.info(
            "transcription_complete adapter=%s model_id=%s detected_language=%s duration=%s",
            self._adapter_name(),
            target_model,
            detected_language or "unknown",
            duration,
        )
        return {
            "text": text,
            "language": detected_language,
            "duration": duration,
            "model": target_model,
        }


groq_llm_service = GroqLLMService()


def get_registered_models() -> list[ModelSpec]:
    """Return all registered models across configured providers."""
    settings = get_settings()
    return [
        ModelSpec(
            id=f"ollama:{settings.ollama_model}",
            provider="ollama",
            provider_label="Ollama",
            display_name=settings.ollama_model,
            model_id=settings.ollama_model,
            inference="local",
        ),
        ModelSpec(
            id="groq:openai/gpt-oss-120b",
            provider="groq",
            provider_label="Groq",
            display_name="GPT-OSS 120B",
            model_id="openai/gpt-oss-120b",
            inference="cloud",
        ),
    ]


def model_execution_metadata(spec: ModelSpec) -> dict[str, str]:
    """Return authoritative execution metadata describing the actual provider & model used."""
    adapter = "GroqLLMService" if spec.provider == "groq" else "OllamaLLMService"
    return {
        "provider": spec.provider,
        "provider_label": spec.provider_label,
        "model_id": spec.model_id,
        "model_display_name": spec.display_name,
        "model_label": f"{spec.provider_label} · {spec.display_name}",
        "inference": spec.inference,
        "adapter": adapter,
    }


def resolve_model_spec(
    provider: str | None = None,
    model_id: str | None = None,
) -> ModelSpec:
    """Resolve and strictly allowlist requested provider/model.

    Never silently falls back to Ollama/Qwen when a different provider or model is explicitly requested.
    """
    specs = get_registered_models()
    default_spec = specs[0]
    p_clean = (provider or "").strip().lower()
    m_clean = (model_id or "").strip()

    if not p_clean and not m_clean:
        return default_spec

    for spec in specs:
        if p_clean and m_clean and spec.provider == p_clean and spec.model_id == m_clean:
            return spec
        if m_clean and not p_clean and (spec.model_id == m_clean or spec.id == m_clean):
            return spec
        if p_clean and not m_clean and spec.provider == p_clean:
            return spec

    raise AppError(
        f"The selected AI model ({p_clean or 'unknown'}:{m_clean or 'default'}) is not supported.",
        status_code=400,
        code="unsupported_model",
    )


class LLMProviderRegistry:
    """Unified dispatch layer routing chat & streaming calls to the selected allowlisted model."""

    async def list_models_with_status(self) -> list[dict[str, Any]]:
        specs = get_registered_models()
        ollama_health = await llm_service.check_health()
        out: list[dict[str, Any]] = []
        for spec in specs:
            if spec.provider == "ollama":
                avail = bool(ollama_health.get("reachable") and ollama_health.get("model_available"))
                status_str = "available" if avail else ("model_missing" if ollama_health.get("reachable") else "offline")
                err = ollama_health.get("error")
            else:
                groq_check = await groq_llm_service.check_model_availability(spec.model_id)
                avail = bool(groq_check["available"])
                status_str = str(groq_check["status"])
                err = groq_check["error"]
            out.append(
                {
                    "id": spec.id,
                    "provider": spec.provider,
                    "provider_label": spec.provider_label,
                    "display_name": spec.display_name,
                    "model_id": spec.model_id,
                    "inference": spec.inference,
                    "available": avail,
                    "status": status_str,
                    "error": err,
                }
            )
        return out

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        provider: str | None = None,
        model_id: str | None = None,
        temperature: float | None = None,
    ) -> tuple[str, ModelSpec]:
        spec = resolve_model_spec(provider, model_id)
        adapter = "GroqLLMService" if spec.provider == "groq" else "OllamaLLMService"
        fallback_reason = "default_local_model" if (not provider and not model_id) else "none"
        logger.info(
            "llm_route_dispatch requested_provider=%s requested_model=%s adapter=%s actual_model_id=%s stream=false fallback_reason=%s",
            provider or "none",
            model_id or "none",
            adapter,
            spec.model_id,
            fallback_reason,
        )
        if spec.provider == "groq":
            text = await groq_llm_service.chat(messages, model_id=spec.model_id, temperature=temperature)
            return text, spec
        text = await llm_service.chat(messages, temperature=temperature)
        logger.info("provider_response adapter=OllamaLLMService provider=ollama model_id=%s stream=false status=ok", spec.model_id)
        return text, spec

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        provider: str | None = None,
        model_id: str | None = None,
        temperature: float | None = None,
    ) -> tuple[ModelSpec, AsyncIterator[str]]:
        spec = resolve_model_spec(provider, model_id)
        adapter = "GroqLLMService" if spec.provider == "groq" else "OllamaLLMService"
        fallback_reason = "default_local_model" if (not provider and not model_id) else "none"
        logger.info(
            "llm_route_dispatch requested_provider=%s requested_model=%s adapter=%s actual_model_id=%s stream=true fallback_reason=%s",
            provider or "none",
            model_id or "none",
            adapter,
            spec.model_id,
            fallback_reason,
        )
        if spec.provider == "groq":
            return spec, groq_llm_service.stream_chat(messages, model_id=spec.model_id, temperature=temperature)
        return spec, llm_service.stream_chat(messages, temperature=temperature)


llm_provider_registry = LLMProviderRegistry()
