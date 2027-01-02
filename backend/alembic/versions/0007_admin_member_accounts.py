"""Add profile fields and temporary-credential flags to users for admin-created accounts.

Additive, non-destructive migration preserving all existing users, organizations & data.

Revision ID: 0007_admin_member_accounts
Revises: 0006_chunked_upload_sessions
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_admin_member_accounts"
down_revision: Union[str, None] = "0006_chunked_upload_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_exists(insp: sa.Inspector, table: str, col: str) -> bool:
    return col in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "users" not in insp.get_table_names():
        return
    if not _col_exists(insp, "users", "display_name"):
        op.add_column("users", sa.Column("display_name", sa.String(100), nullable=True))
    if not _col_exists(insp, "users", "phone_number"):
        op.add_column("users", sa.Column("phone_number", sa.String(40), nullable=True))
    if not _col_exists(insp, "users", "must_change_password"):
        op.add_column(
            "users",
            sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if not _col_exists(insp, "users", "temp_password_expires_at"):
        op.add_column(
            "users",
            sa.Column("temp_password_expires_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for col in ("temp_password_expires_at", "must_change_password", "phone_number", "display_name"):
        if _col_exists(insp, "users", col):
            op.drop_column("users", col)
