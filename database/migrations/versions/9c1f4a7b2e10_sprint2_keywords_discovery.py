"""sprint2 keywords metadata and initial seeds

Revision ID: 9c1f4a7b2e10
Revises: afcdd1e4197b
Create Date: 2026-12-15 20:30:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "9c1f4a7b2e10"
down_revision: Union[str, None] = "afcdd1e4197b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 规格 5.2 初始关键词：9 条日语 + 6 条英语（category 为运营分类，run_frequency=daily）
SEED_KEYWORDS = [
    ("資格情報 サイト リンク集", "ja", "JP", "link_directory", 100),
    ("資格試験 おすすめサイト", "ja", "JP", "exam_resources", 90),
    ("資格取得 役立つサイト", "ja", "JP", "career_resources", 80),
    ("教育関連 リンク集", "ja", "JP", "link_directory", 70),
    ("就職 資格情報 サイト", "ja", "JP", "career_resources", 60),
    ("資格試験 情報サイト", "ja", "JP", "exam_resources", 50),
    ("キャリア 資格 情報", "ja", "JP", "career_resources", 40),
    ("資格 リソース", "ja", "JP", "exam_resources", 30),
    ("資格試験 参考サイト", "ja", "JP", "exam_resources", 20),
    ("professional certification resources", "en", "US", "exam_resources", 100),
    ("career qualification resources", "en", "US", "career_resources", 90),
    ("education resource directory", "en", "US", "link_directory", 80),
    ("certification exam information", "en", "US", "exam_resources", 70),
    ("career development resources", "en", "US", "career_resources", 60),
    ("useful certification websites", "en", "US", "exam_resources", 50),
]


def upgrade() -> None:
    op.add_column("keywords", sa.Column("category", sa.Text(), nullable=True))
    op.add_column(
        "keywords",
        sa.Column("run_frequency", sa.Text(), nullable=False, server_default=sa.text("'daily'")),
    )
    op.create_check_constraint(
        "ck_keywords_run_frequency",
        "keywords",
        "run_frequency IN ('daily', 'weekly', 'manual')",
    )
    op.create_index(
        "uq_keywords_keyword_language_country",
        "keywords",
        [sa.text("lower(keyword)"), "language", "country_code"],
        unique=True,
    )
    for keyword, language, country, category, priority in SEED_KEYWORDS:
        op.execute(
            sa.text(
                "INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency) "
                "VALUES (:keyword, :language, :country, :priority, true, 'initial_seed_v1', :category, 'daily') "
                "ON CONFLICT (lower(keyword), language, country_code) DO NOTHING"
            ).bindparams(
                keyword=keyword,
                language=language,
                country=country,
                priority=priority,
                category=category,
            )
        )


def downgrade() -> None:
    op.execute("DELETE FROM keywords WHERE notes = 'initial_seed_v1'")
    op.drop_index("uq_keywords_keyword_language_country", table_name="keywords")
    op.drop_constraint("ck_keywords_run_frequency", "keywords", type_="check")
    op.drop_column("keywords", "run_frequency")
    op.drop_column("keywords", "category")
