"""Add PostgreSQL GIN full-text search index and composite tenant RAG indexes.

Safe, additive migration enabling true Sparse Keyword Search + Hybrid RRF Fusion
without modifying or deleting any existing document data.

Revision ID: 0009_hybrid_fts_index
Revises: 0008_doc_versions_org_id
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_hybrid_fts_index"
down_revision: Union[str, None] = "0008_doc_versions_org_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _index_exists(insp: sa.Inspector, table: str, name: str) -> bool:
    return name in {idx["name"] for idx in insp.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "document_chunks" in tables:
        if not _index_exists(insp, "document_chunks", "ix_document_chunks_org_doc_ver"):
            op.create_index(
                "ix_document_chunks_org_doc_ver",
                "document_chunks",
                ["organization_id", "document_id", "version_id"],
            )
        if bind.dialect.name == "postgresql":
            op.execute(
                sa.text(
                    "CREATE INDEX IF NOT EXISTS ix_document_chunks_fts ON document_chunks "
                    "USING GIN (to_tsvector('english', coalesce(content, '') || ' ' || coalesce(section_title, '')))"
                )
            )

    if "document_versions" in tables:
        if not _index_exists(insp, "document_versions", "ix_document_versions_org_hash"):
            op.create_index(
                "ix_document_versions_org_hash",
                "document_versions",
                ["organization_id", "file_hash"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP INDEX IF EXISTS ix_document_chunks_fts"))

    if "document_versions" in tables and _index_exists(insp, "document_versions", "ix_document_versions_org_hash"):
        op.drop_index("ix_document_versions_org_hash", table_name="document_versions")

    if "document_chunks" in tables and _index_exists(insp, "document_chunks", "ix_document_chunks_org_doc_ver"):
        op.drop_index("ix_document_chunks_org_doc_ver", table_name="document_chunks")
