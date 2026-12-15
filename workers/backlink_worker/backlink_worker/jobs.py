"""Job queue consumer for the worker (Sprint 2: discover_run only).

The worker owns all external-facing work; the API stays network-light and
executes the discovery run through an internal endpoint authenticated with
X-Internal-Token. Jobs use FOR UPDATE SKIP LOCKED so multiple workers can
safely poll the same table.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from .config import WorkerConfig
from .db import connect

logger = logging.getLogger("backlink_worker.jobs")

SUPPORTED_JOB_TYPES = ("discover_run", "fetch_evaluate_opportunity", "check_link")
MAX_ERROR_LENGTH = 2000
JOB_TIMEOUT_SECONDS = 180
BACKOFF_BASE_SECONDS = 2
BACKOFF_MAX_SECONDS = 300


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def claim_next_job(
    conn,
    *,
    worker_id: str,
    lock_timeout_minutes: int = 10,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Atomically claim one runnable job, reclaiming stale locks past the timeout."""
    current = now or utc_now()
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH candidate AS (
                SELECT id
                FROM jobs
                WHERE job_type = ANY(%s)
                  AND (
                      (status = 'queued' AND scheduled_at <= %s)
                      OR (status = 'running' AND locked_at IS NOT NULL
                          AND locked_at <= %s - (%s * interval '1 minute'))
                  )
                ORDER BY priority ASC, scheduled_at ASC, created_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            UPDATE jobs j
            SET status = 'running',
                locked_at = %s,
                locked_by = %s,
                attempts = j.attempts + 1,
                updated_at = now()
            FROM candidate
            WHERE j.id = candidate.id
            RETURNING j.id, j.job_type, j.payload, j.attempts, j.max_attempts
            """,
            (list(SUPPORTED_JOB_TYPES), current, current, lock_timeout_minutes, current, worker_id),
        )
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    payload = _as_json(row[2]) or {}
    return {
        "id": row[0],
        "job_type": row[1],
        "payload": payload if isinstance(payload, dict) else {},
        "attempts": row[3],
        "max_attempts": row[4],
    }


def mark_job_succeeded(conn, job_id, *, worker_id: str | None = None) -> bool:
    with conn.cursor() as cur:
        if worker_id is None:
            cur.execute(
                "UPDATE jobs SET status = 'succeeded', locked_at = NULL, locked_by = NULL, last_error = NULL, updated_at = now() WHERE id = %s",
                (job_id,),
            )
        else:
            cur.execute(
                "UPDATE jobs SET status = 'succeeded', locked_at = NULL, locked_by = NULL, last_error = NULL, updated_at = now() WHERE id = %s AND status = 'running' AND locked_by = %s",
                (job_id, worker_id),
            )
        updated = cur.rowcount
    conn.commit()
    return updated > 0


def fail_job(
    conn,
    job: dict[str, Any],
    error_message: str,
    *,
    retryable: bool,
    worker_id: str | None = None,
) -> str:
    """Retry with exponential backoff, or mark failed when retries are exhausted/not allowed."""
    message = (error_message or "unknown error")[:MAX_ERROR_LENGTH]
    attempts = int(job.get("attempts", 1))
    max_attempts = int(job.get("max_attempts", 1))
    if retryable and attempts < max_attempts:
        delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS ** max(attempts, 1))
        with conn.cursor() as cur:
            if worker_id is None:
                cur.execute(
                    "UPDATE jobs SET status = 'queued', scheduled_at = now() + (%s * interval '1 second'), locked_at = NULL, locked_by = NULL, last_error = %s, updated_at = now() WHERE id = %s",
                    (delay, message, job["id"]),
                )
            else:
                cur.execute(
                    "UPDATE jobs SET status = 'queued', scheduled_at = now() + (%s * interval '1 second'), locked_at = NULL, locked_by = NULL, last_error = %s, updated_at = now() WHERE id = %s AND status = 'running' AND locked_by = %s",
                    (delay, message, job["id"], worker_id),
                )
        conn.commit()
        logger.warning("job %s retry scheduled in %ss (attempt %s/%s): %s", job["id"], delay, attempts, max_attempts, message)
        return "retrying"
    with conn.cursor() as cur:
        if worker_id is None:
            cur.execute(
                "UPDATE jobs SET status = 'failed', locked_at = NULL, locked_by = NULL, last_error = %s, updated_at = now() WHERE id = %s",
                (message, job["id"]),
            )
        else:
            cur.execute(
                "UPDATE jobs SET status = 'failed', locked_at = NULL, locked_by = NULL, last_error = %s, updated_at = now() WHERE id = %s AND status = 'running' AND locked_by = %s",
                (message, job["id"], worker_id),
            )
    conn.commit()
    logger.error("job %s failed: %s", job["id"], message)
    return "failed"


def call_internal_execute(
    config: WorkerConfig,
    run_id: str,
    *,
    opener: Callable[..., Any] | None = None,
    timeout: int = JOB_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Ask the API to execute a queued discovery run. Never raises."""
    opener = opener or urllib.request.urlopen
    url = f"{config.api_internal_url}/api/v1/internal/discovery-runs/{urllib.parse.quote(str(run_id), safe='')}/execute"
    request = urllib.request.Request(
        url,
        data=b"{}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": config.internal_api_token,
        },
    )
    status: int | None = None
    raw_body = b""
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            raw_body = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw_body = exc.read()
        except Exception:  # noqa: BLE001
            raw_body = b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "retryable": True, "error": f"API_REQUEST_FAILED: {exc}", "payload": None}

    payload: Any = None
    if raw_body:
        try:
            payload = json.loads(raw_body.decode("utf-8", errors="replace"))
        except ValueError:
            payload = None

    if status == 200 and isinstance(payload, dict):
        error_code = payload.get("error_code")
        if error_code:
            error_message = payload.get("error_message") or error_code
            return {
                "ok": False,
                "retryable": bool(payload.get("retryable", False)),
                "error": f"{error_code}: {error_message}",
                "payload": payload,
            }
        return {"ok": True, "retryable": False, "error": None, "payload": payload}

    retryable = bool(status and (status >= 500 or status in (408, 429)))
    detail = ""
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        detail = f": {payload['error'].get('code', '')} {payload['error'].get('message', '')}".rstrip()
    error = f"API_HTTP_{status}{detail}" if status is not None else "API_REQUEST_FAILED"
    return {"ok": False, "retryable": retryable, "error": error, "payload": payload if isinstance(payload, dict) else None}


