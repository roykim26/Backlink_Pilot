import unittest
from datetime import datetime, timedelta, timezone

from backlink_worker.config import ConfigError, WorkerConfig, normalize_database_url
from backlink_worker.health import heartbeat_is_fresh


class WorkerConfigTests(unittest.TestCase):
    def base_env(self):
        return {
            "DATABASE_URL": "postgresql+psycopg://u:p@postgres:5432/backlinkpilot",
            "APP_ENV": "production",
            "WORKER_POLL_INTERVAL_SECONDS": "5",
            "WORKER_CONCURRENCY": "1",
            "INTERNAL_API_TOKEN": "test-internal-token-0123456789abcdef",
            "API_INTERNAL_URL": "http://api:8101",
        }

    def test_normalize_database_url(self):
        self.assertEqual(normalize_database_url("postgresql+psycopg://u:p@h/db"), "postgresql://u:p@h/db")
        with self.assertRaises(ConfigError):
            normalize_database_url("sqlite:///x.db")

    def test_rejects_placeholders_and_bad_intervals(self):
        env = self.base_env()
        env["DATABASE_URL"] = "postgresql+psycopg://u:CHANGE_ME@h/db"
        with self.assertRaises(ConfigError):
            WorkerConfig.from_env(env)
        env = self.base_env()
        env["WORKER_POLL_INTERVAL_SECONDS"] = "0"
        with self.assertRaises(ConfigError):
            WorkerConfig.from_env(env)

    def test_rejects_automation_flags(self):
        for flag in ("AUTO_SUBMIT_ENABLED", "AUTO_REGISTER_ENABLED", "AUTO_EMAIL_ENABLED"):
            env = self.base_env()
            env[flag] = "true"
            with self.assertRaises(ConfigError):
                WorkerConfig.from_env(env)

    def test_parses_valid_config(self):
        cfg = WorkerConfig.from_env(self.base_env())
        self.assertEqual(cfg.poll_interval_seconds, 5)
        self.assertEqual(cfg.database_url, "postgresql://u:p@postgres:5432/backlinkpilot")

    def test_scheduler_interval_defaults_to_60_when_neither_variable_set(self):
        cfg = WorkerConfig.from_env(self.base_env())
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 60)
        self.assertEqual(cfg.scheduler_interval_seconds, 60)

    def test_new_scheduler_interval_takes_effect_without_legacy_warning(self):
        env = self.base_env()
        env["WORKFLOW_SCHEDULER_INTERVAL_SECONDS"] = "60"
        with self.assertNoLogs("backlink_worker.config", level="WARNING"):
            cfg = WorkerConfig.from_env(env)
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 60)

    def test_missing_new_scheduler_interval_falls_back_to_legacy_with_warning(self):
        env = self.base_env()
        env["LINK_SCHEDULER_INTERVAL_SECONDS"] = "3600"
        with self.assertLogs("backlink_worker.config", level="WARNING") as logs:
            cfg = WorkerConfig.from_env(env)
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 3600)
        message = "\n".join(logs.output)
        self.assertIn("LINK_SCHEDULER_INTERVAL_SECONDS", message)
        self.assertIn("deprecated", message)
        self.assertIn("effective scheduler interval=3600 seconds", message)
        self.assertIn("WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60", message)

    def test_new_scheduler_interval_wins_over_legacy_and_warns_legacy_ignored(self):
        env = self.base_env()
        env["WORKFLOW_SCHEDULER_INTERVAL_SECONDS"] = "60"
        env["LINK_SCHEDULER_INTERVAL_SECONDS"] = "3600"
        with self.assertLogs("backlink_worker.config", level="WARNING") as logs:
            cfg = WorkerConfig.from_env(env)
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 60)
        message = "\n".join(logs.output)
        self.assertIn("deprecated and ignored", message)
        self.assertIn("effective scheduler interval=60 seconds", message)

    def test_legacy_scheduler_interval_invalid_range_is_rejected(self):
        for bad in ("-1", "86401", "abc"):
            env = self.base_env()
            env["LINK_SCHEDULER_INTERVAL_SECONDS"] = bad
            with self.assertRaises(ConfigError):
                WorkerConfig.from_env(env)

    def test_legacy_scheduler_interval_zero_disables_scheduler(self):
        env = self.base_env()
        env["LINK_SCHEDULER_INTERVAL_SECONDS"] = "0"
        with self.assertLogs("backlink_worker.config", level="WARNING"):
            cfg = WorkerConfig.from_env(env)
        self.assertEqual(cfg.workflow_scheduler_interval_seconds, 0)


