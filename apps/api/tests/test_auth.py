from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.config import Settings, get_settings
from app.deps import resolve_client_ip, utcnow
from app.main import create_app
from app.models import AuditLog, LoginRateLimit, User, UserSession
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


def test_single_ip_failures_lock_pair_without_locking_account_globally(app, db):
    user = make_user(db)
    ip = "198.51.100.90"
    for attempt in range(1, 5):
        r = _login_from(app, ip, EMAIL, "WrongPassword!2026")
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 4 and user.locked_until is None

    # 第 5 次触发同 IP+账号锁定：返回 429，但不写全局 user.locked_until
    r = _login_from(app, ip, EMAIL, "WrongPassword!2026")
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "AUTH_LOCKED"
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 5
    assert user.locked_until is None

    # 同一 IP 即使密码正确也仍受 ip_account 锁定拦截
    same_ip = _login_from(app, ip, EMAIL, PASSWORD)
    assert same_ip.status_code == 429
    assert same_ip.json()["error"]["code"] == "AUTH_LOCKED"

    # 另一个 IP 不受影响，管理员不会被单个 IP 的 5 次失败锁死
    other_ip = _login_from(app, "198.51.100.91", EMAIL, PASSWORD)
    assert other_ip.status_code == 200
    db.expire_all()
    user = db.get(User, user.id)
    assert user.failed_login_count == 0 and user.locked_until is None
    assert [a.action for a in _audit_actions(db)].count("account_locked") == 0
    failed_reasons = [a.after_data.get("reason") for a in _audit_actions(db) if a.action == "login_failed"]
    assert failed_reasons.count("account_locked") == 1


def _login_from(app, ip: str, email: str, password: str):
    with TestClient(app, raise_server_exceptions=False, client=(ip, 45000)) as test_client:
        return test_client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _error_without_request_id(response):
    error = dict(response.json()["error"])
    error.pop("request_id", None)
    return error


def test_known_and_unknown_accounts_have_identical_lock_responses(app, db):
    make_user(db)
    for attempt in range(4):
        known = _login_from(app, "198.51.100.11", EMAIL, "WrongPassword!2026")
        unknown = _login_from(app, "198.51.100.12", "nobody@example.com", "WrongPassword!2026")
        assert known.status_code == 401 and unknown.status_code == 401
        assert _error_without_request_id(known) == _error_without_request_id(unknown)

    known_locked = _login_from(app, "198.51.100.11", EMAIL, "WrongPassword!2026")
    unknown_locked = _login_from(app, "198.51.100.12", "nobody@example.com", "WrongPassword!2026")
    assert known_locked.status_code == 429 and unknown_locked.status_code == 429
    assert _error_without_request_id(known_locked) == _error_without_request_id(unknown_locked)
    assert known_locked.json()["error"]["code"] == "AUTH_LOCKED"
    unknown_blocked_again = _login_from(app, "198.51.100.12", "nobody@example.com", PASSWORD)
    assert unknown_blocked_again.status_code == 429
    assert _error_without_request_id(unknown_blocked_again) == _error_without_request_id(known_locked)

    failed = [a for a in _audit_actions(db) if a.action == "login_failed"]
    assert any(a.actor_label == "nobody@example.com" and a.after_data.get("reason") == "unknown_email" for a in failed)
    assert any(a.actor_label == "nobody@example.com" and a.after_data.get("reason") == "account_locked" for a in failed)


def test_single_ip_rate_limit_blocks_after_threshold_consistently(app, db):
    make_user(db)
    ip = "203.0.113.10"
    with TestClient(app, raise_server_exceptions=False, client=(ip, 46000)) as test_client:
        for index in range(20):
            response = test_client.post(
                "/api/v1/auth/login",
                json={"email": f"unknown{index}@example.com", "password": "WrongPassword!2026"},
            )
            assert response.status_code == 401, (index, response.text)
        blocked_unknown = test_client.post(
            "/api/v1/auth/login",
            json={"email": "one-more-unknown@example.com", "password": "WrongPassword!2026"},
        )
        blocked_known = test_client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
        )
    assert blocked_unknown.status_code == 429
    assert blocked_known.status_code == 429
    assert blocked_unknown.json()["error"]["code"] == "RATE_LIMITED"
    assert _error_without_request_id(blocked_unknown) == _error_without_request_id(blocked_known)

    failed = [a for a in _audit_actions(db) if a.action == "login_failed"]
    assert any(a.ip_address == ip and a.after_data.get("reason") == "ip_rate_limited" for a in failed)


