from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.tool import ToolSpec

MCP_PROTOCOL_VERSION = "2024-11-05"


class WeatherToolArgs(BaseModel):
    city: str = Field(..., min_length=2, max_length=120)
    forecast_days: int = Field(default=5, ge=1, le=7)


class CalculatorToolArgs(BaseModel):
    expression: str = Field(..., min_length=1, max_length=300)


class TaskToolArgs(BaseModel):
    action: Literal[
        "list",
        "today",
        "overdue",
        "recommend_first",
        "weekly_summary",
        "create",
        "complete",
        "update",
        "delete",
    ]
    task_id: str | None = None
    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    priority: Literal["critical", "low", "medium", "high"] | None = None
    status: Literal["pending", "in_progress", "completed", "cancelled", "overdue"] | None = None
    due_date: str | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=10080)
    query: str | None = None
    confirm_destructive: bool = False


class DateTimeToolArgs(BaseModel):
    timezone: str | None = Field(default=None, max_length=100)


class DocumentRetrievalArgs(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    document_ids: list[str] | None = None
    version_id: str | None = None
    version_number: int | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class ChatHistoryToolArgs(BaseModel):
    action: Literal["rename_previous", "list", "search"]
    new_title: str | None = Field(default=None, max_length=200)
    query: str | None = Field(default=None, max_length=200)
    chat_type: Literal["general", "rag"] | None = None


class DocumentMgmtToolArgs(BaseModel):
    action: Literal["list"] = "list"


TOOL_ARG_MODELS: dict[str, type[BaseModel]] = {
    "weather_lookup": WeatherToolArgs,
    "calculator": CalculatorToolArgs,
    "task_management": TaskToolArgs,
    "datetime_info": DateTimeToolArgs,
    "document_retrieval": DocumentRetrievalArgs,
    "chat_history": ChatHistoryToolArgs,
    "document_management": DocumentMgmtToolArgs,
}


def get_tool_specs() -> list[ToolSpec]:
    """Return modular MCP tool specifications (JSON Schema) for discovery."""
    return [
        ToolSpec(
            name="weather_lookup",
            description="Look up current weather and multi-day forecast for a city using Open-Meteo.",
            input_schema=WeatherToolArgs.model_json_schema(),
        ),
        ToolSpec(
            name="calculator",
            description="Safely evaluate arithmetic and scientific math expressions without eval.",
            input_schema=CalculatorToolArgs.model_json_schema(),
        ),
        ToolSpec(
            name="task_management",
            description="Create, list, update, complete, or delete personal tasks stored in PostgreSQL.",
            input_schema=TaskToolArgs.model_json_schema(),
        ),
        ToolSpec(
            name="datetime_info",
            description="Return current local or timezone-specific date, time, and day of week.",
            input_schema=DateTimeToolArgs.model_json_schema(),
        ),
        ToolSpec(
            name="document_retrieval",
            description="Retrieve semantically similar chunks from uploaded documents via pgvector.",
            input_schema=DocumentRetrievalArgs.model_json_schema(),
        ),
        ToolSpec(
            name="chat_history",
            description="List, search, or rename previous General and RAG conversations.",
            input_schema=ChatHistoryToolArgs.model_json_schema(),
        ),
        ToolSpec(
            name="document_management",
            description="List uploaded documents and their OCR/indexing metadata.",
            input_schema=DocumentMgmtToolArgs.model_json_schema(),
        ),
    ]


def validate_tool_args(tool_name: str, arguments: dict[str, Any]) -> BaseModel:
    model_cls = TOOL_ARG_MODELS.get(tool_name)
    if model_cls is None:
        raise ValueError(f"Unknown MCP tool: '{tool_name}'.")
    return model_cls.model_validate(arguments)
