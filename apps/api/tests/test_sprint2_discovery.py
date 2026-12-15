from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.discovery.providers.base import ProviderError
from app.discovery.service import check_search_allowed
from app.models import (
    AuditLog,
    DiscoveryRun,
    DiscoveryRunItem,
    Domain,
    ExternalApiUsage,
    Job,
    Keyword,
    Opportunity,
)
from tests.conftest import login, make_user

PASSWORD = "StrongPass!2026"


def _headers():
    return {"X-Internal-Token": os.environ["INTERNAL_API_TOKEN"]}


def _login_admin(client, db):
    make_user(db, email="admin@example.com", password=PASSWORD, role="admin")
    r, h = login(client, "admin@example.com", PASSWORD)
    assert r.status_code == 200, r.text
    return h


def _login_role(client, db, role, email=None):
    email = email or f"{role}@example.com"
    make_user(db, email=email, password=PASSWORD, role=role)
    r, h = login(client, email, PASSWORD)
    assert r.status_code == 200, r.text
    return h


def _execute_run(client, run_id):
    return client.post(f"/api/v1/internal/discovery-runs/{run_id}/execute", headers=_headers())


# ---------------------------------------------------------------------------
# Keywords
# ---------------------------------------------------------------------------

def test_keyword_crud_permissions_csrf_and_audit(client, db):
    admin_h = _login_admin(client, db)

    # CSRF missing -> rejected
    r = client.post("/api/v1/keywords", json={"keyword": "無料 掲載"})
    assert r.status_code == 403, r.text

    body = {
        "keyword": "  無料 掲載  ",
        "language": "JA",
        "country_code": "jp",
        "category": "directory",
        "run_frequency": "weekly",
        "priority": 5,
        "notes": "seed test",
    }
    r = client.post("/api/v1/keywords", json=body, headers=admin_h)
    assert r.status_code == 201, r.text
    kw = r.json()
    assert kw["keyword"] == "無料 掲載"
    assert kw["language"] == "ja"
    assert kw["country_code"] == "JP"
    assert kw["category"] == "directory"
    assert kw["run_frequency"] == "weekly"
    assert kw["enabled"] is True
    kw_id = kw["id"]

    # Duplicate (case-insensitive on keyword) in same language/country
    r = client.post(
        "/api/v1/keywords",
        json={"keyword": "無料 掲載", "language": "ja", "country_code": "JP"},
        headers=admin_h,
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "KEYWORD_EXISTS"

    # Same keyword in another country is allowed
    r = client.post(
        "/api/v1/keywords",
        json={"keyword": "無料 掲載", "language": "ja", "country_code": "US", "run_frequency": "manual"},
        headers=admin_h,
    )
    assert r.status_code == 201, r.text

    # List + filters
    r = client.get("/api/v1/keywords", params={"q": "無料"})
    assert r.status_code == 200
    assert r.json()["total"] == 2
    r = client.get("/api/v1/keywords", params={"category": "directory", "run_frequency": "weekly", "enabled": "true"})
    assert r.json()["total"] == 1
    r = client.get("/api/v1/keywords", params={"country_code": "us"})
    assert r.json()["total"] == 1

    # Invalid run_frequency rejected by schema
    r = client.post(
        "/api/v1/keywords",
        json={"keyword": "x", "language": "ja", "country_code": "JP", "run_frequency": "hourly"},
        headers=admin_h,
    )
    assert r.status_code == 422

    # Patch
    r = client.patch(f"/api/v1/keywords/{kw_id}", json={"enabled": False, "priority": 1, "category": None}, headers=admin_h)
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is False and r.json()["priority"] == 1 and r.json()["category"] is None

    # Explicit null on required field -> 422
    r = client.patch(f"/api/v1/keywords/{kw_id}", json={"keyword": None}, headers=admin_h)
    assert r.status_code == 422

    # Delete
    r = client.delete(f"/api/v1/keywords/{kw_id}", headers=admin_h)
    assert r.status_code == 204
    assert client.get("/api/v1/keywords", params={"q": "無料"}).json()["total"] == 1

    # Audit trail
    db.expire_all()
    actions = [row.action for row in db.scalars(select(AuditLog).where(AuditLog.entity_type == "keyword")).all()]
    assert "keyword.create" in actions and "keyword.update" in actions and "keyword.delete" in actions

    # Viewer: read-only
    viewer_h = _login_role(client, db, "viewer")
    assert client.get("/api/v1/keywords").status_code == 200
    r = client.post("/api/v1/keywords", json={"keyword": "viewer", "language": "ja", "country_code": "JP"}, headers=viewer_h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    r = client.delete(f"/api/v1/keywords/{kw_id}", headers=viewer_h)
    assert r.status_code == 403

    # Operator: allowed to write
    operator_h = _login_role(client, db, "operator")
    r = client.post("/api/v1/keywords", json={"keyword": "operator-ok", "language": "en", "country_code": "US"}, headers=operator_h)
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# Seed discovery + dedupe + provenance
# ---------------------------------------------------------------------------

def test_seed_run_dedupe_provenance_idempotency_and_audit(client, db):
    admin_h = _login_admin(client, db)
    kw = client.post(
        "/api/v1/keywords",
        json={"keyword": "無料 掲載", "language": "ja", "country_code": "JP", "category": "directory"},
        headers=admin_h,
    ).json()

    seed_urls = [
        "https://Example.COM/dir/?utm_source=newsletter&gclid=abc#top",
        "https://example.com/dir?utm_medium=social",
        "https://example.com/other-page/",
        "ftp://bad.example/resource",
        "http://127.0.0.1/admin",
    ]
    r = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "seed", "keyword_id": kw["id"], "seed_urls": seed_urls},
        headers=admin_h,
    )
    assert r.status_code == 202, r.text
    run = r.json()
    run_id = run["id"]
    assert run["status"] == "queued"
    assert run["provider"] == "seed"
    assert run["provider_detail"] == "seed_list"
    assert run["query"] == "無料 掲載"
    assert run["language"] == "ja" and run["country_code"] == "JP"
    assert run["keyword_id"] == kw["id"]

    # Job queued for the worker
    db.expire_all()
    jobs = db.scalars(select(Job).where(Job.job_type == "discover_run")).all()
    assert len(jobs) == 1
    assert jobs[0].status == "queued"
    assert jobs[0].payload["run_id"] == run_id

    # Internal endpoint auth
    r = client.post(f"/api/v1/internal/discovery-runs/{run_id}/execute")
    assert r.status_code == 401 and r.json()["error"]["code"] == "INTERNAL_AUTH_FAILED"
    r = client.post(f"/api/v1/internal/discovery-runs/{run_id}/execute", headers={"X-Internal-Token": "wrong"})
    assert r.status_code == 401
    r = client.post(f"/api/v1/internal/discovery-runs/{uuid.uuid4()}/execute", headers=_headers())
    assert r.status_code == 404

    # Execute
    r = _execute_run(client, run_id)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["status"] == "success"
    assert payload["found_count"] == 5
    assert payload["new_count"] == 2
    assert payload["duplicate_count"] == 1
    assert payload["error_code"] is None

    detail = client.get(f"/api/v1/discovery-runs/{run_id}").json()
    assert detail["status"] == "success"
    assert detail["new_count"] == 2 and detail["duplicate_count"] == 1 and detail["invalid_count"] == 2
    assert detail["found_count"] == 5

    # Opportunities
    listing = client.get("/api/v1/opportunities", params={"page_size": 10}).json()
    assert listing["total"] == 2
    by_url = {item["normalized_url"]: item for item in listing["items"]}
    assert set(by_url) == {"https://example.com/dir", "https://example.com/other-page"}
    opp = by_url["https://example.com/dir"]
    assert opp["domain"] == "example.com"
    assert opp["discovery_source"] == "seed"
    assert opp["discovery_query"] == "無料 掲載"
    assert opp["category"] == "directory"
    assert opp["language"] == "ja"
    assert opp["review_status"] == "pending"
    assert opp["source_evidence"]["provider_detail"] == "seed_list"
    assert len(opp["source_evidence"]["discoveries"]) == 1
    evidence = opp["source_evidence"]["discoveries"][0]
    assert evidence["run_id"] == run_id
    assert evidence["keyword_id"] == kw["id"]
    assert evidence["provider"] == "seed"

    # Same domain, different resource page -> two opportunities under one domain
    opp_detail = client.get(f"/api/v1/opportunities/{opp['id']}").json()
    assert opp_detail["domain_detail"]["domain"] == "example.com"
    assert opp_detail["domain_detail"]["registrable_domain"] == "example.com"
    assert len(opp_detail["discoveries"]) == 1
    assert opp_detail["discoveries"][0]["run_id"] == run_id
    assert opp_detail["discoveries"][0]["is_new"] is True
    other = by_url["https://example.com/other-page"]
    assert other["domain_id"] == opp["domain_id"]
    assert other["id"] != opp["id"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Domain)) == 1
    assert db.scalar(select(func.count()).select_from(Opportunity)) == 2

    # Second run, same URLs -> no new opportunities, provenance appended
    r2 = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "seed", "keyword_id": kw["id"], "seed_urls": seed_urls},
        headers=admin_h,
    )
    assert r2.status_code == 202
    run2_id = r2.json()["id"]
    p2 = _execute_run(client, run2_id).json()
    assert p2["status"] == "success"
    assert p2["new_count"] == 0
    # 2 already-existing URLs + 1 in-run duplicate of the seed list
    assert p2["duplicate_count"] == 3
    assert client.get("/api/v1/opportunities").json()["total"] == 2

    opp_detail = client.get(f"/api/v1/opportunities/{opp['id']}").json()
    assert len(opp_detail["discoveries"]) == 2
    assert {d["run_id"] for d in opp_detail["discoveries"]} == {run_id, run2_id}
    assert len(opp_detail["source_evidence"]["discoveries"]) == 2

    # Re-executing an already successful run is idempotent
    again = _execute_run(client, run_id).json()
    assert again["status"] == "success"
    assert again["new_count"] == 2 and again["duplicate_count"] == 1
    db.expire_all()
    run1_uuid = uuid.UUID(run_id)
    items = db.scalars(select(DiscoveryRunItem).where(DiscoveryRunItem.run_id == run1_uuid)).all()
    assert len(items) == 2
    assert db.scalar(select(func.count()).select_from(DiscoveryRunItem)) == 4

    audit_actions = [row.action for row in db.scalars(select(AuditLog)).all()]
    assert audit_actions.count("discovery_run.create") == 2


