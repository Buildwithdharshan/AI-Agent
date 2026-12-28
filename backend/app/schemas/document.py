from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat import SourceReference


class DocumentChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chunk_index: int
    content: str
    token_estimate: int
    page_number: int | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    file_type: str
    file_size_bytes: int
    status: str
    chunk_count: int
    character_count: int
    processing_method: str | None = "text"
    ocr_pages: int = 0
    total_pages: int = 0
    processing_steps_json: list[dict[str, Any]] | None = None
    metadata_json: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class DocumentUploadResponse(BaseModel):
    document: DocumentOut
    embedding_model: str
    embedding_dimension: int
    duplicate: bool = False
    ocr_available: bool = False
    message: str


class RagQueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    document_ids: list[str] | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class RagQueryResponse(BaseModel):
    question: str
    answer: str
    found_relevant_context: bool
    sources: list[SourceReference] = Field(default_factory=list)
    model: str | None = None
    retrieval_backend: str = "pgvector"
