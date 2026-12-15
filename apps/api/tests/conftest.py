from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parents[1]


def _derive_test_url() -> str:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    # 从仓库 .env 读取开发库地址，换成独立的 _test 库与本地端口
    env_path = REPO_ROOT / ".env"
    values: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    url = values.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("缺少 DATABASE_URL：请在仓库根创建 .env 或设置 TEST_DATABASE_URL")
    parts = urlsplit(url)
    host = "127.0.0.1" if parts.hostname in {"postgres", "localhost"} else parts.hostname
    port = values.get("POSTGRES_HOST_PORT", "5432")
    netloc = f"{parts.username}:{parts.password}@{host}:{port}" if parts.password else f"{parts.username}@{host}:{port}"
    return urlunsplit((parts.scheme, netloc, "/backlinkpilot_test", parts.query, parts.fragment))


TEST_DATABASE_URL = _derive_test_url()


def _ensure_test_database() -> None:
    dsn = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    parts = urlsplit(dsn)
    dbname = parts.path.lstrip("/")
    admin_dsn = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{dbname}"')
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")


_ensure_test_database()

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = os.environ.get("SECRET_KEY") or "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz"
os.environ["INTERNAL_API_TOKEN"] = os.environ.get("INTERNAL_API_TOKEN") or "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz"
os.environ["COOKIE_SECURE"] = "false"
os.environ["AUTO_SUBMIT_ENABLED"] = "false"
os.environ["AUTO_REGISTER_ENABLED"] = "false"
os.environ["AUTO_EMAIL_ENABLED"] = "false"

# .env 里若带有占位密钥，测试环境用上面的测试密钥覆盖（环境变量优先于 .env）

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    cfg = Config(str(API_DIR / "alembic.ini"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables(migrated_database):
    from app.db import get_engine
    from app.models import Base

    engine = get_engine()
    table_names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture(scope="session")
def app(migrated_database):
    from app.main import create_app

    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def db():
    from app.db import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def make_user(db, email: str = "admin@example.com", password: str = "StrongPass!2026", role: str = "admin", is_active: bool = True, must_change_password: bool = False):
    from app.models import User
    from app.security import hash_password

    user = User(
        email=email.lower(),
        password_hash=hash_password(password),
        display_name=email.split("@")[0],
        role=role,
        is_active=is_active,
        must_change_password=must_change_password,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def login(client: TestClient, email: str, password: str):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    token = response.json().get("csrf_token") if response.status_code == 200 else None
    return response, {"X-CSRF-Token": token} if token else {}

