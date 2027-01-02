from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceReference(BaseModel):
    document_id: str
    filename: str
    version_id: str | None = None
    version_number: int = 1
    version_label: str = "V1"
    chunk_id: str
    chunk_index: int
    page_number: int | None = None
    section_title: str | None = None
    score: float
    match_label: str = "Moderate source match"
    reliability_note: str = ""
    excerpt: str
    snippet: str = ""


class ToolExecutionSummary(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    success: bool
    summary: str
    data: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: float = 0.0
    transport: str = "mcp"


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: str | None = None
    chat_type: Literal["general", "rag"] = "general"
    use_rag: bool = True
    document_ids: list[str] | None = None
    selected_document_id: str | None = None
    selected_version_id: str | None = None
    confirm_action: bool = False
    god_mode: bool = False
    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=120)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    chat_type: Literal["general", "rag"] = "general"
    document_ids: list[str] | None = None
    selected_document_id: str | None = None
    selected_version_id: str | None = None


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    document_ids: list[str] | None = None
    selected_document_id: str | None = None
    selected_version_id: str | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    intent: str | None = None
    model: str | None = None
    sources_json: list[dict[str, Any]] | None = None
    tools_json: list[dict[str, Any]] | None = None
    metadata_json: dict[str, Any] | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    chat_type: str = "general"
    document_ids_json: list[str] | None = None
    selected_document_id: str | None = None
    selected_version_id: str | None = None
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    last_message_preview: str | None = None


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = Field(default_factory=list)


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: str
    intent: str
    response: str
    model: str | None = None
    sources: list[SourceReference] = Field(default_factory=list)
    tool_results: list[ToolExecutionSummary] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class StreamEvent(BaseModel):
    """Consistent SSE event payload."""

    type: Literal["meta", "status", "tool_start", "tool_result", "sources", "token", "error", "done"]
    data: dict[str, Any] = Field(default_factory=dict)
