"""ORM model for tenant-isolated, resumable chunked file upload sessions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class UploadSession(Base, TimestampMixin):
    """Tracks binary network upload parts separately from logical RAG documents.

    Never exposes internal temp paths to clients. Only after ALL parts are verified,
    assembled, checksummed, and validated does the file enter RAG ingestion as ONE
    logical Document record.
    """

    __tablename__ = "upload_sessions"
    __table_args__ = (
        Index("ix_upload_sessions_org_status", "organization_id", "status"),
        Index("ix_upload_sessions_expires_status", "expires_at", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(150), nullable=True)
    expected_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_chunks_json: Mapped[dict[str, dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    bytes_uploaded: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assembled_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assembled_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="initialized", index=True)
    # initialized | uploading | assembling | verifying | completed | failed | cancelled | expired
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload_mode: Mapped[str] = mapped_column(String(30), nullable=False, default="auto")
    target_document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    use_ocr: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    document_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("document_processing_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
