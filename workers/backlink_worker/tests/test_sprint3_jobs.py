import json
import unittest
import urllib.error

from backlink_worker.config import WorkerConfig
from backlink_worker.jobs import SUPPORTED_JOB_TYPES, call_internal_evaluate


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


def _cfg():
    return WorkerConfig.from_env({
        "DATABASE_URL": "postgresql+psycopg://u:p@postgres:5432/backlinkpilot",
        "APP_ENV": "development",
        "WORKER_POLL_INTERVAL_SECONDS": "5",
        "WORKER_CONCURRENCY": "1",
        "INTERNAL_API_TOKEN": "test-internal-token-0123456789abcdef",
        "API_INTERNAL_URL": "http://api:8101",
    })


class EvaluateJobTests(unittest.TestCase):
    def test_supported_job_types(self):
        self.assertIn("discover_run", SUPPORTED_JOB_TYPES)
        self.assertIn("fetch_evaluate_opportunity", SUPPORTED_JOB_TYPES)

    def test_call_internal_evaluate_success_and_request_shape(self):
        captured = []

        def opener(request, timeout=0):
            captured.append((request, timeout))
            body = json.dumps({"opportunity_id": "opp-1", "status": "evaluated", "error_code": None, "retryable": False}).encode()
            return _FakeResponse(200, body)

        result = call_internal_evaluate(_cfg(), "opp-1", force_fetch=True, opener=opener)
        self.assertTrue(result["ok"])
        request, timeout = captured[0]
        self.assertEqual(request.full_url, "http://api:8101/api/v1/internal/opportunities/opp-1/evaluate")
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("X-internal-token"), "test-internal-token-0123456789abcdef")
        self.assertEqual(json.loads(request.data.decode()), {"force_fetch": True})
        self.assertEqual(timeout, 180)

    def test_call_internal_evaluate_business_error_respects_retryable(self):
        def opener(request, timeout=0):
            body = json.dumps({"opportunity_id": "o", "status": "error", "error_code": "FETCH_TIMEOUT", "error_message": "slow", "retryable": True}).encode()
            return _FakeResponse(200, body)

        result = call_internal_evaluate(_cfg(), "o", opener=opener)
        self.assertFalse(result["ok"])
        self.assertTrue(result["retryable"])
        self.assertIn("FETCH_TIMEOUT", result["error"])

        def opener_permanent(request, timeout=0):
            body = json.dumps({"opportunity_id": "o", "status": "error", "error_code": "HTTP_403", "error_message": "blocked", "retryable": False}).encode()
            return _FakeResponse(200, body)

        result2 = call_internal_evaluate(_cfg(), "o", opener=opener_permanent)
        self.assertFalse(result2["ok"])
        self.assertFalse(result2["retryable"])

    def test_call_internal_evaluate_http_5xx_retryable_and_network_failure(self):
        def opener_500(request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 500, "err", {}, None)

        result = call_internal_evaluate(_cfg(), "o", opener=opener_500)
        self.assertFalse(result["ok"])
        self.assertTrue(result["retryable"])
        self.assertIn("API_HTTP_500", result["error"])

        def opener_401(request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 401, "unauthorized", {}, None)

        result2 = call_internal_evaluate(_cfg(), "o", opener=opener_401)
        self.assertFalse(result2["ok"])
        self.assertFalse(result2["retryable"])

        def opener_net(request, timeout=0):
            raise urllib.error.URLError("down")

        result3 = call_internal_evaluate(_cfg(), "o", opener=opener_net)
        self.assertFalse(result3["ok"])
        self.assertTrue(result3["retryable"])


if __name__ == "__main__":
    unittest.main()
