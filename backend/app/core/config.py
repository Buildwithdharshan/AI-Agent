from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Nexora AI"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database (PostgreSQL + pgvector)
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/assistant_db"

    # Ollama LLM
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:0.6b"
    ollama_timeout_seconds: float = 120.0
    ollama_temperature: float = Field(default=0.4, ge=0.0, le=2.0)
    ollama_num_ctx: int = Field(default=4096, ge=512, le=32768)
    ollama_enable_thinking: bool = False

    # Groq Cloud LLM (OpenAI-compatible Chat Completions API)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_timeout_seconds: float = Field(default=90.0, ge=5.0, le=300.0)
    groq_default_model: str = "openai/gpt-oss-120b"
    groq_transcription_model: str = "whisper-large-v3-turbo"
    groq_transcription_max_bytes: int = Field(default=25 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)

    # Embeddings
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimension: int = 384
    embedding_device: str = "cpu"

    # RAG pipeline (Hybrid Dense + Sparse + RRF + God Mode)
    rag_chunk_size: int = Field(default=900, ge=100, le=4000)
    rag_chunk_overlap: int = Field(default=150, ge=0, le=1000)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_similarity_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    rag_hybrid_enabled: bool = True
    rag_rrf_k: int = Field(default=60, ge=1, le=200)
    rag_dense_candidates: int = Field(default=20, ge=5, le=100)
    rag_sparse_candidates: int = Field(default=20, ge=5, le=100)
    rag_god_mode_top_k: int = Field(default=12, ge=4, le=30)
    rag_god_mode_candidates: int = Field(default=40, ge=10, le=120)
    rag_context_token_budget: int = Field(default=2200, ge=400, le=16000)
    rag_god_mode_token_budget: int = Field(default=4500, ge=800, le=24000)
    rag_near_duplicate_threshold: float = Field(default=0.75, ge=0.1, le=1.0)
    rag_min_quality_score: float = Field(default=0.45, ge=0.0, le=1.0)
    rag_embedding_cache_size: int = Field(default=256, ge=0, le=4096)
    max_upload_size_mb: int = Field(default=500, ge=1, le=2048)
    upload_chunk_size_mb: int = Field(default=5, ge=1, le=50)
    max_concurrent_uploads: int = Field(default=3, ge=1, le=10)
    upload_session_ttl_hours: int = Field(default=24, ge=1, le=168)
    max_decompressed_zip_mb: int = Field(default=1024, ge=50, le=4096)
    upload_dir: str = "uploads"

    # Security Guard & Multi-Tenant Authentication
    security_guard_enabled: bool = True
    security_log_events: bool = True
    auth_required: bool = True
    access_token_ttl_minutes: int = Field(default=60, ge=5, le=1440)
    refresh_token_ttl_days: int = Field(default=14, ge=1, le=90)
    password_reset_ttl_minutes: int = Field(default=30, ge=5, le=180)
    invitation_ttl_days: int = Field(default=7, ge=1, le=30)
    org_soft_delete_retention_days: int = Field(default=30, ge=1, le=365)
    expose_dev_tokens: bool = False  # Set true ONLY in local dev when SMTP email is not configured
    rate_limit_requests_per_minute: int = Field(default=120, ge=10, le=5000)

    # Orchestrator
    router_use_llm_fallback: bool = True
    router_max_tool_calls: int = Field(default=4, ge=1, le=10)
    router_history_limit: int = Field(default=10, ge=0, le=50)

    # MCP
    mcp_transport: Literal["stdio", "inprocess"] = "stdio"
    mcp_timeout_seconds: float = Field(default=30.0, ge=5.0, le=180.0)

    # Weather (Open-Meteo)
    open_meteo_geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    open_meteo_forecast_url: str = "https://api.open-meteo.com/v1/forecast"
    weather_timeout_seconds: float = Field(default=20.0, ge=3.0, le=60.0)
    default_city: str = "Chennai"

    # OCR (Tesseract + OpenCV + PyMuPDF)
    tesseract_cmd: str | None = None
    ocr_min_text_chars_per_page: int = Field(default=30, ge=0, le=500)
    ocr_dpi: int = Field(default=200, ge=72, le=400)
    ocr_language: str = "eng"

    # Timezone
    default_timezone: str = "Asia/Kolkata"

    # Telegram Bot Integration (@NexoraOneaibot)
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_bot_username: str = "NexoraOneaibot"
    telegram_bridge_secret: str = ""
    nexoraai_api_base_url: str = "http://127.0.0.1:8000"
    nexoraai_frontend_url: str = ""
    telegram_api_timeout_seconds: float = Field(default=130.0, ge=5.0, le=300.0)
    telegram_max_message_length: int = Field(default=4000, ge=100, le=8000)
    telegram_rate_limit_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    telegram_link_token_ttl_minutes: int = Field(default=10, ge=1, le=60)

    @field_validator("rag_chunk_overlap")
    @classmethod
    def validate_overlap(cls, value: int, info) -> int:
        chunk_size = info.data.get("rag_chunk_size", 800)
        if value >= chunk_size:
            raise ValueError("RAG_CHUNK_OVERLAP must be strictly smaller than RAG_CHUNK_SIZE.")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()