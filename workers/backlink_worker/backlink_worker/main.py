"""BacklinkPilot worker entrypoint: heartbeat + job queue consumer."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time

from .config import ConfigError, WorkerConfig
from .db import connect
from .health import write_heartbeat
from .jobs import call_internal_workflow, process_one_job

logger = logging.getLogger("backlink_worker")

SCHEDULED_WORKFLOWS = (
    "wf01/run-scheduled",
    "wf02/run-scheduled",
    "wf03/run-scheduled",
    "wf04/run-scheduled",
    "wf05/run-scheduled",
    "wf06/run-scheduled",
)


def check_database(database_url: str) -> None:
    with connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()


def make_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"[:200]


def run_loop(stop_event: threading.Event, config: WorkerConfig) -> int:
    worker_id = make_worker_id()
    last_scheduler_run: float | None = None
    logger.info(
        "worker starting: env=%s poll=%ss concurrency=%s workflow_scheduler_interval=%ss worker_id=%s (jobs: discover_run, fetch_evaluate_opportunity, check_link)",
        config.app_env,
        config.poll_interval_seconds,
        config.concurrency,
        config.scheduler_interval_seconds,
        worker_id,
    )
    while not stop_event.is_set():
        if config.workflow_scheduler_interval_seconds > 0 and (
            last_scheduler_run is None
            or (time.monotonic() - last_scheduler_run) >= config.workflow_scheduler_interval_seconds
        ):
            last_scheduler_run = time.monotonic()
            for workflow_path in SCHEDULED_WORKFLOWS:
                try:
                    result = call_internal_workflow(config, workflow_path)
                    if result["ok"]:
                        payload = result.get("payload") or {}
                        if payload.get("executed"):
                            logger.info("scheduled %s done: execution_id=%s", workflow_path, payload.get("execution_id"))
                        else:
                            logger.debug("scheduled %s skipped: %s", workflow_path, payload.get("reason"))
                    else:
                        logger.warning("scheduled %s failed: %s", workflow_path, result["error"])
                except Exception:  # noqa: BLE001 - one workflow must never block the others or kill the worker
                    logger.exception("scheduled %s tick failed; will retry later", workflow_path)
        try:
            write_heartbeat(config.database_url, poll_interval_seconds=config.poll_interval_seconds)
            logger.debug("heartbeat written")
        except Exception:  # noqa: BLE001 - keep the worker alive and retry on the next tick
            logger.exception("heartbeat failed; will retry")
        try:
            for _ in range(config.concurrency):
                if stop_event.is_set():
                    break
                if not process_one_job(config, worker_id):
                    break
        except Exception:  # noqa: BLE001 - never let one tick kill the worker
            logger.exception("job processing tick failed; will retry")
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
