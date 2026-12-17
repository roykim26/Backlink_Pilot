from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.models import AuditLog
from tests.conftest import TEST_DATABASE_URL, make_user

API_DIR = Path(__file__).resolve().parents[1]
DOCKERFILE = API_DIR / "Dockerfile"
WRONG_PASSWORD = "WrongPassword!2026"
EMAIL = "admin@example.com"
PASSWORD = "StrongPass!2026"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _dockerfile_uvicorn_args() -> list[str]:
    cmd_line = next(line.strip() for line in DOCKERFILE.read_text(encoding="utf-8").splitlines() if line.strip().startswith("CMD "))
    cmd = json.loads(cmd_line[len("CMD "):])
    assert cmd[0] == "uvicorn"
    return cmd[1:]


@contextmanager
def _running_uvicorn(trusted_proxies: str, *, args: list[str] | None = None):
    port = _free_port()
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": TEST_DATABASE_URL,
            "APP_ENV": "test",
            "COOKIE_SECURE": "false",
            "TRUSTED_PROXIES": trusted_proxies,
            "PYTHONPATH": str(API_DIR),
            "PYTHONUTF8": "1",
        }
    )
    if args is None:
        args = _dockerfile_uvicorn_args()
    extra: list[str] = []
    index = 0
    while index < len(args):
        item = args[index]
        if item in {"--host", "--port"}:
            index += 2
            continue
        if item == "app.main:app":
            index += 1
            continue
        extra.append(item)
        index += 1
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), *extra]
    proc = subprocess.Popen(
        command,
        cwd=str(API_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    server_log: list[str] = []

    def _drain():
        assert proc.stdout is not None
        for line in proc.stdout:
            server_log.append(line)

    reader = threading.Thread(target=_drain, daemon=True)
    reader.start()
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        with httpx.Client(trust_env=False, timeout=2.0) as client:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"uvicorn exited early ({proc.returncode}): {''.join(server_log)[-2000:]}")
                try:
                    response = client.get(f"{base}/api/v1/health/ready")
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError(f"uvicorn did not become ready: {''.join(server_log)[-2000:]}")
        yield port, base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        if proc.stdout is not None:
            proc.stdout.close()


def _login(base: str, email: str, password: str, *, xff: str | None = None):
    headers = {"X-Forwarded-For": xff} if xff is not None else {}
    with httpx.Client(trust_env=False, timeout=20.0) as client:
        return client.post(f"{base}/api/v1/auth/login", json={"email": email, "password": password}, headers=headers)


def _last_login_failed_ip(db) -> str:
    db.expire_all()
    entry = db.scalars(
        select(AuditLog).where(AuditLog.action == "login_failed").order_by(AuditLog.created_at.desc())
    ).first()
    assert entry is not None
    return entry.ip_address


def test_dockerfile_entrypoint_is_the_verified_uvicorn_command():
    args = _dockerfile_uvicorn_args()
    assert "--no-proxy-headers" in args
    assert "--proxy-headers" not in args
    assert "--forwarded-allow-ips" not in args


def test_real_uvicorn_ignores_spoofed_xff_from_untrusted_peer(app, db):
    make_user(db)
    with _running_uvicorn("10.0.0.0/8") as (_, base):
        response = _login(base, EMAIL, WRONG_PASSWORD, xff="203.0.113.9")
    assert response.status_code == 401
    assert _last_login_failed_ip(db) == "127.0.0.1"


def test_real_uvicorn_trusted_peer_parses_from_right_and_ignores_forged_left(app, db):
    make_user(db)
    with _running_uvicorn("127.0.0.1/32, 10.0.0.0/8") as (_, base):
        assert _login(base, EMAIL, WRONG_PASSWORD, xff="203.0.113.66, 198.51.100.7").status_code == 401
        assert _last_login_failed_ip(db) == "198.51.100.7"

        assert _login(base, EMAIL, WRONG_PASSWORD, xff="203.0.113.66, 10.0.0.9").status_code == 401
        assert _last_login_failed_ip(db) == "203.0.113.66"

        assert _login(base, EMAIL, WRONG_PASSWORD, xff="1.2.3.4, 198.51.100.7, 10.0.0.9").status_code == 401
        assert _last_login_failed_ip(db) == "198.51.100.7"

        assert _login(base, EMAIL, WRONG_PASSWORD, xff="not-an-ip").status_code == 401
        assert _last_login_failed_ip(db) == "127.0.0.1"


def test_real_uvicorn_legacy_proxy_flags_allow_spoof_negative_control(app, db):
    """负控：旧启动参数确实让未认证直连伪造 XFF 成功进入审计（证明 P1-05 缺陷真实存在）。"""
    make_user(db)
    legacy = ["--proxy-headers", "--forwarded-allow-ips=*"]
    with _running_uvicorn("", args=legacy) as (_, base):
        response = _login(base, EMAIL, WRONG_PASSWORD, xff="203.0.113.9")
    assert response.status_code == 401
    assert _last_login_failed_ip(db) == "203.0.113.9"


def test_real_uvicorn_login_rate_limit_uses_resolved_peer_not_spoofed_xff(app, db):
    make_user(db)
    with _running_uvicorn("10.0.0.0/8") as (_, base):
        for index in range(20):
            response = _login(base, f"unknown{index}@example.com", WRONG_PASSWORD, xff=f"203.0.113.{index + 10}")
            assert response.status_code == 401, (index, response.text)
        blocked = _login(base, EMAIL, PASSWORD, xff="198.51.100.200")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    db.expire_all()
    failed = db.scalars(select(AuditLog).where(AuditLog.action == "login_failed")).all()
    assert len(failed) >= 20
    assert all(entry.ip_address == "127.0.0.1" for entry in failed)


class _NextLikeProxy:
    """模拟 Next.js rewrite 的 XFF 行为：头缺失时补写 socket 对端地址，已存在时原样透传。"""

    def __init__(self, api_port: int):
        self.api_port = api_port
        self.port = _free_port()
        proxy = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                headers = {key.lower(): value for key, value in self.headers.items() if key.lower() != "host"}
                headers.setdefault("x-forwarded-for", self.client_address[0])
                with httpx.Client(trust_env=False, timeout=20.0) as client:
                    upstream = client.post(
                        f"http://127.0.0.1:{proxy.api_port}{self.path}", content=body, headers=headers
                    )
                payload = upstream.content
                self.send_response(upstream.status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def open(self):
        self.thread.start()
        return self

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_web_forwarding_chain_uses_rightmost_untrusted_hop(app, db):
    make_user(db)
    with _running_uvicorn("127.0.0.1/32") as (api_port, _):
        proxy = _NextLikeProxy(api_port).open()
        try:
            base = f"http://127.0.0.1:{proxy.port}"
            # Caddy 已把真实客户端地址写入 XFF，Next 透传该头，API 仅信任 Web 对端（127.0.0.1）
            response = _login(base, EMAIL, WRONG_PASSWORD, xff="198.51.100.23")
            assert response.status_code == 401
            assert _last_login_failed_ip(db) == "198.51.100.23"

            # 头缺失时 Next 补写 socket 对端地址（本地即 127.0.0.1）
            response = _login(base, EMAIL, WRONG_PASSWORD)
            assert response.status_code == 401
            assert _last_login_failed_ip(db) == "127.0.0.1"
        finally:
            proxy.close()
