"""Async HTTP client connecting the standalone Telegram bot to NexoraAI FastAPI."""

from __future__ import annotations

from typing import Any

import httpx


class NexoraApiError(Exception):
    """Base error for NexoraAI API communication failures."""

    def __init__(self, user_message: str, *, code: str = "api_error", status_code: int | None = None) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code
        self.status_code = status_code


class BackendUnavailableError(NexoraApiError):
    pass


class AccountNotLinkedError(NexoraApiError):
    pass


class RateLimitedError(NexoraApiError):
    pass


class NexoraApiClient:
    """Thin async client for the NexoraAI backend Telegram integration endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        bridge_secret: str,
        timeout_seconds: float = 130.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._bridge_secret = bridge_secret
        self._timeout = httpx.Timeout(timeout_seconds, connect=5.0)
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(timeout=self._timeout)

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Telegram-Bridge-Secret": self._bridge_secret,
        }

    async def close(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    def _extract_error(self, response: httpx.Response) -> tuple[str, str]:
        try:
            data = response.json()
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                return str(err.get("code") or "api_error"), str(err.get("message") or "Request failed.")
            if isinstance(data, dict) and data.get("detail"):
                return "api_error", str(data["detail"])
        except Exception:
            pass
        return "api_error", "NexoraAI could not process that request right now."

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        code, message = self._extract_error(response)
        if response.status_code == 429:
            raise RateLimitedError(
                "You are sending requests too quickly. Please wait a few seconds and try again.",
                code="rate_limited",
                status_code=429,
            )
        if response.status_code == 403 and code in ("telegram_not_linked", "telegram_membership_inactive"):
            raise AccountNotLinkedError(message, code=code, status_code=403)
        if response.status_code == 503:
            raise BackendUnavailableError(
                "NexoraAI's Telegram bridge is temporarily unavailable. Please try again shortly.",
                code=code,
                status_code=503,
            )
        raise NexoraApiError(message, code=code, status_code=response.status_code)

    async def check_health(self) -> dict[str, Any]:
        """Check backend health endpoint (never raises raw exceptions to callers)."""
        try:
            resp = await self._client.get(f"{self._base_url}/api/health", timeout=5.0)
            resp.raise_for_status()
            return resp.json()
        except httpx.TimeoutException:
            return {"status": "unreachable", "error": "timeout"}
        except Exception:
            return {"status": "unreachable", "error": "connection_failed"}

    async def get_binding(self, telegram_user_id: int) -> dict[str, Any]:
        try:
            resp = await self._client.get(
                f"{self._base_url}/api/integrations/telegram/me",
                params={"telegram_user_id": telegram_user_id},
                headers=self._headers(),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise BackendUnavailableError(
                "NexoraAI is currently offline or unreachable. Please make sure the local backend is running.",
                code="backend_unreachable",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()

    async def link_account(
        self,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_username: str | None,
        code: str,
    ) -> dict[str, Any]:
        try:
            resp = await self._client.post(
                f"{self._base_url}/api/integrations/telegram/link",
                headers=self._headers(),
                json={
                    "telegram_user_id": telegram_user_id,
                    "telegram_chat_id": telegram_chat_id,
                    "telegram_username": telegram_username,
                    "code": code,
                },
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise BackendUnavailableError(
                "NexoraAI is currently offline. Please start the backend and try linking again.",
                code="backend_unreachable",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()

    async def unlink_account(self, telegram_user_id: int) -> dict[str, Any]:
        try:
            resp = await self._client.post(
                f"{self._base_url}/api/integrations/telegram/unlink",
                headers=self._headers(),
                json={"telegram_user_id": telegram_user_id},
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise BackendUnavailableError(
                "NexoraAI is currently offline. Could not unlink right now.",
                code="backend_unreachable",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()

    async def reset_conversation(
        self,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
    ) -> dict[str, Any]:
        try:
            resp = await self._client.post(
                f"{self._base_url}/api/integrations/telegram/reset",
                headers=self._headers(),
                json={
                    "telegram_user_id": telegram_user_id,
                    "telegram_chat_id": telegram_chat_id,
                },
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise BackendUnavailableError(
                "NexoraAI is currently offline. Could not reset your conversation right now.",
                code="backend_unreachable",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()

    async def send_message(
        self,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_username: str | None,
        telegram_message_id: int | None,
        message: str,
        use_rag: bool = True,
    ) -> dict[str, Any]:
        try:
            resp = await self._client.post(
                f"{self._base_url}/api/integrations/telegram/message",
                headers=self._headers(),
                json={
                    "telegram_user_id": telegram_user_id,
                    "telegram_chat_id": telegram_chat_id,
                    "telegram_username": telegram_username,
                    "telegram_message_id": telegram_message_id,
                    "message": message,
                    "use_rag": use_rag,
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise BackendUnavailableError(
                "NexoraAI took too long to respond (the local AI model may still be loading). Please try again in a moment.",
                code="timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise BackendUnavailableError(
                "NexoraAI is currently unreachable. Please check that the backend and Ollama are running locally.",
                code="backend_unreachable",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()
