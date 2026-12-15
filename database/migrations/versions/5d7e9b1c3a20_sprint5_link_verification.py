"""sprint5 link verification: referring_page_url index and append-only link_checks

Revision ID: 5d7e9b1c3a20
Revises: c4f8a2d6e910
Create Date: 2026-12-15 22:30:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "5d7e9b1c3a20"
down_revision: Union[str, None] = "c4f8a2d6e910"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LINK_CHECKS_IMMUTABLE_SQL = """
CREATE OR REPLACE FUNCTION link_checks_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'link_checks is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_link_checks_immutable ON link_checks;
CREATE TRIGGER trg_link_checks_immutable
    BEFORE UPDATE OR DELETE ON link_checks
    FOR EACH ROW EXECUTE FUNCTION link_checks_immutable();
"""


def upgrade() -> None:
    op.create_index("ix_backlinks_referring_page_url", "backlinks", ["referring_page_url"], unique=False)
    op.execute(LINK_CHECKS_IMMUTABLE_SQL)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_link_checks_immutable ON link_checks")
    op.execute("DROP FUNCTION IF EXISTS link_checks_immutable()")
    op.drop_index("ix_backlinks_referring_page_url", table_name="backlinks")
