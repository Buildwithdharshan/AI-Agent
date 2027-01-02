"""Add persistent conversational memory tables and org/user profile columns.

Safe, additive, idempotent migration:
- Adds nullable profile columns to `users`: first_name, last_name, avatar_url
- Adds nullable profile columns to `organizations`: display_name, website, contact_number, address, logo_url
- Adds nullable `removed_at` column to `organization_members`
- Creates `user_memories`, `user_memory_versions`, `conversation_summaries`, `memory_embeddings`
  (works cleanly on PostgreSQL with or without pgvector, and on SQLite)

Revision ID: 0011_intelligence_memory_org
Revises: 0010_telegram_integration
Create Date: 2027-01-02
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011_intelligence_memory_org"
down_revision: Union[str, None] = "0010_telegram_integration"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(insp: sa.Inspector, table: str, column: str) -> bool:
    return any(col["name"] == column for col in insp.get_columns(table))


def _has_index(insp: sa.Inspector, table: str, index_name: str) -> bool:
    return any(idx.get("name") == index_name for idx in insp.get_indexes(table))


def _vector_column_type(bind) -> sa.types.TypeEngine:
    if bind.dialect.name == "postgresql":
        try:
            has_vec = bool(
                bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
            )
            if has_vec:
                from pgvector.sqlalchemy import Vector

                return Vector(384)
        except Exception:
            pass
    return sa.JSON()


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Extend `users` with editable profile fields (email stays untouched & read-only)
    if "users" in tables:
        for col_name, col_len in [("first_name", 100), ("last_name", 100), ("avatar_url", 500)]:
            if not _has_column(insp, "users", col_name):
                op.add_column("users", sa.Column(col_name, sa.String(length=col_len), nullable=True))

    # 2. Extend `organizations` with editable profile details
    if "organizations" in tables:
        for col_name, col_len in [
            ("display_name", 160),
            ("website", 300),
            ("contact_number", 40),
            ("address", 400),
            ("logo_url", 500),
        ]:
            if not _has_column(insp, "organizations", col_name):
                op.add_column("organizations", sa.Column(col_name, sa.String(length=col_len), nullable=True))

    # 3. Track soft-removal timestamp on `organization_members`
    if "organization_members" in tables:
        if not _has_column(insp, "organization_members", "removed_at"):
            op.add_column(
                "organization_members",
                sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
            )

    # 4. Persistent long-term personal memories
    if "user_memories" not in tables:
        op.create_table(
            "user_memories",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column(
                "user_id",
                sa.String(length=36),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "organization_id",
                sa.String(length=36),
                sa.ForeignKey("organizations.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("memory_type", sa.String(length=50), nullable=False, server_default="explicit"),
            sa.Column("memory_key", sa.String(length=120), nullable=False),
            sa.Column("memory_value", sa.Text(), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0.9"),
            sa.Column("importance", sa.Float(), nullable=False, server_default="0.7"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_confirmed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("source_message_id", sa.String(length=36), nullable=True),
            sa.Column("source_conversation_id", sa.String(length=36), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "organization_id", "memory_key", name="uq_user_memories_user_org_key"),
        )
        op.create_index("ix_user_memories_user_id", "user_memories", ["user_id"])
        op.create_index("ix_user_memories_organization_id", "user_memories", ["organization_id"])
        op.create_index("ix_user_memories_user_org_active", "user_memories", ["user_id", "organization_id", "is_active"])
        op.create_index("ix_user_memories_type", "user_memories", ["user_id", "organization_id", "memory_type"])

    # 5. Memory version history
    if "user_memory_versions" not in tables:
        op.create_table(
            "user_memory_versions",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column(
                "memory_id",
                sa.String(length=36),
                sa.ForeignKey("user_memories.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("user_id", sa.String(length=36), nullable=True),
            sa.Column("organization_id", sa.String(length=36), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("previous_value", sa.Text(), nullable=True),
            sa.Column("new_value", sa.Text(), nullable=False),
            sa.Column("change_reason", sa.String(length=80), nullable=False, server_default="update"),
            sa.Column("source_message_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_user_memory_versions_memory_id", "user_memory_versions", ["memory_id"])
        op.create_index("ix_user_memory_versions_user_id", "user_memory_versions", ["user_id"])
        op.create_index("ix_user_memory_versions_organization_id", "user_memory_versions", ["organization_id"])
        op.create_index("ix_user_memory_versions_mem", "user_memory_versions", ["memory_id", "version"])

    # 6. Short-term conversation summaries
    if "conversation_summaries" not in tables:
        op.create_table(
            "conversation_summaries",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column(
                "conversation_id",
                sa.String(length=36),
                sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                nullable=False,
                unique=True,
            ),
            sa.Column(
                "organization_id",
                sa.String(length=36),
                sa.ForeignKey("organizations.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "user_id",
                sa.String(length=36),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("summary_text", sa.Text(), nullable=False),
            sa.Column("summarized_message_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_message_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_conversation_summaries_conversation_id", "conversation_summaries", ["conversation_id"], unique=True)
        op.create_index("ix_conversation_summaries_organization_id", "conversation_summaries", ["organization_id"])
        op.create_index("ix_conversation_summaries_user_id", "conversation_summaries", ["user_id"])
        op.create_index("ix_conv_summaries_user_org", "conversation_summaries", ["user_id", "organization_id"])

    # 7. Semantic memory embeddings (reuses pgvector VECTOR(384) when available, else JSON)
    if "memory_embeddings" not in tables:
        vec_type = _vector_column_type(bind)
        op.create_table(
            "memory_embeddings",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column(
                "memory_id",
                sa.String(length=36),
                sa.ForeignKey("user_memories.id", ondelete="CASCADE"),
                nullable=False,
                unique=True,
            ),
            sa.Column("user_id", sa.String(length=36), nullable=True),
            sa.Column("organization_id", sa.String(length=36), nullable=True),
            sa.Column("model_name", sa.String(length=150), nullable=False),
            sa.Column("dimension", sa.Integer(), nullable=False, server_default="384"),
            sa.Column("vector", vec_type, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_memory_embeddings_memory_id", "memory_embeddings", ["memory_id"], unique=True)
        op.create_index("ix_memory_embeddings_user_id", "memory_embeddings", ["user_id"])
        op.create_index("ix_memory_embeddings_organization_id", "memory_embeddings", ["organization_id"])
        op.create_index("ix_memory_embeddings_user_org", "memory_embeddings", ["user_id", "organization_id"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    for tbl in ("memory_embeddings", "conversation_summaries", "user_memory_versions", "user_memories"):
        if tbl in tables:
            op.drop_table(tbl)

    if "organization_members" in tables and _has_column(insp, "organization_members", "removed_at"):
        op.drop_column("organization_members", "removed_at")

    if "organizations" in tables:
        for col_name in ("logo_url", "address", "contact_number", "website", "display_name"):
            if _has_column(insp, "organizations", col_name):
                op.drop_column("organizations", col_name)

    if "users" in tables:
        for col_name in ("avatar_url", "last_name", "first_name"):
            if _has_column(insp, "users", col_name):
                op.drop_column("users", col_name)
