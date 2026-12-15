"""Worker heartbeat write + Docker healthcheck CLI."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from .db import connect

HEARTBEAT_KEY = "worker.heartbeat"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_heartbeat(database_url: str, *, poll_interval_seconds: int) -> None:
    payload = {
        "checked_at": utc_now_iso(),
        "status": "ok",
        "poll_interval_seconds": poll_interval_seconds,
        "worker_version": "1.0.0",
    }
    with connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, value, updated_by, updated_at)
                VALUES (%s, %s::jsonb, NULL, now())
                ON CONFLICT (key) DO UPDATE
                SET value = EXCLUDED.value, updated_at = now()
                """,
                (HEARTBEAT_KEY, json.dumps(payload)),
            )
        conn.commit()


def read_heartbeat(database_url: str) -> dict | None:
    with connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM app_settings WHERE key = %s", (HEARTBEAT_KEY,))
            row = cur.fetchone()
    if row is None:
        return None
    value = row[0]
    if isinstance(value, str):
        value = json.loads(value)
    return value


def heartbeat_is_fresh(heartbeat: dict | None, *, max_age_seconds: int, now: datetime | None = None) -> bool:
    if not heartbeat or "checked_at" not in heartbeat:
        return False
    try:
        checked_at = datetime.fromisoformat(str(heartbeat["checked_at"]).replace("Z", "+00:00"))
    except ValueError:
        return False
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    age = (current - checked_at).total_seconds()
    return 0 <= age <= max_age_seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check BacklinkPilot worker heartbeat")
    parser.add_argument("--max-age", type=int, default=60, help="Maximum heartbeat age in seconds")
    args = parser.parse_args(argv)

    from .config import ConfigError, WorkerConfig

    try:
        config = WorkerConfig.from_env()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    try:
        heartbeat = read_heartbeat(config.database_url)
    except Exception as exc:  # noqa: BLE001 - healthcheck must exit non-zero on any failure
        print(f"database error: {exc}", file=sys.stderr)
        return 1
    if heartbeat_is_fresh(heartbeat, max_age_seconds=args.max_age):
        print("worker heartbeat ok")
        return 0
    print("worker heartbeat missing or stale", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
