"""Pydantic schemas for the Telegram <-> NexoraAI integration API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TelegramStatusResponse(BaseModel):
    enabled: bool
    configured: bool
    bridge_configured: bool
    bot_username: str
    bot_url: str
    auth_required: bool
    frontend_url: str | None = None


class TelegramLinkTokenResponse(BaseModel):
    code: str
    command: str
    expires_at: datetime
    bot_username: str
    bot_url: str


class TelegramLinkRequest(BaseModel):
    telegram_user_id: int = Field(..., gt=0)
    telegram_chat_id: int
    telegram_username: str | None = Field(default=None, max_length=100)
    code: str = Field(..., min_length=6, max_length=128)


class TelegramUnlinkRequest(BaseModel):
    telegram_user_id: int = Field(..., gt=0)


class TelegramResetRequest(BaseModel):
    telegram_user_id: int = Field(..., gt=0)
    telegram_chat_id: int


class TelegramMessageRequest(BaseModel):
    telegram_user_id: int = Field(..., gt=0)
    telegram_chat_id: int
    telegram_username: str | None = Field(default=None, max_length=100)
    telegram_message_id: int | None = Field(default=None, gt=0)
    message: str = Field(..., min_length=1, max_length=8000)
    use_rag: bool = True


class TelegramMessageResponse(BaseModel):
    duplicate: bool = False
    conversation_id: str | None = None
    message_id: str | None = None
    response: str
    intent: str | None = None
    model: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    linked: bool = False
    reset_occurred: bool = False


class TelegramBindingInfo(BaseModel):
    telegram_user_id: int
    linked: bool
    has_conversation: bool
    conversation_id: str | None = None
    organization_name: str | None = None
    user_display_name: str | None = None
