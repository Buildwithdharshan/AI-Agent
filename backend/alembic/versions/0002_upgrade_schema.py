"""Add chat_type/document_ids for RAG history, OCR metadata on documents, and estimated_minutes on tasks.

Revision ID: 0002_upgrade_schema
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_upgrade_schema"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    conv_cols = {c["name"] for c in inspector.get_columns("conversations")}
    if "chat_type" not in conv_cols:
        op.add_column(
            "conversations",
            sa.Column("chat_type", sa.String(length=20), nullable=False, server_default="general"),
        )
        op.create_index("ix_conversations_chat_type", "conversations", ["chat_type"])
    if "document_ids_json" not in conv_cols:
        op.add_column("conversations", sa.Column("document_ids_json", sa.JSON(), nullable=True))

    task_cols = {c["name"] for c in inspector.get_columns("tasks")}
    if "estimated_minutes" not in task_cols:
        op.add_column("tasks", sa.Column("estimated_minutes", sa.Integer(), nullable=True))

    doc_cols = {c["name"] for c in inspector.get_columns("documents")}
    if "processing_method" not in doc_cols:
        op.add_column(
            "documents",
            sa.Column("processing_method", sa.String(length=30), nullable=True, server_default="text"),
        )
    if "ocr_pages" not in doc_cols:
        op.add_column("documents", sa.Column("ocr_pages", sa.Integer(), nullable=False, server_default="0"))
    if "total_pages" not in doc_cols:
        op.add_column("documents", sa.Column("total_pages", sa.Integer(), nullable=False, server_default="0"))
    if "processing_steps_json" not in doc_cols:
        op.add_column("documents", sa.Column("processing_steps_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "processing_steps_json")
    op.drop_column("documents", "total_pages")
    op.drop_column("documents", "ocr_pages")
    op.drop_column("documents", "processing_method")
    op.drop_column("tasks", "estimated_minutes")
    op.drop_index("ix_conversations_chat_type", table_name="conversations")
    op.drop_column("conversations", "document_ids_json")
    op.drop_column("conversations", "chat_type")
