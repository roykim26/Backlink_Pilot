"""workflow scheduler executions

Revision ID: b1c2d3e4f5a6
Revises: 8d4e6f8a0b12
Create Date: 2026-12-16 21:40:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, None] = "8d4e6f8a0b12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "workflow_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), server_default=sa.text("'scheduled'"), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'running'"), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("triggered_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("workflow_id IN ('wf01', 'wf02', 'wf03', 'wf04', 'wf05', 'wf06')", name="ck_workflow_executions_workflow_id"),
        sa.CheckConstraint("trigger IN ('scheduled', 'manual')", name="ck_workflow_executions_trigger"),
        sa.CheckConstraint("status IN ('running', 'success', 'failed')", name="ck_workflow_executions_status"),
        sa.ForeignKeyConstraint(["triggered_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_workflow_executions_idempotency_key"),
    )
    op.create_index("ix_workflow_executions_workflow_started", "workflow_executions", ["workflow_id", "started_at"])
    op.create_index("ix_workflow_executions_status_started", "workflow_executions", ["status", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_workflow_executions_status_started", table_name="workflow_executions")
    op.drop_index("ix_workflow_executions_workflow_started", table_name="workflow_executions")
    op.drop_table("workflow_executions")
