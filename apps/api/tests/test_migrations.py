from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.conftest import make_user

EXPECTED_TABLES = {
    "users", "user_sessions", "domains", "opportunities", "discovery_runs",
    "discovery_run_items", "keywords", "page_snapshots", "ai_evaluations",
    "submissions", "backlinks", "link_checks", "blacklist_domains",
    "whitelist_domains", "audit_logs", "jobs", "submission_revisions",
    "external_api_usage", "notification_logs", "app_settings", "login_rate_limits", "workflow_executions",
}


def test_all_tables_and_extension_exist(db):
    rows = db.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")).scalars().all()
    assert EXPECTED_TABLES <= set(rows)
    ext = db.execute(text("SELECT extname FROM pg_extension WHERE extname = 'pgcrypto'")).scalar_one_or_none()
    assert ext == "pgcrypto"
    db.commit()


def test_required_unique_constraints_and_indexes(db):
    def unique_indexes(table: str):
        return db.execute(text("SELECT indexdef FROM pg_indexes WHERE tablename = :t AND indexdef LIKE 'CREATE UNIQUE INDEX%';"), {"t": table}).scalars().all()

    assert any("(domain)" in idx for idx in unique_indexes("domains"))
    assert any("(normalized_url)" in idx for idx in unique_indexes("opportunities"))
    assert any("(email)" in idx for idx in unique_indexes("users"))
    assert any("(token_hash)" in idx for idx in unique_indexes("user_sessions"))
    assert any("(run_id, normalized_url)" in idx for idx in unique_indexes("discovery_run_items"))
    db.commit()

    idx = db.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'jobs' AND indexname = 'ix_jobs_status_scheduled_at'")).scalar_one_or_none()
    assert idx == "ix_jobs_status_scheduled_at"
    idx2 = db.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'opportunities' AND indexname = 'ix_opportunities_domain_review_score'")).scalar_one_or_none()
    assert idx2 == "ix_opportunities_domain_review_score"
    db.commit()


def test_domain_and_opportunity_uniqueness_enforced(db):
    db.execute(text("INSERT INTO domains (domain) VALUES ('example.com')"))
    db.commit()
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO domains (domain) VALUES ('example.com')"))
        db.commit()
    db.rollback()

    domain_id = db.execute(text("SELECT id FROM domains WHERE domain = 'example.com'")).scalar_one()
    db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://example.com/a', 'https://example.com/a', 'seed')"), {"d": domain_id})
    db.commit()
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://example.com/a?x=1', 'https://example.com/a', 'rss')"), {"d": domain_id})
        db.commit()
    db.rollback()
    # 非法枚举值被 CHECK 约束拒绝
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://example.com/b', 'https://example.com/b', 'bogus')"), {"d": domain_id})
        db.commit()
    db.rollback()


def test_submission_requires_approval_people_and_evidence_when_submitted(db):
    domain_id = db.execute(text("INSERT INTO domains (domain) VALUES ('sub.example') RETURNING id")).scalar_one()
    opp_id = db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://sub.example/list', 'https://sub.example/list', 'seed') RETURNING id"), {"d": domain_id}).scalar_one()
    db.commit()

    base = "INSERT INTO submissions (opportunity_id, submission_status, submission_method, language) VALUES (:o, 'submitted', 'email_manual', 'ja')"
    with pytest.raises(IntegrityError):
        db.execute(text(base), {"o": opp_id})
        db.commit()
    db.rollback()

    # 仅有审批与提交人、既无证据 URL 也无执行说明 → 仍被拒绝
    no_evidence = base.replace("VALUES (:o, 'submitted', 'email_manual', 'ja')", "VALUES (:o, 'submitted', 'email_manual', 'ja')") + ""
    sql_missing_evidence = (
        "INSERT INTO submissions (opportunity_id, submission_status, submission_method, language, approved_by, approved_at, submitted_by, submitted_at) "
        "VALUES (:o, 'submitted', 'email_manual', 'ja', :u, now(), :u, now())"
    )
    admin = make_user(db, email="reviewer@example.com", password="StrongPass!2026", role="admin")
    with pytest.raises(IntegrityError):
        db.execute(text(sql_missing_evidence), {"o": opp_id, "u": admin.id})
        db.commit()
    db.rollback()

    # 带证据 URL → 接受
    sql_with_evidence = (
        "INSERT INTO submissions (opportunity_id, submission_status, submission_method, language, approved_by, approved_at, submitted_by, submitted_at, evidence_urls) "
        "VALUES (:o, 'submitted', 'email_manual', 'ja', :u, now(), :u, now(), '[\"https://evidence.example/1\"]'::jsonb)"
    )
    db.execute(text(sql_with_evidence), {"o": opp_id, "u": admin.id})
    db.commit()

    # 带执行说明 → 接受
    sql_with_note = (
        "INSERT INTO submissions (opportunity_id, submission_status, submission_method, language, approved_by, approved_at, submitted_by, submitted_at, execution_note) "
        "VALUES (:o, 'submitted', 'form_manual', 'en', :u, now(), :u, now(), '已人工提交，等待审核')"
    )
    db.execute(text(sql_with_note), {"o": opp_id, "u": admin.id})
    db.commit()
    count = db.execute(text("SELECT count(*) FROM submissions WHERE submission_status = 'submitted'")).scalar_one()
    assert count == 2


