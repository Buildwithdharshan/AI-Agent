"""Add hierarchical organization linkage, ownership, and archive/soft-delete lifecycle fields.

Safe, additive, idempotent migration:
- Adds `owner_user_id`, `parent_organization_id`, `lifecycle_status`,
  `archived_at`, `archived_by_user_id`, `deleted_at`, and `purge_after_at`
  to `organizations`.
- Backfills `owner_user_id = created_by_user_id` and `lifecycle_status` from `is_active`.
- Adds RESTRICT foreign key on `parent_organization_id -> organizations.id` so active
  or archived child organizations cannot be orphaned or silently cascade-deleted.

Revision ID: 0013_org_hierarchy_lifecycle
Revises: 0012_org_dedup_multi_doc
Create Date: 2027-01-02
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_org_hierarchy_lifecycle"
down_revision: Union[str, None] = "0012_org_dedup_multi_doc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_names(insp: sa.Inspector, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def _index_names(insp: sa.Inspector, table: str) -> set[str]:
    return {i["name"] for i in insp.get_indexes(table) if i.get("name")}


def _fk_names(insp: sa.Inspector, table: str) -> set[str]:
    return {fk["name"] for fk in insp.get_foreign_keys(table) if fk.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "organizations" not in set(insp.get_table_names()):
        return

    cols = _column_names(insp, "organizations")
    if "owner_user_id" not in cols:
        op.add_column("organizations", sa.Column("owner_user_id", sa.String(length=36), nullable=True))
    if "parent_organization_id" not in cols:
        op.add_column("organizations", sa.Column("parent_organization_id", sa.String(length=36), nullable=True))
    if "lifecycle_status" not in cols:
        op.add_column(
            "organizations",
            sa.Column("lifecycle_status", sa.String(length=20), nullable=False, server_default="active"),
        )
    if "archived_at" not in cols:
        op.add_column("organizations", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    if "archived_by_user_id" not in cols:
        op.add_column("organizations", sa.Column("archived_by_user_id", sa.String(length=36), nullable=True))
    if "deleted_at" not in cols:
        op.add_column("organizations", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    if "purge_after_at" not in cols:
        op.add_column("organizations", sa.Column("purge_after_at", sa.DateTime(timezone=True), nullable=True))

    # Backfill existing rows safely
    op.execute(
        sa.text(
            "UPDATE organizations SET owner_user_id = created_by_user_id "
            "WHERE owner_user_id IS NULL AND created_by_user_id IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE organizations SET lifecycle_status = CASE WHEN is_active THEN 'active' ELSE 'archived' END "
            "WHERE lifecycle_status IS NULL OR lifecycle_status = ''"
        )
    )

    insp = sa.inspect(bind)
    idxs = _index_names(insp, "organizations")
    if "ix_organizations_owner_user_id" not in idxs:
        op.create_index("ix_organizations_owner_user_id", "organizations", ["owner_user_id"])
    if "ix_organizations_parent_organization_id" not in idxs:
        op.create_index("ix_organizations_parent_organization_id", "organizations", ["parent_organization_id"])
    if "ix_organizations_lifecycle_status" not in idxs:
        op.create_index("ix_organizations_lifecycle_status", "organizations", ["lifecycle_status"])

    if bind.dialect.name == "postgresql":
        fks = _fk_names(insp, "organizations")
        if "fk_organizations_owner_user_id" not in fks:
            op.create_foreign_key(
                "fk_organizations_owner_user_id",
                "organizations",
                "users",
                ["owner_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "fk_organizations_parent_org_id" not in fks:
            op.create_foreign_key(
                "fk_organizations_parent_org_id",
                "organizations",
                "organizations",
                ["parent_organization_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "fk_organizations_archived_by_user_id" not in fks:
            op.create_foreign_key(
                "fk_organizations_archived_by_user_id",
                "organizations",
                "users",
                ["archived_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "organizations" not in set(insp.get_table_names()):
        return

    if bind.dialect.name == "postgresql":
        fks = _fk_names(insp, "organizations")
        for fk_name in (
            "fk_organizations_archived_by_user_id",
            "fk_organizations_parent_org_id",
            "fk_organizations_owner_user_id",
        ):
            if fk_name in fks:
                op.drop_constraint(fk_name, "organizations", type_="foreignkey")

    idxs = _index_names(insp, "organizations")
    for idx_name in (
        "ix_organizations_lifecycle_status",
        "ix_organizations_parent_organization_id",
        "ix_organizations_owner_user_id",
    ):
        if idx_name in idxs:
            op.drop_index(idx_name, table_name="organizations")

    cols = _column_names(insp, "organizations")
    with op.batch_alter_table("organizations") as batch_op:
        for col in (
            "purge_after_at",
            "deleted_at",
            "archived_by_user_id",
            "archived_at",
            "lifecycle_status",
            "parent_organization_id",
            "owner_user_id",
        ):
            if col in cols:
                batch_op.drop_column(col)
