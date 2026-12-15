from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.deps import utcnow
from app.models import AuditLog, User, UserSession
from tests.conftest import login, make_user

PASSWORD = "StrongPass!2026"
EMAIL = "admin@example.com"


def _session_of(db, user_id):
    db.expire_all()
    return db.scalars(select(UserSession).where(UserSession.user_id == user_id).order_by(UserSession.created_at.desc())).first()


def _audit_actions(db):
    db.expire_all()
    return [a for a in db.scalars(select(AuditLog).order_by(AuditLog.created_at.asc())).all()]


def test_login_sets_secure_cookie_flags_and_me_works(client, db):
    make_user(db)
    r, h = login(client, EMAIL, PASSWORD)
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["email"] == EMAIL
    assert body["user"]["role"] == "admin"
    assert body["csrf_token"] and body["csrf_token"] == h["X-CSRF-Token"]
    assert "password_hash" not in r.text and PASSWORD not in r.text

    cookies = r.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("bp_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("bp_csrf="))
    assert "httponly" in session_cookie.lower()
    assert "samesite=lax" in session_cookie.lower()
    assert "httponly" not in csrf_cookie.lower()
    assert "samesite=lax" in csrf_cookie.lower()
    assert "secure" not in session_cookie.lower()  # 测试环境 http

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == EMAIL
    assert me.json()["csrf_token"] == h["X-CSRF-Token"]

    user = db.scalar(select(User).where(User.email == EMAIL))
    session = _session_of(db, user.id)
    assert session is not None
    raw_token = client.cookies.get("bp_session")
    assert session.token_hash != raw_token
    assert len(session.token_hash) == 64
    assert session.csrf_secret != h["X-CSRF-Token"]
    assert user.last_login_at is not None


def test_logout_requires_csrf_and_revokes_session(client, db):
    make_user(db)
    _, h = login(client, EMAIL, PASSWORD)
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_INVALID"
    assert client.get("/api/v1/auth/me").status_code == 200

    r = client.post("/api/v1/auth/logout", headers=h)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "AUTH_REQUIRED"
    user = db.scalar(select(User).where(User.email == EMAIL))
    session = _session_of(db, user.id)
    assert session.revoked_at is not None
    actions = [a.action for a in _audit_actions(db)]
    assert "login_success" in actions and "logout" in actions


def test_unknown_email_and_inactive_user_are_rejected_and_audited(client, db):
    r, _ = login(client, "nobody@example.com", PASSWORD)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert r.json()["error"]["message"] == "邮箱或密码错误"

    make_user(db, email="inactive@example.com", is_active=False)
    r2, _ = login(client, "inactive@example.com", PASSWORD)
    assert r2.status_code == 401
    assert r2.json()["error"]["code"] == "INVALID_CREDENTIALS"

    failed = [a for a in _audit_actions(db) if a.action == "login_failed"]
    reasons = {a.after_data["reason"] for a in failed}
    assert {"unknown_email", "inactive"} <= reasons
    assert any(a.actor_label == "nobody@example.com" for a in failed)


def test_five_failed_logins_lock_account_for_configured_minutes(client, db):
    user = make_user(db)
    for attempt in range(1, 5):
        r, _ = login(client, EMAIL, "WrongPassword!2026")
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 4 and user.locked_until is None

    r, _ = login(client, EMAIL, "WrongPassword!2026")
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "AUTH_LOCKED"
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 5
    remaining = user.locked_until - utcnow()
    assert timedelta(minutes=14) < remaining <= timedelta(minutes=15)

    # 锁定期间即使密码正确也拒绝
    r2, _ = login(client, EMAIL, PASSWORD)
    assert r2.status_code == 429
    assert r2.json()["error"]["code"] == "AUTH_LOCKED"
    actions = [a.action for a in _audit_actions(db)]
    assert actions.count("account_locked") == 1
    failed_reasons = [a.after_data.get("reason") for a in _audit_actions(db) if a.action == "login_failed"]
    assert failed_reasons.count("account_locked") == 1

    # 锁定到期后可正常登录，计数清零
    user.locked_until = utcnow() - timedelta(seconds=1)
    db.commit()
    r3, _ = login(client, EMAIL, PASSWORD)
    assert r3.status_code == 200
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 0 and user.locked_until is None


def test_login_audit_never_stores_passwords_or_tokens(client, db):
    make_user(db)
    login(client, EMAIL, PASSWORD)
    login(client, EMAIL, "WrongPassword!2026")
    raw_session = client.cookies.get("bp_session")
    entries = _audit_actions(db)
    assert entries
    for entry in entries:
        blob = repr(entry.before_data) + repr(entry.after_data) + (entry.actor_label or "")
        assert PASSWORD not in blob and "WrongPassword" not in blob
        assert raw_session not in blob


def test_absolute_session_expiry_returns_401_and_revokes(client, db):
    user = make_user(db)
    login(client, EMAIL, PASSWORD)
    session = _session_of(db, user.id)
    session.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "SESSION_EXPIRED"
    db.expire_all()
    assert db.get(UserSession, session.id).revoked_at is not None


def test_idle_timeout_returns_401_and_revokes(client, db):
    user = make_user(db)
    login(client, EMAIL, PASSWORD)
    session = _session_of(db, user.id)
    session.last_seen_at = utcnow() - timedelta(minutes=61)
    db.commit()
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "SESSION_EXPIRED"
    db.expire_all()
    assert db.get(UserSession, session.id).revoked_at is not None


def test_csrf_mismatch_is_rejected(client, db):
    make_user(db)
    _, h = login(client, EMAIL, PASSWORD)
    # 1) 缺少请求头
    r = client.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": "NewStrongPass!2026"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
    # 2) 头与 Cookie 不一致
    r = client.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": "NewStrongPass!2026"}, headers={"X-CSRF-Token": "wrong-token"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
    # 3) 头与 Cookie 相同但与数据库记录不匹配
    client.cookies.set("bp_csrf", "attacker-supplied-token")
    r = client.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": "NewStrongPass!2026"}, headers={"X-CSRF-Token": "attacker-supplied-token"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
    # 原密码未变
    db.expire_all()
    user = db.scalar(select(User).where(User.email == EMAIL))
    from app.security import verify_password
    assert verify_password(PASSWORD, user.password_hash)


def test_change_password_validates_rotates_sessions_and_audits(app, db):
    user = make_user(db, must_change_password=True)
    with TestClient(app) as c1, TestClient(app) as c2:
        _, h1 = login(c1, EMAIL, PASSWORD)
        _, h2 = login(c2, EMAIL, PASSWORD)
        old_cookie = c1.cookies.get("bp_session")

        # 弱密码
        r = c1.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": "short"}, headers=h1)
        assert r.status_code == 400 and r.json()["error"]["code"] == "WEAK_PASSWORD"
        # 当前密码错误
        r = c1.post("/api/v1/auth/change-password", json={"current_password": "WrongPass!2026", "new_password": "NewStrongPass!2026"}, headers=h1)
        assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_CURRENT_PASSWORD"
        # 复用旧密码
        r = c1.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": PASSWORD}, headers=h1)
        assert r.status_code == 400 and r.json()["error"]["code"] == "PASSWORD_REUSED"

        r = c1.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": "NewStrongPass!2026"}, headers=h1)
        assert r.status_code == 200
        assert r.json()["user"]["must_change_password"] is False
        # 旧会话（c2）与旧 token 都失效
        assert c1.get("/api/v1/auth/me").status_code == 200
        assert c2.get("/api/v1/auth/me").status_code == 401
        with TestClient(app) as old_client:
            old_client.cookies.set("bp_session", old_cookie)
            assert old_client.get("/api/v1/auth/me").status_code == 401
        # 旧密码失效，新密码可登录
        with TestClient(app) as fresh:
            bad, _ = login(fresh, EMAIL, PASSWORD)
            assert bad.status_code == 401
            good, _ = login(fresh, EMAIL, "NewStrongPass!2026")
            assert good.status_code == 200
            assert good.json()["user"]["must_change_password"] is False
    db.expire_all()
    user = db.get(User, user.id)
    assert user.must_change_password is False
    entries = [a for a in _audit_actions(db) if a.action == "password_changed"]
    assert len(entries) == 1
    assert entries[0].after_data["sessions_revoked"] is True
    assert "NewStrongPass" not in repr(entries[0].after_data)

