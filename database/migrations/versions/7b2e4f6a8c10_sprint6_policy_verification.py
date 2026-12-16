"""sprint6 human policy verification records

Revision ID: 7b2e4f6a8c10
Revises: 5d7e9b1c3a20
Create Date: 2026-12-16 21:10:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "7b2e4f6a8c10"
down_revision: Union[str, None] = "5d7e9b1c3a20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "opportunities",
        sa.Column(
            "policy_verification",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("opportunities", "policy_verification")