def test_audit_logs_are_append_only_at_database_level(db):
    entry_id = db.execute(text("INSERT INTO audit_logs (action, actor_label) VALUES ('test_event', 'tester') RETURNING id")).scalar_one()
    db.commit()
    with pytest.raises(DBAPIError) as exc:
        db.execute(text("UPDATE audit_logs SET action = 'tampered' WHERE id = :id"), {"id": entry_id})
        db.commit()
    assert "append-only" in str(exc.value)
    db.rollback()
    with pytest.raises(DBAPIError) as exc2:
        db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": entry_id})
        db.commit()
    assert "append-only" in str(exc2.value)
    db.rollback()
    # 即使只改 actor_id 为 NULL 而非用户删除路径也不允许 UPDATE（这里仅由 FK SET NULL 触发）
    with pytest.raises(DBAPIError):
        db.execute(text("UPDATE audit_logs SET actor_id = NULL, actor_label = 'x' WHERE id = :id"), {"id": entry_id})
        db.commit()
    db.rollback()
    row = db.execute(text("SELECT action FROM audit_logs WHERE id = :id"), {"id": entry_id}).scalar_one()
    assert row == "test_event"


def test_foreign_key_restrict_and_cascade_behaviour(db):
    user = make_user(db, email="fk@example.com", password="StrongPass!2026", role="admin")
    domain_id = db.execute(text("INSERT INTO domains (domain) VALUES ('fk.example') RETURNING id")).scalar_one()
    opp_id = db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://fk.example', 'https://fk.example', 'seed') RETURNING id"), {"d": domain_id}).scalar_one()
    db.commit()
    # 有 opportunity 引用时不能删除 domain（RESTRICT）
    with pytest.raises(IntegrityError):
        db.execute(text("DELETE FROM domains WHERE id = :d"), {"d": domain_id})
        db.commit()
    db.rollback()
    # 删除用户时：其 audit_logs.actor_id 置空（SET NULL），日志保留
    db.execute(text("INSERT INTO audit_logs (actor_id, action) VALUES (:u, 'user_event')"), {"u": user.id})
    db.commit()
    db.execute(text("DELETE FROM users WHERE id = :u"), {"u": user.id})
    db.commit()
    assert db.execute(text("SELECT count(*) FROM audit_logs WHERE action = 'user_event' AND actor_id IS NULL")).scalar_one() == 1



def test_keywords_sprint2_columns_check_and_case_insensitive_uniqueness(db):
    cols = {row[0] for row in db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'keywords'")).all()}
    assert {'category', 'run_frequency'} <= cols
    db.execute(text("INSERT INTO keywords (keyword, language, country_code, category, run_frequency) VALUES ('Backlinks', 'en', 'US', 'directory', 'weekly')"))
    db.commit()
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO keywords (keyword, language, country_code) VALUES ('backlinks', 'en', 'US')"))
        db.commit()
    db.rollback()
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO keywords (keyword, language, country_code, run_frequency) VALUES ('another', 'en', 'US', 'hourly')"))
        db.commit()
    db.rollback()
    idx = db.execute(text("SELECT indexdef FROM pg_indexes WHERE tablename = 'keywords' AND indexname = 'uq_keywords_keyword_language_country'")).scalar_one_or_none()
    assert idx is not None and 'lower' in idx
    db.commit()


def test_submissions_sprint4_template_columns_and_form_fields_default(db):
    cols = {row[0] for row in db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'submissions'")).all()}
    assert {'template_version', 'model_version', 'form_fields'} <= cols
    domain_id = db.execute(text("INSERT INTO domains (domain) VALUES ('tmpl.example') RETURNING id")).scalar_one()
    opp_id = db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://tmpl.example/a', 'https://tmpl.example/a', 'seed') RETURNING id"), {"d": domain_id}).scalar_one()
    sub_id = db.execute(text("INSERT INTO submissions (opportunity_id, submission_status, submission_method, language, template_version, model_version) VALUES (:o, 'draft', 'form_manual', 'ja', 'ja-v1', 'template-only-v1') RETURNING id"), {"o": opp_id}).scalar_one()
    db.commit()
    row = db.execute(text("SELECT form_fields, template_version, model_version FROM submissions WHERE id = :i"), {"i": sub_id}).one()
    assert row.form_fields == []
    assert row.template_version == 'ja-v1'
    assert row.model_version == 'template-only-v1'
    db.commit()


def test_opportunities_sprint6_policy_verification_column_and_default(db):
    cols = {row[0] for row in db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'opportunities'")).all()}
    assert "policy_verification" in cols
    domain_id = db.execute(text("INSERT INTO domains (domain) VALUES ('verify.example') RETURNING id")).scalar_one()
    opp_id = db.execute(
        text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://verify.example/a', 'https://verify.example/a', 'seed') RETURNING id"),
        {"d": domain_id},
    ).scalar_one()
    db.commit()
    value = db.execute(text("SELECT policy_verification FROM opportunities WHERE id = :i"), {"i": opp_id}).scalar_one()
    assert value == {}
    db.commit()
