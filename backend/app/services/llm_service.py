from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think_tags(text: str) -> str:
    """Remove Qwen3 <think>...</think> blocks from final assistant text."""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    if "<think>" in cleaned.lower():
        # Unclosed think tag at the start
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx]
    return cleaned.strip()


class _StreamThinkFilter:
    """Incrementally suppresses <think>...</think> blocks during token streaming."""

    def __init__(self, strip: bool = True) -> None:
        self.strip = strip
        self._buffer = ""
        self._in_think = False

    def feed(self, chunk: str) -> str:
        if not self.strip:
            return chunk
        self._buffer += chunk
        output: list[str] = []

        while self._buffer:
            lower = self._buffer.lower()
            if self._in_think:
                end_idx = lower.find("</think>")
                if end_idx == -1:
                    # Keep only a tail long enough to match a split closing tag
                    if len(self._buffer) > 8:
                        self._buffer = self._buffer[-8:]
                    break
                self._buffer = self._buffer[end_idx + len("</think>") :]
                self._in_think = False
                # Strip leading whitespace right after closing think block
                self._buffer = self._buffer.lstrip("\r\n ")
            else:
                start_idx = lower.find("<think>")
                if start_idx != -1:
                    if start_idx > 0:
                        output.append(self._buffer[:start_idx])
                    self._buffer = self._buffer[start_idx + len("<think>") :]
                    self._in_think = True
                else:
                    # Hold back potential partial "<think>" prefix
                    hold = 0
                    tag = "<think>"
                    for i in range(1, min(len(tag), len(lower) + 1)):
                        if lower.endswith(tag[:i]):
                            hold = i
                    if hold:
                        output.append(self._buffer[:-hold])
                        self._buffer = self._buffer[-hold:]
                    else:
                        output.append(self._buffer)
                        self._buffer = ""
                    break

        return "".join(output)

    def flush(self) -> str:
        if not self.strip:
            return ""
        if self._in_think:
            self._buffer = ""
            return ""
        remainder = self._buffer
        self._buffer = ""
        return remainder


class OllamaLLMService:
    """Async client for local Ollama inference using Qwen3."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def base_url(self) -> str:
        return self.settings.ollama_base_url.rstrip("/")

    @property
    def model(self) -> str:
        return self.settings.ollama_model

    async def check_health(self) -> dict[str, Any]:
        """Check whether Ollama is reachable and the configured model is pulled."""
        url = f"{self.base_url}/api/tags"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
            models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
            configured = self.model
            available = any(
                m == configured or m.startswith(f"{configured}:") or (":" not in configured and m == f"{configured}:latest")
                for m in models
            )
            return {
                "reachable": True,
                "base_url": self.base_url,
                "configured_model": configured,
                "model_available": available,
                "available_models": models,
                "error": None if available else f"Model '{configured}' is not pulled. Run: ollama pull {configured}",
            }
        except httpx.HTTPError as exc:
            return {
                "reachable": False,
                "base_url": self.base_url,
                "configured_model": self.model,
                "model_available": False,
                "available_models": [],
                "error": f"Ollama is unreachable at {self.base_url}: {exc}",
            }

    def _build_payload(
        self,
        messages: list[dict[str, str]],
        stream: bool,
        temperature: float | None = None,
        json_format: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "think": self.settings.ollama_enable_thinking,
            "options": {
                "temperature": self.settings.ollama_temperature if temperature is None else temperature,
                "num_ctx": self.settings.ollama_num_ctx,
            },
        }
        if json_format:
            payload["format"] = "json"
        return payload

    async def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        json_format: bool = False,
        strip_thinking: bool = True,
    ) -> str:
        """Send a non-streaming chat completion request to Ollama."""
        url = f"{self.base_url}/api/chat"
        payload = self._build_payload(
            messages=messages,
            stream=False,
            temperature=temperature,
            json_format=json_format,
        )
        try:
            async with httpx.AsyncClient(timeout=self.settings.ollama_timeout_seconds) as client:
                response = await client.post(url, json=payload)
                if response.status_code == 404:
                    raise ServiceUnavailableError(
                        f"Ollama model '{self.model}' was not found. Pull it with: ollama pull {self.model}",
                        code="ollama_model_missing",
                    )
                response.raise_for_status()
                data = response.json()
        except ServiceUnavailableError:
            raise
        except httpx.ConnectError as exc:
            raise ServiceUnavailableError(
                f"Cannot connect to Ollama at {self.base_url}. Make sure Ollama is running ('ollama serve').",
                code="ollama_unavailable",
                details={"detail": str(exc)},
            ) from exc
        except httpx.TimeoutException as exc:
            raise ServiceUnavailableError(
                "Ollama request timed out while generating a response.",
                code="ollama_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Ollama returned an error: {exc}",
                code="ollama_error",
            ) from exc

        content = data.get("message", {}).get("content", "")
        if strip_thinking and not json_format:
            return strip_think_tags(content)
        return content.strip()

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        strip_thinking: bool = True,
    ) -> AsyncIterator[str]:
        """Yield tokens from Ollama's streaming /api/chat endpoint."""
        url = f"{self.base_url}/api/chat"
        payload = self._build_payload(messages=messages, stream=True, temperature=temperature)
        filt = _StreamThinkFilter(strip=strip_thinking and not self.settings.ollama_enable_thinking)

        try:
            async with httpx.AsyncClient(timeout=self.settings.ollama_timeout_seconds) as client:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code == 404:
                        raise ServiceUnavailableError(
                            f"Ollama model '{self.model}' was not found. Pull it with: ollama pull {self.model}",
                            code="ollama_model_missing",
                        )
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            raise ServiceUnavailableError(
                                f"Ollama error: {chunk['error']}",
                                code="ollama_error",
                            )
                        token = chunk.get("message", {}).get("content", "")
                        if token:
                            visible = filt.feed(token)
                            if visible:
                                yield visible
                        if chunk.get("done"):
                            break
            tail = filt.flush()
            if tail:
                yield tail
        except ServiceUnavailableError:
            raise
        except httpx.ConnectError as exc:
            raise ServiceUnavailableError(
                f"Cannot connect to Ollama at {self.base_url}. Make sure Ollama is running ('ollama serve').",
                code="ollama_unavailable",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ServiceUnavailableError(
                "Ollama timed out while streaming a response.",
                code="ollama_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Ollama streaming error: {exc}",
                code="ollama_error",
            ) from exc


llm_service = OllamaLLMService()
