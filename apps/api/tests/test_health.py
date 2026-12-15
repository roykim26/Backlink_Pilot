from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import get_db


def test_liveness_and_readiness_ok(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["service"] == "backlinkpilot-api"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"
    assert "X-Request-ID" in r.headers

    r2 = client.get("/api/v1/health/ready")
    assert r2.status_code == 200
    assert r2.json() == {"status": "ready", "checks": {"database": "ok"}}


def test_request_id_is_echoed_when_valid(app, client):
    r = client.get("/api/v1/health", headers={"X-Request-ID": "trace-abc_123"})
    assert r.headers["X-Request-ID"] == "trace-abc_123"
    r2 = client.get("/api/v1/health", headers={"X-Request-ID": "bad id with spaces"})
    assert r2.headers["X-Request-ID"] != "bad id with spaces"


def test_readiness_returns_503_when_database_unreachable(app):
    from fastapi.testclient import TestClient

    bad_engine = create_engine(
        "postgresql+psycopg://nobody:nobody@127.0.0.1:1/none",
        connect_args={"connect_timeout": 1},
    )
    BadSession = sessionmaker(bind=bad_engine)

    def bad_db():
        session = BadSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = bad_db
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.get("/api/v1/health/ready")
        assert r.status_code == 503
        body = r.json()
        assert body["error"]["code"] == "NOT_READY"
        assert body["error"]["request_id"] == r.headers["X-Request-ID"]
        assert body["error"]["details"] == {"database": "unavailable"}
        # 不泄漏连接串/驱动的详细报错
        assert "127.0.0.1" not in r.text and "psycopg" not in r.text.lower()
    finally:
        app.dependency_overrides.clear()
        bad_engine.dispose()


def test_unknown_route_uses_uniform_error_structure(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "NOT_FOUND"
    assert err["request_id"] == r.headers["X-Request-ID"]


def test_validation_error_uses_uniform_error_structure(client):
    r = client.post("/api/v1/auth/login", json={"email": "not-an-email", "password": ""})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert "errors" in err["details"]