def test_forwarded_for_is_ignored_without_trusted_proxy_and_parsed_from_right_when_trusted():
    base = dict(
        _env_file=None,
        secret_key="s" * 48,
        internal_api_token="i" * 48,
        database_url="postgresql+psycopg://user:pass@localhost:5432/db",
    )
    untrusted = Settings(**base)
    assert resolve_client_ip("198.51.100.10", "203.0.113.9", untrusted) == "198.51.100.10"
    assert resolve_client_ip("198.51.100.10", "1.2.3.4, 5.6.7.8", untrusted) == "198.51.100.10"

    trusted = Settings(**{**base, "trusted_proxies": "10.0.0.0/8, 127.0.0.1/32"})
    assert resolve_client_ip("198.51.100.10", "203.0.113.9", trusted) == "198.51.100.10"
    assert resolve_client_ip("10.0.0.5", "203.0.113.66, 198.51.100.7", trusted) == "198.51.100.7"
    assert resolve_client_ip("10.0.0.5", "203.0.113.66, 10.0.0.9", trusted) == "203.0.113.66"
    assert resolve_client_ip("10.0.0.5", "not-an-ip", trusted) == "10.0.0.5"
    assert resolve_client_ip("10.0.0.5", "10.0.0.6", trusted) == "10.0.0.5"


def test_proxy_header_cannot_pollute_audit_ip(app, db):
    with TestClient(app, raise_server_exceptions=False, client=("198.51.100.22", 47000)) as test_client:
        response = test_client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
            headers={"X-Forwarded-For": "1.2.3.4"},
        )
    assert response.status_code == 401
    entry = [a for a in _audit_actions(db) if a.action == "login_failed"][-1]
    assert entry.ip_address == "198.51.100.22"

    # 使用真实测试库配置 + 可信代理列表，通过依赖覆盖让路由使用同一配置
    current = get_settings()
    trusted_settings = current.model_copy(update={"trusted_proxies": "10.0.0.0/8"})
    trusted_app = create_app(trusted_settings)
    trusted_app.dependency_overrides[get_settings] = lambda: trusted_settings
    with TestClient(trusted_app, raise_server_exceptions=False, client=("10.0.0.5", 47001)) as trusted_client:
        response = trusted_client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
            headers={"X-Forwarded-For": "203.0.113.66, 198.51.100.7"},
        )
    assert response.status_code == 401
    entry = [a for a in _audit_actions(db) if a.action == "login_failed"][-1]
    assert entry.ip_address == "198.51.100.7"

    with TestClient(trusted_app, raise_server_exceptions=False, client=("198.51.100.30", 47002)) as untrusted_client:
        response = untrusted_client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
            headers={"X-Forwarded-For": "10.0.0.8"},
        )
    assert response.status_code == 401
    entry = [a for a in _audit_actions(db) if a.action == "login_failed"][-1]
    assert entry.ip_address == "198.51.100.30"


def test_multiple_ips_with_few_failures_do_not_lock_admin(app, db):
    user = make_user(db)
    for index in range(5):
        response = _login_from(app, f"198.51.100.{40 + index}", EMAIL, "WrongPassword!2026")
        assert response.status_code == 401
    db.expire_all()
    user = db.get(User, user.id)
    assert user.locked_until is None
    assert user.failed_login_count == 1
    success = _login_from(app, "198.51.100.60", EMAIL, PASSWORD)
    assert success.status_code == 200


def test_distributed_account_attack_uses_conservative_threshold(app, db):
    user = make_user(db)
    for index in range(9):
        response = _login_from(app, f"198.51.100.{100 + index}", EMAIL, "WrongPassword!2026")
        assert response.status_code == 401
    db.expire_all()
    assert db.get(User, user.id).locked_until is None
    threshold = _login_from(app, "198.51.100.200", EMAIL, "WrongPassword!2026")
    assert threshold.status_code == 429
    assert threshold.json()["error"]["code"] == "AUTH_LOCKED"
    blocked = _login_from(app, "198.51.100.201", EMAIL, PASSWORD)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "AUTH_LOCKED"
    db.expire_all()
    assert db.get(User, user.id).locked_until is not None
    assert [a.action for a in _audit_actions(db)].count("account_locked") == 1


def test_successful_login_clears_rate_limit_counters(app, db):
    make_user(db)
    with TestClient(app, raise_server_exceptions=False, client=("198.51.100.77", 48000)) as test_client:
        failed = test_client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "WrongPassword!2026"})
        assert failed.status_code == 401
        assert db.scalars(select(LoginRateLimit)).all()
        success = test_client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
        assert success.status_code == 200
    db.expire_all()
    assert db.scalars(select(LoginRateLimit)).all() == []


def test_unlock_after_lock_window_expiry(app, db):
    with TestClient(app, raise_server_exceptions=False, client=("198.51.100.88", 49000)) as test_client:
        for _ in range(5):
            response = test_client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
            )
        assert response.status_code == 429
        db.execute(
            text(
                "UPDATE login_rate_limits SET locked_until = now() - interval '1 second' "
                "WHERE scope = 'ip_account'"
            )
        )
        db.commit()
        after = test_client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
        )
    assert after.status_code == 401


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
