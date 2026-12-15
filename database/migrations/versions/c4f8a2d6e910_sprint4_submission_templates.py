"""sprint4 submission template metadata and form fields

Revision ID: c4f8a2d6e910
Revises: 9c1f4a7b2e10
Create Date: 2026-12-15 21:20:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c4f8a2d6e910"
down_revision: Union[str, None] = "9c1f4a7b2e10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("submissions", sa.Column("template_version", sa.Text(), nullable=True))
    op.add_column("submissions", sa.Column("model_version", sa.Text(), nullable=True))
    op.add_column(
        "submissions",
        sa.Column("form_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("submissions", "form_fields")
    op.drop_column("submissions", "model_version")
    op.drop_column("submissions", "template_version")
