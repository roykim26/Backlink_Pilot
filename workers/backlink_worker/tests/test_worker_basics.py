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
