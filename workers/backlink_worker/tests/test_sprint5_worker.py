import json
import unittest
import urllib.error
from unittest import mock

from backlink_worker.config import ConfigError, WorkerConfig
from backlink_worker.jobs import (
    SUPPORTED_JOB_TYPES,
    call_internal_check_link,
    call_internal_workflow,
)


class _FakeResponse:
    def __init__(self, status, body=b""):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _env(**overrides):
    env = {
        "DATABASE_URL": "postgresql+psycopg://u:p@postgres:5432/backlinkpilot",
        "APP_ENV": "development",
        "WORKER_POLL_INTERVAL_SECONDS": "5",
        "WORKER_CONCURRENCY": "1",
        "INTERNAL_API_TOKEN": "test-internal-token-0123456789abcdef",
        "API_INTERNAL_URL": "http://api:8101",
    }
    env.update(overrides)
    return env


class Sprint5WorkerTests(unittest.TestCase):
    def test_check_link_job_type_and_scheduler_config(self):
        self.assertIn("check_link", SUPPORTED_JOB_TYPES)
        cfg = WorkerConfig.from_env(_env())
        self.assertEqual(cfg.scheduler_interval_seconds, 60)
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 60)
        cfg_new = WorkerConfig.from_env(_env(WORKFLOW_SCHEDULER_INTERVAL_SECONDS="30", LINK_SCHEDULER_INTERVAL_SECONDS="3600"))
        self.assertEqual(cfg_new.scheduler_interval_seconds, 30)
        cfg_legacy = WorkerConfig.from_env(_env(LINK_SCHEDULER_INTERVAL_SECONDS="120"))
        self.assertEqual(cfg_legacy.scheduler_interval_seconds, 120)
        cfg_off = WorkerConfig.from_env(_env(WORKFLOW_SCHEDULER_INTERVAL_SECONDS="0"))
        self.assertEqual(cfg_off.scheduler_interval_seconds, 0)
        cfg_off_legacy = WorkerConfig.from_env(_env(LINK_SCHEDULER_INTERVAL_SECONDS="0"))
        self.assertEqual(cfg_off_legacy.scheduler_interval_seconds, 0)
        with self.assertRaises(ConfigError):
            WorkerConfig.from_env(_env(WORKFLOW_SCHEDULER_INTERVAL_SECONDS="999999"))
        with self.assertRaises(ConfigError):
            WorkerConfig.from_env(_env(WORKFLOW_SCHEDULER_INTERVAL_SECONDS="abc"))

    def test_call_internal_check_link_shape_and_success(self):
        captured = []

        def opener(request, timeout=0):
            captured.append((request, timeout))
            body = json.dumps({"backlink_id": "b-1", "status": "ok", "link_status": "active", "error_code": None, "retryable": False}).encode()
            return _FakeResponse(200, body)

        result = call_internal_check_link(WorkerConfig.from_env(_env()), "b-1", opener=opener)
        self.assertTrue(result["ok"])
        request, timeout = captured[0]
        self.assertEqual(request.full_url, "http://api:8101/api/v1/internal/backlinks/b-1/check")
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("X-internal-token"), "test-internal-token-0123456789abcdef")
        self.assertEqual(timeout, 180)

    def test_call_internal_check_link_errors_respect_retryable(self):
        def opener_business(request, timeout=0):
            body = json.dumps({"backlink_id": "b-1", "status": "error", "error_code": "FETCH_TIMEOUT", "error_message": "slow", "retryable": True}).encode()
            return _FakeResponse(200, body)

        result = call_internal_check_link(WorkerConfig.from_env(_env()), "b-1", opener=opener_business)
        self.assertFalse(result["ok"])
        self.assertTrue(result["retryable"])
        self.assertIn("FETCH_TIMEOUT", result["error"])

        def opener_500(request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 500, "err", {}, None)

        result2 = call_internal_check_link(WorkerConfig.from_env(_env()), "b-1", opener=opener_500)
        self.assertFalse(result2["ok"])
        self.assertTrue(result2["retryable"])
        self.assertIn("API_HTTP_500", result2["error"])

        def opener_404(request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 404, "missing", {}, None)

        result3 = call_internal_check_link(WorkerConfig.from_env(_env()), "b-1", opener=opener_404)
        self.assertFalse(result3["ok"])
        self.assertFalse(result3["retryable"])

    def test_call_internal_workflow_path_and_failure(self):
        captured = []

        def opener(request, timeout=0):
            captured.append(request)
            body = json.dumps({"workflow": "wf05", "eligible_count": 1, "enqueued_count": 1, "enqueued": [], "skipped": []}).encode()
            return _FakeResponse(200, body)

        result = call_internal_workflow(WorkerConfig.from_env(_env()), "wf05/enqueue-due-link-checks", opener=opener)
        self.assertTrue(result["ok"])
        self.assertEqual(result["payload"]["enqueued_count"], 1)
        self.assertEqual(captured[0].full_url, "http://api:8101/api/v1/internal/workflows/wf05/enqueue-due-link-checks")

        def opener_bad(request, timeout=0):
            raise urllib.error.URLError("down")

        result2 = call_internal_workflow(WorkerConfig.from_env(_env()), "wf05/enqueue-due-link-checks", opener=opener_bad)
        self.assertFalse(result2["ok"])
        self.assertTrue(result2["retryable"])

    def test_scheduler_tick_runs_all_workflows_and_isolates_failures(self):
        from backlink_worker import main as worker_main

        class StopAfterFirstWait:
            def __init__(self):
                self.waits = 0
            def is_set(self):
                return self.waits >= 1
            def wait(self, timeout):
                self.waits += 1
                return True

        cfg = WorkerConfig.from_env(_env())
        calls = []

        def fake_call(config, workflow_path):
            calls.append(workflow_path)
            if workflow_path == "wf02/run-scheduled":
                raise RuntimeError("boom")
            if workflow_path == "wf03/run-scheduled":
                return {"ok": False, "error": "API_HTTP_500"}
            return {"ok": True, "payload": {"executed": True, "execution_id": "e-1"}}

        with mock.patch.object(worker_main, "write_heartbeat", return_value=None), \
             mock.patch.object(worker_main, "process_one_job", return_value=False), \
             mock.patch.object(worker_main, "call_internal_workflow", side_effect=fake_call):
            self.assertEqual(worker_main.run_loop(StopAfterFirstWait(), cfg), 0)
        self.assertEqual(
            calls,
            [
                "wf01/run-scheduled",
                "wf02/run-scheduled",
                "wf03/run-scheduled",
                "wf04/run-scheduled",
                "wf05/run-scheduled",
                "wf06/run-scheduled",
            ],
        )

        cfg_off = WorkerConfig.from_env(_env(WORKFLOW_SCHEDULER_INTERVAL_SECONDS="0"))
        with mock.patch.object(worker_main, "write_heartbeat", return_value=None), \
             mock.patch.object(worker_main, "process_one_job", return_value=False), \
             mock.patch.object(worker_main, "call_internal_workflow") as wf_mock3:
            self.assertEqual(worker_main.run_loop(StopAfterFirstWait(), cfg_off), 0)
            wf_mock3.assert_not_called()


if __name__ == "__main__":
    unittest.main()
