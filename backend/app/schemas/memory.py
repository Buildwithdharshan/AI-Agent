"""Pydantic schemas for persistent conversational memory API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryType = Literal[
    "identity",
    "profession",
    "technical_background",
    "learning_goal",
    "project",
    "communication_preference",
    "technical_preference",
    "instruction",
    "correction",
    "explicit",
]


class MemoryCandidate(BaseModel):
    """Structured memory candidate validated before persistence."""

    memory_type: str = Field(..., min_length=2, max_length=50)
    memory_key: str = Field(..., min_length=2, max_length=120)
    memory_value: str = Field(..., min_length=1, max_length=1000)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    importance: float = Field(default=0.7, ge=0.0, le=1.0)
    is_correction: bool = False
    is_confirmed: bool = True
    source_message_id: str | None = None
    source_conversation_id: str | None = None


class MemoryCreate(BaseModel):
    memory_type: MemoryType = "explicit"
    memory_key: str = Field(..., min_length=2, max_length=120)
    memory_value: str = Field(..., min_length=1, max_length=1000)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    importance: float = Field(default=0.8, ge=0.0, le=1.0)


class MemoryUpdate(BaseModel):
    memory_type: MemoryType | None = None
    memory_value: str = Field(..., min_length=1, max_length=1000)
    importance: float | None = Field(default=None, ge=0.0, le=1.0)


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str | None = None
    organization_id: str | None = None
    memory_type: str
    memory_key: str
    memory_value: str
    confidence: float
    importance: float
    version: int
    is_confirmed: bool
    is_active: bool
    source_message_id: str | None = None
    source_conversation_id: str | None = None
    created_at: datetime
    updated_at: datetime


class MemoryVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    memory_id: str
    version: int
    previous_value: str | None = None
    new_value: str
    change_reason: str
    source_message_id: str | None = None
    created_at: datetime


class MemorySummaryResponse(BaseModel):
    total: int
    by_type: dict[str, int] = Field(default_factory=dict)
    memories: list[MemoryOut] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
