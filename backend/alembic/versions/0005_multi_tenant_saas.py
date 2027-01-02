"""Add multi-tenant SaaS schema (users, organizations, RBAC, assignments, audit_logs).

SAFE, ADDITIVE MIGRATION:
- Creates new tenant tables without dropping or altering existing data.
- Adds nullable, indexed organization_id / user_id columns to existing tables so
  legacy rows are preserved untouched without guessing ownership.

Revision ID: 0005_multi_tenant_saas
Revises: 0004_conversation_state
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_multi_tenant_saas"
down_revision: Union[str, None] = "0004_conversation_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(inspector: sa.Inspector, name: str) -> bool:
    return name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table: str, column: str) -> bool:
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not _table_exists(insp, "users"):
        op.create_table(
            "users",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("full_name", sa.String(150), nullable=False),
            sa.Column("password_hash", sa.String(512), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if not _table_exists(insp, "organizations"):
        op.create_table(
            "organizations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("slug", sa.String(180), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("created_by_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("settings_json", sa.JSON(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)
        op.create_index("ix_organizations_created_by_user_id", "organizations", ["created_by_user_id"])

    if not _table_exists(insp, "organization_members"):
        op.create_table(
            "organization_members",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role", sa.String(20), nullable=False, server_default="member"),
            sa.Column("permissions_json", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("invited_by_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "user_id", name="uq_org_member_user"),
        )
        op.create_index("ix_organization_members_organization_id", "organization_members", ["organization_id"])
        op.create_index("ix_organization_members_user_id", "organization_members", ["user_id"])
        op.create_index("ix_org_member_org_status", "organization_members", ["organization_id", "status"])

    if not _table_exists(insp, "organization_invitations"):
        op.create_table(
            "organization_invitations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("role", sa.String(20), nullable=False, server_default="member"),
            sa.Column("permissions_json", sa.JSON(), nullable=True),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("invited_by_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_organization_invitations_token_hash", "organization_invitations", ["token_hash"], unique=True)
        op.create_index("ix_org_invite_org_email", "organization_invitations", ["organization_id", "email"])

    if not _table_exists(insp, "auth_sessions"):
        op.create_table(
            "auth_sessions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("access_token_hash", sa.String(64), nullable=False),
            sa.Column("refresh_token_hash", sa.String(64), nullable=False),
            sa.Column("active_organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("user_agent", sa.String(255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_auth_sessions_access_token_hash", "auth_sessions", ["access_token_hash"], unique=True)
        op.create_index("ix_auth_sessions_refresh_token_hash", "auth_sessions", ["refresh_token_hash"], unique=True)
        op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    if not _table_exists(insp, "password_reset_tokens"):
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_password_reset_tokens_token_hash", "password_reset_tokens", ["token_hash"], unique=True)

    if not _table_exists(insp, "member_document_assignments"):
        op.create_table(
            "member_document_assignments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("assigned_by_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "user_id", name="uq_member_doc_assignment_org_user"),
        )
        op.create_index("ix_member_doc_assign_org_doc", "member_document_assignments", ["organization_id", "document_id"])

    if not _table_exists(insp, "audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
            sa.Column("actor_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("action", sa.String(80), nullable=False),
            sa.Column("resource_type", sa.String(50), nullable=True),
            sa.Column("resource_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="success"),
            sa.Column("details_json", sa.JSON(), nullable=True),
            sa.Column("ip_address", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_audit_logs_org_created", "audit_logs", ["organization_id", "created_at"])

    # Add nullable, indexed tenant columns to existing tables (no legacy data modified)
    tenant_additions = [
        ("documents", "organization_id", "organizations", "CASCADE"),
        ("documents", "uploaded_by_user_id", "users", "SET NULL"),
        ("document_chunks", "organization_id", "organizations", "CASCADE"),
        ("document_processing_jobs", "organization_id", "organizations", "CASCADE"),
        ("document_processing_jobs", "created_by_user_id", "users", "SET NULL"),
        ("conversations", "organization_id", "organizations", "CASCADE"),
        ("conversations", "user_id", "users", "SET NULL"),
        ("tasks", "organization_id", "organizations", "CASCADE"),
        ("tasks", "user_id", "users", "SET NULL"),
        ("security_events", "organization_id", "organizations", "CASCADE"),
        ("security_events", "user_id", "users", "SET NULL"),
        ("tool_execution_logs", "organization_id", "organizations", "CASCADE"),
        ("tool_execution_logs", "user_id", "users", "SET NULL"),
    ]
    for table, col, ref_table, ondelete in tenant_additions:
        if _table_exists(insp, table) and not _column_exists(insp, table, col):
            op.add_column(table, sa.Column(col, sa.String(36), nullable=True))
            op.create_index(f"ix_{table}_{col}", table, [col])
            if bind.dialect.name == "postgresql":
                op.create_foreign_key(
                    f"fk_{table}_{col}",
                    table,
                    ref_table,
                    [col],
                    ["id"],
                    ondelete=ondelete,
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for table, col in [
        ("tool_execution_logs", "user_id"),
        ("tool_execution_logs", "organization_id"),
        ("security_events", "user_id"),
        ("security_events", "organization_id"),
        ("tasks", "user_id"),
        ("tasks", "organization_id"),
        ("conversations", "user_id"),
        ("conversations", "organization_id"),
        ("document_processing_jobs", "created_by_user_id"),
        ("document_processing_jobs", "organization_id"),
        ("document_chunks", "organization_id"),
        ("documents", "uploaded_by_user_id"),
        ("documents", "organization_id"),
    ]:
        if _table_exists(insp, table) and _column_exists(insp, table, col):
            op.drop_column(table, col)
    for tbl in [
        "audit_logs",
        "member_document_assignments",
        "password_reset_tokens",
        "auth_sessions",
        "organization_invitations",
        "organization_members",
        "organizations",
        "users",
    ]:
        if _table_exists(insp, tbl):
            op.drop_table(tbl)
