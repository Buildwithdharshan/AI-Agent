"""Add organization_id column to document_versions and backfill from documents.

Safe, additive migration fixing the schema mismatch between DocumentVersion ORM
and PostgreSQL (where document_versions.organization_id was omitted in 0005).

Revision ID: 0008_doc_versions_org_id
Revises: 0007_admin_member_accounts
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_doc_versions_org_id"
down_revision: Union[str, None] = "0007_admin_member_accounts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_exists(insp: sa.Inspector, table: str, col: str) -> bool:
    return col in {c["name"] for c in insp.get_columns(table)}


def _index_exists(insp: sa.Inspector, table: str, index_name: str) -> bool:
    return index_name in {idx["name"] for idx in insp.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "document_versions" not in insp.get_table_names():
        return

    if not _col_exists(insp, "document_versions", "organization_id"):
        op.add_column("document_versions", sa.Column("organization_id", sa.String(36), nullable=True))

    if not _index_exists(insp, "document_versions", "ix_document_versions_organization_id"):
        op.create_index(
            "ix_document_versions_organization_id",
            "document_versions",
            ["organization_id"],
        )

    if bind.dialect.name == "postgresql":
        fk_names = {fk["name"] for fk in insp.get_foreign_keys("document_versions")}
        if "fk_document_versions_organization_id" not in fk_names:
            op.create_foreign_key(
                "fk_document_versions_organization_id",
                "document_versions",
                "organizations",
                ["organization_id"],
                ["id"],
                ondelete="CASCADE",
            )

    # Backfill existing versions with their parent document's organization_id
    op.execute(
        sa.text(
            "UPDATE document_versions SET organization_id = ("
            "  SELECT d.organization_id FROM documents d WHERE d.id = document_versions.document_id"
            ") WHERE organization_id IS NULL"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "document_versions" not in insp.get_table_names():
        return
    if _col_exists(insp, "document_versions", "organization_id"):
        op.drop_column("document_versions", "organization_id")