def test_seed_keyword_disabled_and_missing_keyword(client, db):
    admin_h = _login_admin(client, db)
    kw = client.post(
        "/api/v1/keywords",
        json={"keyword": "無料", "language": "ja", "country_code": "JP", "enabled": False},
        headers=admin_h,
    ).json()
    r = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "seed", "keyword_id": kw["id"], "seed_urls": ["https://example.com/a"]},
        headers=admin_h,
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "KEYWORD_DISABLED"
    r = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "seed", "keyword_id": str(uuid.uuid4()), "seed_urls": ["https://example.com/a"]},
        headers=admin_h,
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "KEYWORD_NOT_FOUND"
    r = client.post("/api/v1/discovery-runs", json={"provider": "seed", "seed_urls": []}, headers=admin_h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "PROVIDER_CONFIG_ERROR"


# ---------------------------------------------------------------------------
# CSV discovery
# ---------------------------------------------------------------------------

def test_csv_run_with_bom_sanitized_metadata_and_fields(client, db):
    admin_h = _login_admin(client, db)
    csv_content = (
        "\ufeffurl,title,description,category,opportunity_type,language,country_code\n"
        "https://example.org/links/,Resources,Free webmaster resources,directory,resource_page,en,US\n"
        "not-a-url,Bad Row,Should be skipped,other,other,en,US\n"
        "http://169.254.169.254/latest/meta-data,Metadata,Should be blocked,other,other,en,US\n"
    )
    r = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "csv", "csv_content": csv_content, "language": "en", "country_code": "US"},
        headers=admin_h,
    )
    assert r.status_code == 202, r.text
    assert "csv_content" not in r.text
    run_id = r.json()["id"]

    res = _execute_run(client, run_id).json()
    assert res["status"] == "success", res
    assert res["found_count"] == 3
    assert res["new_count"] == 1
    detail = client.get(f"/api/v1/discovery-runs/{run_id}").json()
    assert detail["invalid_count"] == 2
    assert detail["provider_detail"] == "csv_import"
    assert detail["warnings"] is None or isinstance(detail["warnings"], list)

    listing = client.get("/api/v1/opportunities").json()
    assert listing["total"] == 1
    opp = listing["items"][0]
    assert opp["normalized_url"] == "https://example.org/links"
    assert opp["page_title"] == "Resources"
    assert opp["page_description"] == "Free webmaster resources"
    assert opp["category"] == "directory"
    assert opp["opportunity_type"] == "resource_page"
    assert opp["language"] == "en"
    assert opp["discovery_source"] == "csv"

    db.expire_all()
    run = db.get(DiscoveryRun, uuid.UUID(run_id))
    stored_request = run.run_metadata["request"]
    assert "csv_content" not in stored_request
    assert stored_request["csv_chars"] == len(csv_content)

    # Empty csv rejected, malformed provider rejected
    r = client.post("/api/v1/discovery-runs", json={"provider": "csv", "csv_content": "   "}, headers=admin_h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "CSV_CONTENT_REQUIRED"
    r = client.post("/api/v1/discovery-runs", json={"provider": "scrape"}, headers=admin_h)
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# RSS / Search defaults & permissions
# ---------------------------------------------------------------------------

def test_rss_validation_and_search_disabled_by_default(client, db):
    admin_h = _login_admin(client, db)
    r = client.post(
        "/api/v1/discovery-runs",
        json={"provider": "rss", "feed_urls": ["https://example.com/feed.xml"]},
        headers=admin_h,
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "QUERY_REQUIRED"

    r = client.post("/api/v1/discovery-runs", json={"provider": "search_api", "query": "無料 掲載"}, headers=admin_h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "SEARCH_PROVIDER_DISABLED"

    # viewer cannot run discovery; can read
    viewer_h = _login_role(client, db, "viewer")
    r = client.post("/api/v1/discovery-runs", json={"provider": "seed", "seed_urls": ["https://example.com/x"]}, headers=viewer_h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    assert client.get("/api/v1/discovery-runs").status_code == 200
    assert client.get("/api/v1/opportunities").status_code == 200
    assert client.get(f"/api/v1/discovery-runs/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/v1/opportunities/{uuid.uuid4()}").status_code == 404


def test_opportunity_filters_and_run_listing(client, db):
    admin_h = _login_admin(client, db)
    run = client.post(
        "/api/v1/discovery-runs",
        json={
            "provider": "seed",
            "seed_urls": ["https://alpha.example.com/a", "https://beta.example.org/b"],
            "language": "ja",
            "country_code": "JP",
        },
        headers=admin_h,
    ).json()
    _execute_run(client, run["id"])

    assert client.get("/api/v1/opportunities", params={"domain": "alpha.example.com"}).json()["total"] == 1
    assert client.get("/api/v1/opportunities", params={"domain": "nope.example.com"}).json()["total"] == 0
    assert client.get("/api/v1/opportunities", params={"review_status": "approved"}).json()["total"] == 0
    assert client.get("/api/v1/opportunities", params={"review_status": "pending"}).json()["total"] == 2
    assert client.get("/api/v1/opportunities", params={"q": "alpha"}).json()["total"] == 1
    assert client.get("/api/v1/opportunities", params={"page_size": 101}).status_code == 422

    runs = client.get("/api/v1/discovery-runs", params={"status": "success", "provider": "seed"}).json()
    assert runs["total"] == 1 and runs["items"][0]["id"] == run["id"]
    assert client.get("/api/v1/discovery-runs", params={"status": "failed"}).json()["total"] == 0


# ---------------------------------------------------------------------------
# Paid Search API gates (pure unit against real DB)
# ---------------------------------------------------------------------------

def _settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": os.environ["DATABASE_URL"],
        "app_env": "test",
        "cookie_secure": False,
        "search_provider": "brave",
        "brave_search_enabled": True,
        "brave_search_api_key": "brave-test-key",
        "brave_search_daily_limit": 2,
        "external_api_daily_cost_limit_usd": 1.0,
        "external_api_monthly_cost_limit_usd": 5.0,
        "discovery_max_queries_per_day": 5,
        "deepseek_search_enabled": False,
        "deepseek_search_api_key": "",
        "brave_search_enabled": True,
    }
    base.update(overrides)
    return Settings(**base)


def test_search_gates_budget_and_limits(db):
    db.query(ExternalApiUsage).delete()
    db.query(DiscoveryRun).delete()
    db.commit()

    # Provider none / disabled
    disabled = Settings()
    with pytest.raises(ProviderError) as exc:
        check_search_allowed(db, disabled, "none")
    assert exc.value.code == "SEARCH_PROVIDER_DISABLED"

    s = _settings()
    check_search_allowed(db, s, "brave")  # passes initially

    # Daily provider call limit
    for _ in range(2):
        db.add(ExternalApiUsage(provider="brave", operation="search", success=True, units=1, cost_usd=Decimal("0.001")))
    db.commit()
    with pytest.raises(ProviderError) as exc:
        check_search_allowed(db, s, "brave")
    assert exc.value.code == "SEARCH_DAILY_LIMIT_REACHED"

    # Daily cost budget exceeded (fresh limit so call count isn't the blocker)
    s2 = _settings(brave_search_daily_limit=100, external_api_daily_cost_limit_usd=0.001)
    with pytest.raises(ProviderError) as exc:
        check_search_allowed(db, s2, "brave")
    assert exc.value.code == "EXTERNAL_API_BUDGET_EXCEEDED"

    # Zero budget refuses paid calls even with healthy limits
    s3 = _settings(brave_search_daily_limit=100).model_copy(update={"external_api_daily_cost_limit_usd": Decimal("0")})
    with pytest.raises(ProviderError) as exc:
        check_search_allowed(db, s3, "brave")
    assert exc.value.code == "EXTERNAL_API_BUDGET_EXCEEDED"

    # Per-day discovery run count limit
    db.query(ExternalApiUsage).delete()
    db.commit()
    s4 = _settings(brave_search_daily_limit=100, discovery_max_queries_per_day=1)
    db.add(
        DiscoveryRun(
            provider="search_api",
            query="q",
            status="success",
            started_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    with pytest.raises(ProviderError) as exc:
        check_search_allowed(db, s4, "brave")
    assert exc.value.code == "DISCOVERY_QUERY_LIMIT_REACHED"
