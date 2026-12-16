"""login rate limits by ip, ip+account, and account

Revision ID: 8d4e6f8a0b12
Revises: 7b2e4f6a8c10
Create Date: 2026-12-16 21:30:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "8d4e6f8a0b12"
down_revision: Union[str, None] = "7b2e4f6a8c10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "login_rate_limits",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("scope IN ('ip', 'ip_account', 'account')", name="ck_login_rate_limits_scope"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "subject", name="uq_login_rate_limits_scope_subject"),
    )
    op.create_index("ix_login_rate_limits_locked_until", "login_rate_limits", ["locked_until"])
    op.create_index("ix_login_rate_limits_updated_at", "login_rate_limits", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_login_rate_limits_updated_at", table_name="login_rate_limits")
    op.drop_index("ix_login_rate_limits_locked_until", table_name="login_rate_limits")
    op.drop_table("login_rate_limits")
