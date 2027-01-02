"""Persistent conversational memory ORM models for Nexora AI.

Provides three memory layers stored in PostgreSQL (with SQLite test compatibility):
1. ConversationSummary : Compressed short-term context for longer conversations.
2. UserMemory          : Deduplicated long-term personal facts & preferences per (user, org).
   UserMemoryVersion   : Immutable version history when facts are corrected or updated.
3. MemoryEmbedding     : Semantic vector index reusing EmbeddingVector (pgvector or JSON fallback).

Strict privacy invariant:
- Every query MUST filter by authenticated (user_id, organization_id).
- Organization removal NEVER deletes UserMemory rows; access is revoked via membership status.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.document import EMBEDDING_DIM, EmbeddingVector


def _uuid_str() -> str:
    return str(uuid.uuid4())


class UserMemory(Base, TimestampMixin):
    __tablename__ = "user_memories"
    __table_args__ = (
        UniqueConstraint("user_id", "organization_id", "memory_key", name="uq_user_memories_user_org_key"),
        Index("ix_user_memories_user_org_active", "user_id", "organization_id", "is_active"),
        Index("ix_user_memories_type", "user_id", "organization_id", "memory_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    memory_type: Mapped[str] = mapped_column(String(50), nullable=False, default="explicit")
    memory_key: Mapped[str] = mapped_column(String(120), nullable=False)
    memory_value: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.9)
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    embedding: Mapped["MemoryEmbedding | None"] = relationship(
        "MemoryEmbedding",
        back_populates="memory",
        uselist=False,
        cascade="all, delete-orphan",
    )
    versions: Mapped[list["UserMemoryVersion"]] = relationship(
        "UserMemoryVersion",
        back_populates="memory",
        cascade="all, delete-orphan",
        order_by="UserMemoryVersion.version",
    )


class UserMemoryVersion(Base, TimestampMixin):
    __tablename__ = "user_memory_versions"
    __table_args__ = (
        Index("ix_user_memory_versions_mem", "memory_id", "version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    memory_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_memories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    previous_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str] = mapped_column(Text, nullable=False)
    change_reason: Mapped[str] = mapped_column(String(80), nullable=False, default="update")
    source_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    memory: Mapped["UserMemory"] = relationship("UserMemory", back_populates="versions")


class ConversationSummary(Base, TimestampMixin):
    __tablename__ = "conversation_summaries"
    __table_args__ = (
        Index("ix_conv_summaries_user_org", "user_id", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    summarized_message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class MemoryEmbedding(Base, TimestampMixin):
    __tablename__ = "memory_embeddings"
    __table_args__ = (
        Index("ix_memory_embeddings_user_org", "user_id", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    memory_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_memories.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    model_name: Mapped[str] = mapped_column(String(150), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False, default=EMBEDDING_DIM)
    vector: Mapped[list[float]] = mapped_column(EmbeddingVector(EMBEDDING_DIM), nullable=False)

    memory: Mapped["UserMemory"] = relationship("UserMemory", back_populates="embedding")
