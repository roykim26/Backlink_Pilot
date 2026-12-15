"""BacklinkPilot worker entrypoint (Sprint 1: idle heartbeat loop only)."""

from __future__ import annotations

import logging
import signal
import threading
import time

from .config import ConfigError, WorkerConfig
from .db import connect
from .health import write_heartbeat

logger = logging.getLogger("backlink_worker")


def check_database(database_url: str) -> None:
    with connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()


def run_loop(stop_event: threading.Event, config: WorkerConfig) -> int:
    logger.info(
        "worker starting: env=%s poll=%ss concurrency=%s (Sprint 1 heartbeat-only mode; no discovery/fetch/AI/verify business)",
        config.app_env,
        config.poll_interval_seconds,
        config.concurrency,
    )
    while not stop_event.is_set():
        try:
            write_heartbeat(config.database_url, poll_interval_seconds=config.poll_interval_seconds)
            logger.debug("heartbeat written")
        except Exception:  # noqa: BLE001 - keep the worker alive and retry on the next tick
            logger.exception("worker tick failed; will retry")
        stop_event.wait(config.poll_interval_seconds)
    logger.info("worker stopped")
    return 0


def main() -> int:
    try:
        config = WorkerConfig.from_env()
    except ConfigError as exc:
        print(f"configuration error: {exc}")
        return 2

    logging.basicConfig(
        level=getattr(logging, config.log_level),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    try:
        check_database(config.database_url)
    except Exception:  # noqa: BLE001 - log and let the loop retry; compose depends_on waits for database health
        logger.exception("initial database check failed; the loop will keep retrying")

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("received signal %s, shutting down", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    return run_loop(stop_event, config)


if __name__ == "__main__":
    raise SystemExit(main())
