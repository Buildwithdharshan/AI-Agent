"""Organization-level document deduplication & multi-document member assignment.

Safe, additive, idempotent migration:
1. Upgrades `member_document_assignments` from single-doc unique `(organization_id, user_id)`
   to many-to-many unique `(organization_id, user_id, document_id)` so admins can assign
   multiple documents per member without creating a duplicate table.
   Adds index `ix_member_doc_assign_org_user_active` on `(organization_id, user_id, is_active)`.
2. Adds org-scoped partial unique indexes on `documents` for `(organization_id, sha256)` and
   `(organization_id, content_hash)` (ONLY where `organization_id IS NOT NULL` and
   `status != 'deleted'`), guaranteeing race-safe org-specific duplicate prevention while
   allowing different organizations to upload identical content independently.

Revision ID: 0012_org_dedup_multi_doc
Revises: 0011_intelligence_memory_org
Create Date: 2027-01-02
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012_org_dedup_multi_doc"
down_revision: Union[str, None] = "0011_intelligence_memory_org"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _constraint_names(insp: sa.Inspector, table: str) -> set[str]:
    return {c["name"] for c in insp.get_unique_constraints(table) if c.get("name")}


def _index_names(insp: sa.Inspector, table: str) -> set[str]:
    return {i["name"] for i in insp.get_indexes(table) if i.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Upgrade member_document_assignments to many-to-many
    if "member_document_assignments" in tables:
        uqs = _constraint_names(insp, "member_document_assignments")
        idxs = _index_names(insp, "member_document_assignments")
        if bind.dialect.name == "postgresql":
            if "uq_member_doc_assignment_org_user" in uqs:
                op.drop_constraint(
                    "uq_member_doc_assignment_org_user",
                    "member_document_assignments",
                    type_="unique",
                )
            if "uq_member_doc_assignment_org_user_doc" not in uqs:
                op.create_unique_constraint(
                    "uq_member_doc_assignment_org_user_doc",
                    "member_document_assignments",
                    ["organization_id", "user_id", "document_id"],
                )
        else:
            with op.batch_alter_table("member_document_assignments") as batch_op:
                if "uq_member_doc_assignment_org_user" in uqs:
                    batch_op.drop_constraint("uq_member_doc_assignment_org_user", type_="unique")
                if "uq_member_doc_assignment_org_user_doc" not in uqs:
                    batch_op.create_unique_constraint(
                        "uq_member_doc_assignment_org_user_doc",
                        ["organization_id", "user_id", "document_id"],
                    )
        if "ix_member_doc_assign_org_user_active" not in idxs:
            op.create_index(
                "ix_member_doc_assign_org_user_active",
                "member_document_assignments",
                ["organization_id", "user_id", "is_active"],
            )

    # 2. Org-scoped partial unique indexes on documents (never global uniqueness!)
    if "documents" in tables and bind.dialect.name == "postgresql":
        doc_idxs = _index_names(insp, "documents")
        if "uq_documents_org_sha256_active" not in doc_idxs:
            op.execute(
                sa.text(
                    "CREATE UNIQUE INDEX uq_documents_org_sha256_active "
                    "ON documents (organization_id, sha256) "
                    "WHERE organization_id IS NOT NULL AND sha256 IS NOT NULL AND status <> 'deleted'"
                )
            )
        if "uq_documents_org_content_hash_active" not in doc_idxs:
            op.execute(
                sa.text(
                    "CREATE UNIQUE INDEX uq_documents_org_content_hash_active "
                    "ON documents (organization_id, content_hash) "
                    "WHERE organization_id IS NOT NULL AND content_hash IS NOT NULL AND status <> 'deleted'"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "documents" in tables and bind.dialect.name == "postgresql":
        doc_idxs = _index_names(insp, "documents")
        if "uq_documents_org_content_hash_active" in doc_idxs:
            op.execute(sa.text("DROP INDEX IF EXISTS uq_documents_org_content_hash_active"))
        if "uq_documents_org_sha256_active" in doc_idxs:
            op.execute(sa.text("DROP INDEX IF EXISTS uq_documents_org_sha256_active"))

    if "member_document_assignments" in tables:
        idxs = _index_names(insp, "member_document_assignments")
        if "ix_member_doc_assign_org_user_active" in idxs:
            op.drop_index("ix_member_doc_assign_org_user_active", table_name="member_document_assignments")
        uqs = _constraint_names(insp, "member_document_assignments")
        if bind.dialect.name == "postgresql":
            if "uq_member_doc_assignment_org_user_doc" in uqs:
                op.drop_constraint(
                    "uq_member_doc_assignment_org_user_doc",
                    "member_document_assignments",
                    type_="unique",
                )
        else:
            with op.batch_alter_table("member_document_assignments") as batch_op:
                if "uq_member_doc_assignment_org_user_doc" in uqs:
                    batch_op.drop_constraint("uq_member_doc_assignment_org_user_doc", type_="unique")
