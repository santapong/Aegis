"""Add agent_conversations, agent_messages, and money_views default unique index.

Revision ID: c20261214001
Revises: c20261209001
Create Date: 2026-12-14 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c20261214001"
down_revision: Union[str, Sequence[str], None] = "c20261209001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _supports_default_index() -> bool:
    # Without a partial predicate, a unique user_id would ban a second view
    # of any kind. Other dialects retain the application-level default rule.
    return op.get_context().dialect.name in {"sqlite", "postgresql"}


def upgrade() -> None:
    # Reject duplicate defaults before creating tables on nontransactional DDL.
    if _supports_default_index():
        op.create_index(
            "uq_money_views_user_default",
            "money_views",
            ["user_id"],
            unique=True,
            sqlite_where=sa.text("is_default = 1"),
            postgresql_where=sa.text("is_default IS TRUE"),
        )

    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("active_view_slug", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_conversations_user_id",
        "agent_conversations",
        ["user_id"],
    )

    op.create_table(
        "agent_messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("tool_traces_json", sa.JSON(), nullable=True),
        sa.Column("proposed_actions_json", sa.JSON(), nullable=True),
        sa.Column("warnings_json", sa.JSON(), nullable=True),
        sa.Column("applied_actions_json", sa.JSON(), nullable=True),
        sa.Column("dismissed_action_ids_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["agent_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_messages_conversation_id",
        "agent_messages",
        ["conversation_id"],
    )
    op.create_index(
        "ix_agent_messages_user_id",
        "agent_messages",
        ["user_id"],
    )


def downgrade() -> None:
    if _supports_default_index():
        op.drop_index("uq_money_views_user_default", table_name="money_views")

    op.drop_index("ix_agent_messages_user_id", table_name="agent_messages")
    op.drop_index("ix_agent_messages_conversation_id", table_name="agent_messages")
    op.drop_table("agent_messages")

    op.drop_index("ix_agent_conversations_user_id", table_name="agent_conversations")
    op.drop_table("agent_conversations")
