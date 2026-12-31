"""Add state_json column to conversations for reliable multi-turn task and confirmation memory.

Revision ID: 0004_conversation_state
Revises: 0003_versioning_security_jobs
Create Date: 2026-12-29
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_conversation_state"
down_revision: Union[str, None] = "0003_versioning_security_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    conv_cols = {c["name"] for c in inspector.get_columns("conversations")}
    if "state_json" not in conv_cols:
        op.add_column("conversations", sa.Column("state_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "state_json")
