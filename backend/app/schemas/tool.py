from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


IntentType = Literal[
    "general_chat",
    "rag",
    "version_compare",
    "weather",
    "calculator",
    "task",
    "datetime",
    "chat_history",
    "document_mgmt",
    "security_refusal",
    "model_identity",
    "clarification",
    "multi_tool",
]


class PlannedToolCall(BaseModel):
    """A single validated tool invocation inside a routing decision."""

    tool_name: Literal[
        "weather_lookup",
        "calculator",
        "task_management",
        "datetime_info",
        "document_retrieval",
        "chat_history",
        "document_management",
    ]
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


class RouteDecision(BaseModel):
    """Structured, validated output of the intent router."""

    intent: IntentType
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    router_source: Literal["deterministic", "llm_fallback", "default_fallback"] = "deterministic"
    tool_calls: list[PlannedToolCall] = Field(default_factory=list)
    requires_confirmation: bool = False
    confirmation_message: str | None = None
    reasoning: str = ""


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class ToolExecuteRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=100)
    arguments: dict[str, Any] = Field(default_factory=dict)
    conversation_id: str | None = None
    confirm_destructive: bool = False


class ToolLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str | None = None
    tool_name: str
    transport: str
    arguments_json: dict[str, Any] | None = None
    result_summary: str | None = None
    success: bool
    error_message: str | None = None
    duration_ms: float
    created_at: datetime
