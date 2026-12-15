from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, User, UserSession
from tests.conftest import login, make_user

PASSWORD = "StrongPass!2026"


def _admin(client, db):
    make_user(db, email="admin@example.com", password=PASSWORD, role="admin")
    r, h = login(client, "admin@example.com", PASSWORD)
    assert r.status_code == 200, r.text
    return h


def test_non_admin_cannot_list_or_create_users(client, db):
    make_user(db, email="operator@example.com", password=PASSWORD, role="operator")
    _, h = login(client, "operator@example.com", PASSWORD)
    r = client.get("/api/v1/users")
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    r = client.post("/api/v1/users", json={"email": "x@example.com", "display_name": "X"}, headers=h)
    assert r.status_code == 403
    r = client.get("/api/v1/audit-logs")
    assert r.status_code == 403


def test_viewer_cannot_access_admin_endpoints(client, db):
    make_user(db, email="viewer@example.com", password=PASSWORD, role="viewer")
    login(client, "viewer@example.com", PASSWORD)
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/v1/audit-logs").status_code == 403


def test_admin_creates_user_with_temporary_password_and_audit(client, db):
    h = _admin(client, db)
    r = client.post("/api/v1/users", json={"email": "Mixed.Case@Example.com", "display_name": "运营同学", "role": "operator"}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    temp = body["temporary_password"]
    assert temp and len(temp) >= 12
    assert body["user"]["email"] == "mixed.case@example.com"
    assert body["user"]["must_change_password"] is True
    assert "password_hash" not in r.text

    # 新用户用临时密码登录后仍需改密
    with TestClient(client.app) as c:
        lr, lh = login(c, "mixed.case@example.com", temp)
        assert lr.status_code == 200
        assert lr.json()["user"]["must_change_password"] is True
        me = c.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["role"] == "operator"

    db.expire_all()
    logs = db.scalars(select(AuditLog).where(AuditLog.action == "user_created")).all()
    assert len(logs) == 1
    assert "password" not in repr(logs[0].after_data).lower().replace("must_change_password", "")
    assert temp not in repr(logs[0].after_data)
    # 重复邮箱（大小写不敏感）
    r2 = client.post("/api/v1/users", json={"email": "mixed.case@example.com", "display_name": "重复", "role": "viewer"}, headers=h)
    assert r2.status_code == 409 and r2.json()["error"]["code"] == "USER_EMAIL_EXISTS"
    # 弱密码拒绝
    r3 = client.post("/api/v1/users", json={"email": "weak@example.com", "display_name": "弱密码", "role": "viewer", "password": "123"}, headers=h)
    assert r3.status_code == 400 and r3.json()["error"]["code"] == "WEAK_PASSWORD"


def test_admin_updates_role_display_name_and_disable_revokes_sessions(app, client, db):
    h = _admin(client, db)
    r = client.post("/api/v1/users", json={"email": "target@example.com", "display_name": "目标用户", "role": "operator", "password": PASSWORD}, headers=h)
    assert r.status_code == 201
    target_id = r.json()["user"]["id"]

    with TestClient(app) as target_client:
        lr, th = login(target_client, "target@example.com", PASSWORD)
        assert lr.status_code == 200
        assert target_client.get("/api/v1/auth/me").status_code == 200

        # 更新显示名与角色
        pr = client.patch(f"/api/v1/users/{target_id}", json={"display_name": "新名字", "role": "viewer"}, headers=h)
        assert pr.status_code == 200, pr.text
        assert pr.json()["display_name"] == "新名字" and pr.json()["role"] == "viewer"

        # 重置密码：吊销目标用户全部会话，must_change_password=true
        pr = client.patch(f"/api/v1/users/{target_id}", json={"password": "AnotherStrong!2026"}, headers=h)
        assert pr.status_code == 200
        assert pr.json()["must_change_password"] is True
        assert target_client.get("/api/v1/auth/me").status_code == 401

        # 用新密码重新登录，再被禁用
        lr2, _ = login(target_client, "target@example.com", "AnotherStrong!2026")
        assert lr2.status_code == 200
        pr = client.patch(f"/api/v1/users/{target_id}", json={"is_active": False}, headers=h)
        assert pr.status_code == 200 and pr.json()["is_active"] is False
        assert target_client.get("/api/v1/auth/me").status_code == 401
        lr3, _ = login(target_client, "target@example.com", "AnotherStrong!2026")
        assert lr3.status_code == 401

    db.expire_all()
    target = db.get(User, __import__("uuid").UUID(target_id))
    active_sessions = db.scalars(select(UserSession).where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))).all()
    assert active_sessions == []
    updates = db.scalars(select(AuditLog).where(AuditLog.action == "user_updated").order_by(AuditLog.created_at.asc())).all()
    assert len(updates) >= 3
    for entry in updates:
        assert "password_hash" not in repr(entry.before_data) + repr(entry.after_data)
        assert password_hash_not_leaked(entry)