class HeartbeatTests(unittest.TestCase):
    def test_fresh_and_stale(self):
        now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
        fresh = {"checked_at": (now - timedelta(seconds=10)).isoformat()}
        stale = {"checked_at": (now - timedelta(seconds=120)).isoformat()}
        self.assertTrue(heartbeat_is_fresh(fresh, max_age_seconds=60, now=now))
        self.assertFalse(heartbeat_is_fresh(stale, max_age_seconds=60, now=now))
        self.assertFalse(heartbeat_is_fresh(None, max_age_seconds=60, now=now))
        self.assertFalse(heartbeat_is_fresh({"checked_at": "bogus"}, max_age_seconds=60, now=now))


if __name__ == "__main__":
    unittest.main()

class _FakeCursor:
    def __init__(self, log):
        self.log = log
        self.rowcount = 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.log.append((" ".join(sql.split()), params))


class _FakeConn:
    def __init__(self):
        self.log = []
        self.commits = 0

    def cursor(self):
        return _FakeCursor(self.log)

    def commit(self):
        self.commits += 1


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


class JobHandlingTests(unittest.TestCase):
    def test_fail_job_retries_with_exponential_backoff_then_fails(self):
        from backlink_worker.jobs import BACKOFF_BASE_SECONDS, fail_job

        conn = _FakeConn()
        self.assertEqual(
            fail_job(conn, {"id": "j1", "attempts": 1, "max_attempts": 3}, "boom", retryable=True, worker_id="w"),
            "retrying",
        )
        sql, params = conn.log[-1]
        self.assertIn("status = 'queued'", sql)
        self.assertEqual(params[0], BACKOFF_BASE_SECONDS)
        self.assertEqual(params[2], "j1")
        self.assertEqual(params[3], "w")

        conn = _FakeConn()
        self.assertEqual(
            fail_job(conn, {"id": "j1", "attempts": 3, "max_attempts": 3}, "boom", retryable=True, worker_id="w"),
            "failed",
        )
        sql, _ = conn.log[-1]
        self.assertIn("status = 'failed'", sql)

        conn = _FakeConn()
        self.assertEqual(
            fail_job(conn, {"id": "j1", "attempts": 1, "max_attempts": 3}, "permanent", retryable=False),
            "failed",
        )
        self.assertIn("status = 'failed'", conn.log[-1][0])

    def test_call_internal_execute_outcomes_and_headers(self):
        import io
        import json
        import urllib.error

        from backlink_worker.jobs import call_internal_execute

        cfg = WorkerConfig.from_env({
            "DATABASE_URL": "postgresql+psycopg://u:p@postgres:5432/backlinkpilot",
            "APP_ENV": "development",
            "WORKER_POLL_INTERVAL_SECONDS": "5",
            "WORKER_CONCURRENCY": "1",
            "INTERNAL_API_TOKEN": "test-internal-token-0123456789abcdef",
            "API_INTERNAL_URL": "http://api:8101",
        })
        captured = []

        def opener_ok_retryable(request, timeout=0):
            captured.append(request)
            body = json.dumps({"run_id": "abc", "status": "failed", "error_code": "SEARCH_RATE_LIMITED", "error_message": "slow down", "retryable": True}).encode()
            return _FakeResponse(200, body)

        res = call_internal_execute(cfg, "abc", opener=opener_ok_retryable)
        self.assertFalse(res["ok"])
        self.assertTrue(res["retryable"])
        self.assertIn("SEARCH_RATE_LIMITED", res["error"])
        req = captured[0]
        self.assertEqual(req.full_url, "http://api:8101/api/v1/internal/discovery-runs/abc/execute")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.headers["X-internal-token"], cfg.internal_api_token)

        res_ok = call_internal_execute(
            cfg,
            "abc",
            opener=lambda req, timeout=0: _FakeResponse(200, json.dumps({"status": "success", "error_code": None}).encode()),
        )
        self.assertTrue(res_ok["ok"])

        def opener_http_error(code):
            def _open(req, timeout=0):
                raise urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(b'{"error":{"code":"INTERNAL_AUTH_FAILED","message":"bad token"}}'))
            return _open

        res_401 = call_internal_execute(cfg, "abc", opener=opener_http_error(401))
        self.assertFalse(res_401["ok"])
        self.assertFalse(res_401["retryable"])
        self.assertIn("API_HTTP_401", res_401["error"])
        self.assertIn("INTERNAL_AUTH_FAILED", res_401["error"])

        res_503 = call_internal_execute(cfg, "abc", opener=opener_http_error(503))
        self.assertFalse(res_503["ok"])
        self.assertTrue(res_503["retryable"])

        def opener_network_error(req, timeout=0):
            raise urllib.error.URLError("connection refused")

        res_net = call_internal_execute(cfg, "abc", opener=opener_network_error)
        self.assertFalse(res_net["ok"])
        self.assertTrue(res_net["retryable"])
        self.assertIn("API_REQUEST_FAILED", res_net["error"])
