"""Add upload_sessions table for resumable chunked large-document transfers.

Revision ID: 0006_chunked_upload_sessions
Revises: 0005_multi_tenant_saas
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_chunked_upload_sessions"
down_revision: Union[str, None] = "0005_multi_tenant_saas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "upload_sessions" in insp.get_table_names():
        return
    op.create_table(
        "upload_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(20), nullable=False),
        sa.Column("mime_type", sa.String(150), nullable=True),
        sa.Column("expected_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("chunk_size_bytes", sa.Integer(), nullable=False),
        sa.Column("total_chunks", sa.Integer(), nullable=False),
        sa.Column("uploaded_chunks_json", sa.JSON(), nullable=True),
        sa.Column("bytes_uploaded", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("file_sha256", sa.String(64), nullable=True),
        sa.Column("assembled_sha256", sa.String(64), nullable=True),
        sa.Column("assembled_file_path", sa.String(500), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="initialized"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("upload_mode", sa.String(30), nullable=False, server_default="auto"),
        sa.Column("target_document_id", sa.String(36), nullable=True),
        sa.Column("use_ocr", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("document_processing_jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_upload_sessions_organization_id", "upload_sessions", ["organization_id"])
    op.create_index("ix_upload_sessions_user_id", "upload_sessions", ["user_id"])
    op.create_index("ix_upload_sessions_status", "upload_sessions", ["status"])
    op.create_index("ix_upload_sessions_org_status", "upload_sessions", ["organization_id", "status"])
    op.create_index("ix_upload_sessions_expires_status", "upload_sessions", ["expires_at", "status"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "upload_sessions" in insp.get_table_names():
        op.drop_table("upload_sessions")
