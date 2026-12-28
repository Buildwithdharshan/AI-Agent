from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class OllamaHealth(BaseModel):
    reachable: bool
    base_url: str
    configured_model: str
    model_available: bool
    available_models: list[str] = Field(default_factory=list)
    error: str | None = None


class DatabaseHealth(BaseModel):
    connected: bool
    dialect: str | None = None
    server_version: str | None = None
    pgvector_installed: bool = False
    pgvector_available: bool = False
    error: str | None = None


class HealthResponse(BaseModel):
    status: str
    app_name: str
    database: DatabaseHealth
    ollama: OllamaHealth
    embedding_model: str
    mcp_transport: str


class SettingsSummary(BaseModel):
    app_name: str
    ollama_base_url: str
    ollama_model: str
    ollama_enable_thinking: bool
    ollama_temperature: float
    ollama_num_ctx: int
    embedding_model: str
    embedding_dimension: int
    rag_chunk_size: int
    rag_chunk_overlap: int
    rag_top_k: int
    rag_similarity_threshold: float
    max_upload_size_mb: int
    mcp_transport: str
    default_timezone: str
    router_use_llm_fallback: bool
    features: dict[str, Any] = Field(default_factory=dict)