def password_hash_not_leaked(entry) -> bool:
    blob = repr(entry.before_data) + repr(entry.after_data)
    return "AnotherStrong!2026" not in blob and "argon2" not in blob


def test_last_active_admin_protection(app, client, db):
    h = _admin(client, db)
    me = client.get("/api/v1/auth/me").json()["user"]
    admin_id = me["id"]
    r = client.patch(f"/api/v1/users/{admin_id}", json={"role": "viewer"}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "LAST_ADMIN"
    r = client.patch(f"/api/v1/users/{admin_id}", json={"is_active": False}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "LAST_ADMIN"

    # 有第二个启用中的管理员后，可以降级第一个
    r = client.post("/api/v1/users", json={"email": "admin2@example.com", "display_name": "管理员2", "role": "admin", "password": PASSWORD}, headers=h)
    assert r.status_code == 201
    r = client.patch(f"/api/v1/users/{admin_id}", json={"role": "viewer"}, headers=h)
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    # 此时原管理员不再是管理员
    assert client.get("/api/v1/users").status_code == 403

    # 第二个管理员成为唯一管理员后不能再降级/禁用自己
    with TestClient(app) as admin2:
        _, h2 = login(admin2, "admin2@example.com", PASSWORD)
        admin2_id = admin2.get("/api/v1/auth/me").json()["user"]["id"]
        r = admin2.patch(f"/api/v1/users/{admin2_id}", json={"role": "viewer"}, headers=h2)
        assert r.status_code == 409 and r.json()["error"]["code"] == "LAST_ADMIN"
        r = admin2.patch(f"/api/v1/users/{admin2_id}", json={"is_active": False}, headers=h2)
        assert r.status_code == 409 and r.json()["error"]["code"] == "LAST_ADMIN"


def test_user_list_pagination_and_get(client, db):
    h = _admin(client, db)
    for i in range(3):
        r = client.post("/api/v1/users", json={"email": f"u{i}@example.com", "display_name": f"用户{i}", "role": "viewer", "password": PASSWORD}, headers=h)
        assert r.status_code == 201
    r = client.get("/api/v1/users?page=1&page_size=2")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 4 and len(body["items"]) == 2
    assert all("password_hash" not in item for item in body["items"])
    r = client.get("/api/v1/users/not-a-uuid")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = client.get("/api/v1/users/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "USER_NOT_FOUND"


def test_audit_log_listing_filters_and_is_admin_only(client, db):
    h = _admin(client, db)
    client.post("/api/v1/users", json={"email": "audited@example.com", "display_name": "审计", "role": "viewer", "password": PASSWORD}, headers=h)
    r = client.get("/api/v1/audit-logs?action=user_created")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["action"] == "user_created"
    assert body["items"][0]["request_id"]
    r2 = client.get("/api/v1/audit-logs?action=login_failed")
    assert r2.json()["total"] == 0
    r3 = client.get("/api/v1/audit-logs?page=1&page_size=2")
    assert r3.status_code == 200 and len(r3.json()["items"]) <= 2

    with TestClient(client.app) as op:
        make_user(db, email="operator2@example.com", password=PASSWORD, role="operator")
        login(op, "operator2@example.com", PASSWORD)
        assert op.get("/api/v1/audit-logs").status_code == 403