def call_internal_evaluate(
    config: WorkerConfig,
    opportunity_id: str,
    *,
    force_fetch: bool = False,
    opener: Callable[..., Any] | None = None,
    timeout: int = JOB_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Ask the API to fetch and evaluate one opportunity. Never raises."""
    opener = opener or urllib.request.urlopen
    url = f"{config.api_internal_url}/api/v1/internal/opportunities/{urllib.parse.quote(str(opportunity_id), safe='')}/evaluate"
    request = urllib.request.Request(
        url,
        data=json.dumps({"force_fetch": bool(force_fetch)}).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": config.internal_api_token,
        },
    )
    status: int | None = None
    raw_body = b""
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            raw_body = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw_body = exc.read()
        except Exception:  # noqa: BLE001
            raw_body = b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "retryable": True, "error": f"API_REQUEST_FAILED: {exc}", "payload": None}

    payload: Any = None
    if raw_body:
        try:
            payload = json.loads(raw_body.decode("utf-8", errors="replace"))
        except ValueError:
            payload = None

    if status == 200 and isinstance(payload, dict):
        error_code = payload.get("error_code")
        if error_code:
            error_message = payload.get("error_message") or error_code
            return {
                "ok": False,
                "retryable": bool(payload.get("retryable", False)),
                "error": f"{error_code}: {error_message}",
                "payload": payload,
            }
        return {"ok": True, "retryable": False, "error": None, "payload": payload}

    retryable = bool(status and (status >= 500 or status in (408, 429)))
    detail = ""
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        detail = f": {payload['error'].get('code', '')} {payload['error'].get('message', '')}".rstrip()
    error = f"API_HTTP_{status}{detail}" if status is not None else "API_REQUEST_FAILED"
    return {"ok": False, "retryable": retryable, "error": error, "payload": payload if isinstance(payload, dict) else None}


def process_one_job(
    config: WorkerConfig,
    worker_id: str,
    *,
    opener: Callable[..., Any] | None = None,
) -> bool:
    """Claim and execute at most one job. Returns True when a job was processed."""
    with connect(config.database_url) as conn:
        job = claim_next_job(
            conn,
            worker_id=worker_id,
            lock_timeout_minutes=config.job_lock_timeout_minutes,
        )
    if job is None:
        return False

    job_id = job["id"]
    job_type = job["job_type"]
    payload = job["payload"]

    if job_type == "discover_run":
        target_id = payload.get("run_id")
        if not target_id:
            with connect(config.database_url) as conn:
                fail_job(
                    conn,
                    job,
                    "INVALID_JOB_PAYLOAD: job_type=discover_run missing run_id",
                    retryable=False,
                    worker_id=worker_id,
                )
            return True
        logger.info("processing job %s type=%s run_id=%s attempt=%s/%s", job_id, job_type, target_id, job["attempts"], job["max_attempts"])
        result = call_internal_execute(config, str(target_id), opener=opener)
    elif job_type == "fetch_evaluate_opportunity":
        target_id = payload.get("opportunity_id")
        if not target_id:
            with connect(config.database_url) as conn:
                fail_job(
                    conn,
                    job,
                    "INVALID_JOB_PAYLOAD: job_type=fetch_evaluate_opportunity missing opportunity_id",
                    retryable=False,
                    worker_id=worker_id,
                )
            return True
        logger.info("processing job %s type=%s opportunity_id=%s attempt=%s/%s", job_id, job_type, target_id, job["attempts"], job["max_attempts"])
        result = call_internal_evaluate(config, str(target_id), force_fetch=bool(payload.get("force_fetch")), opener=opener)
    elif job_type == "check_link":
        target_id = payload.get("backlink_id")
        if not target_id:
            with connect(config.database_url) as conn:
                fail_job(
                    conn,
                    job,
                    "INVALID_JOB_PAYLOAD: job_type=check_link missing backlink_id",
                    retryable=False,
                    worker_id=worker_id,
                )
            return True
        logger.info("processing job %s type=%s backlink_id=%s attempt=%s/%s", job_id, job_type, target_id, job["attempts"], job["max_attempts"])
        result = call_internal_check_link(config, str(target_id), opener=opener)
    else:
        with connect(config.database_url) as conn:
            fail_job(
                conn,
                job,
                f"INVALID_JOB_PAYLOAD: unsupported job_type={job_type}",
                retryable=False,
                worker_id=worker_id,
            )
        return True

    with connect(config.database_url) as conn:
        if result["ok"]:
            mark_job_succeeded(conn, job_id, worker_id=worker_id)
            logger.info("job %s succeeded (target %s)", job_id, target_id)
        else:
            fail_job(
                conn,
                job,
                str(result["error"]),
                retryable=bool(result["retryable"]),
                worker_id=worker_id,
            )
    return True


def _post_internal(
    config: WorkerConfig,
    path: str,
    body: bytes,
    *,
    opener: Callable[..., Any] | None = None,
    timeout: int = JOB_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    opener = opener or urllib.request.urlopen
    url = f"{config.api_internal_url}{path}"
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": config.internal_api_token,
        },
    )
    status: int | None = None
    raw_body = b""
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            raw_body = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw_body = exc.read()
        except Exception:  # noqa: BLE001
            raw_body = b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "retryable": True, "error": f"API_REQUEST_FAILED: {exc}", "payload": None}

    payload: Any = None
    if raw_body:
        try:
            payload = json.loads(raw_body.decode("utf-8", errors="replace"))
        except ValueError:
            payload = None
    if status == 200 and isinstance(payload, dict):
        error_code = payload.get("error_code")
        if error_code:
            error_message = payload.get("error_message") or error_code
            return {
                "ok": False,
                "retryable": bool(payload.get("retryable", False)),
                "error": f"{error_code}: {error_message}",
                "payload": payload,
            }
        return {"ok": True, "retryable": False, "error": None, "payload": payload}
    retryable = bool(status and (status >= 500 or status in (408, 429)))
    detail = ""
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        detail = f": {payload['error'].get('code', '')} {payload['error'].get('message', '')}".rstrip()
    error = f"API_HTTP_{status}{detail}" if status is not None else "API_REQUEST_FAILED"
    return {"ok": False, "retryable": retryable, "error": error, "payload": payload if isinstance(payload, dict) else None}


def call_internal_check_link(
    config: WorkerConfig,
    backlink_id: str,
    *,
    opener: Callable[..., Any] | None = None,
    timeout: int = JOB_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Ask the API to verify one backlink. Never raises."""
    path = f"/api/v1/internal/backlinks/{urllib.parse.quote(str(backlink_id), safe='')}/check"
    return _post_internal(config, path, b"{}", opener=opener, timeout=timeout)


def call_internal_workflow(
    config: WorkerConfig,
    workflow: str,
    *,
    opener: Callable[..., Any] | None = None,
    timeout: int = JOB_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Call an internal workflow endpoint (e.g. wf05/enqueue-due-link-checks). Never raises."""
    path = f"/api/v1/internal/workflows/{workflow.lstrip('/')}"
    return _post_internal(config, path, b"{}", opener=opener, timeout=timeout)
