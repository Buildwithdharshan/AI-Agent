"""Add Telegram conversation mapping and one-time link token tables.

Safe, additive migration enabling persistent Telegram <-> NexoraAI conversation
isolation, duplicate message prevention, and passwordless account linking.

Revision ID: 0010_telegram_integration
Revises: 0009_hybrid_fts_index
Create Date: 2026-12-31
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_telegram_integration"
down_revision: Union[str, None] = "0009_hybrid_fts_index"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "telegram_conversations" not in tables:
        op.create_table(
            "telegram_conversations",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
            sa.Column("telegram_chat_id", sa.BigInteger(), nullable=False),
            sa.Column("telegram_username", sa.String(length=100), nullable=True),
            sa.Column(
                "conversation_id",
                sa.String(length=36),
                sa.ForeignKey("conversations.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "organization_id",
                sa.String(length=36),
                sa.ForeignKey("organizations.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "nexora_user_id",
                sa.String(length=36),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("last_message_id", sa.BigInteger(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("telegram_user_id", name="uq_telegram_conversations_tg_user_id"),
        )
        op.create_index("ix_telegram_conversations_telegram_user_id", "telegram_conversations", ["telegram_user_id"], unique=True)
        op.create_index("ix_telegram_conversations_telegram_chat_id", "telegram_conversations", ["telegram_chat_id"])
        op.create_index("ix_telegram_conversations_conversation_id", "telegram_conversations", ["conversation_id"])
        op.create_index("ix_telegram_conversations_organization_id", "telegram_conversations", ["organization_id"])
        op.create_index("ix_telegram_conversations_nexora_user_id", "telegram_conversations", ["nexora_user_id"])
        op.create_index("ix_telegram_conv_org_user", "telegram_conversations", ["organization_id", "nexora_user_id"])

    if "telegram_link_tokens" not in tables:
        op.create_table(
            "telegram_link_tokens",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column(
                "user_id",
                sa.String(length=36),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "organization_id",
                sa.String(length=36),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("token_hash", name="uq_telegram_link_tokens_hash"),
        )
        op.create_index("ix_telegram_link_tokens_token_hash", "telegram_link_tokens", ["token_hash"], unique=True)
        op.create_index("ix_telegram_link_tokens_user_id", "telegram_link_tokens", ["user_id"])
        op.create_index("ix_telegram_link_tokens_organization_id", "telegram_link_tokens", ["organization_id"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "telegram_link_tokens" in tables:
        op.drop_table("telegram_link_tokens")
    if "telegram_conversations" in tables:
        op.drop_table("telegram_conversations")
