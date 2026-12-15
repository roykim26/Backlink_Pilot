"""Against-the-running-stack smoke test for BacklinkPilot API (stdlib only).

Usage:
  python scripts/smoke_test.py --base-url http://127.0.0.1:8101 \
      --email admin@example.com --password "<admin password>"

The script logs in, checks session + CSRF behaviour, creates and disables a
temporary viewer account, checks audit logs, then logs out. It never prints
passwords or tokens.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import random
import string
import sys
import urllib.error
import urllib.request
import uuid


class Client:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def cookie(self, name: str) -> str | None:
        for c in self.jar:
            if c.name == name:
                return c.value
        return None

    def request(self, method: str, path: str, *, json_body=None, headers=None, csrf: bool = False):
        url = self.base_url + path
        data = None
        hdrs = {"Accept": "application/json"}
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        if csrf:
            token = self.cookie("bp_csrf")
            if token:
                hdrs["X-CSRF-Token"] = token
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else None), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                body = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                body = raw
            return exc.code, body, dict(exc.headers)


def expect(cond: bool, message: str) -> None:
    if not cond:
        raise AssertionError(message)
    print(f"  OK  {message}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8101")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--skip-write", action="store_true", help="skip creating a temporary viewer account")
    args = ap.parse_args()

    c = Client(args.base_url)
    print("1. health endpoints")
    status, body, _ = c.request("GET", "/api/v1/health")
    expect(status == 200 and body.get("status") == "ok", "GET /api/v1/health -> 200 ok")
    status, body, _ = c.request("GET", "/api/v1/health/ready")
    expect(status == 200 and body.get("checks", {}).get("database") == "ok", "GET /api/v1/health/ready -> 200 database ok")

    print("2. login + cookies")
    status, body, headers = c.request("POST", "/api/v1/auth/login", json_body={"email": args.email, "password": args.password})
    expect(status == 200 and body.get("user", {}).get("email") == args.email.lower(), "POST /api/v1/auth/login -> 200")
    set_cookies = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
    expect(c.cookie("bp_session") is not None, "bp_session cookie issued")
    expect(c.cookie("bp_csrf") is not None, "bp_csrf cookie issued")
    expect("HttpOnly" in set_cookies, "Set-Cookie has HttpOnly attribute")

    status, body, _ = c.request("GET", "/api/v1/auth/me")
    expect(status == 200 and body.get("user", {}).get("email") == args.email.lower(), "GET /api/v1/auth/me -> 200")

    print("3. CSRF enforcement")
    status, body, _ = c.request("POST", "/api/v1/auth/logout")
    expect(status == 403 and body.get("error", {}).get("code") == "CSRF_INVALID", "POST /api/v1/auth/logout without CSRF -> 403 CSRF_INVALID")
    status, body, _ = c.request("POST", "/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong-token"})
    expect(status == 403, "POST /api/v1/auth/logout with wrong CSRF -> 403")

    print("4. RBAC + user lifecycle")
    status, body, _ = c.request("GET", "/api/v1/audit-logs?page_size=5")
    expect(status == 200 and isinstance(body.get("items"), list), "GET /api/v1/audit-logs (admin) -> 200")
    if not args.skip_write:
        suffix = uuid.uuid4().hex[:8]
        viewer_email = f"smoke-{suffix}@example.com"
        new_pw = "SmokeViewer#" + "".join(random.choice(string.ascii_letters + string.digits) for _ in range(10))
        status, body, _ = c.request("POST", "/api/v1/users", json_body={"email": viewer_email, "display_name": "Smoke Viewer", "role": "viewer", "password": new_pw}, csrf=True)
        expect(status == 201 and body.get("user", {}).get("role") == "viewer", "POST /api/v1/users (admin) -> 201 viewer created")
        viewer_id = body["user"]["id"]
        status, body, _ = c.request("PATCH", f"/api/v1/users/{viewer_id}", json_body={"is_active": False}, csrf=True)
        expect(status == 200 and body.get("is_active") is False, "PATCH /api/v1/users/{id} disable -> 200")

        # viewer must be rejected from admin endpoints
        v = Client(args.base_url)
        status, body, _ = v.request("POST", "/api/v1/auth/login", json_body={"email": viewer_email, "password": new_pw})
        expect(status == 401, "disabled viewer login -> 401")

    status, body, _ = c.request("GET", "/api/v1/audit-logs?action=login_success&page_size=5")
    expect(status == 200 and len(body.get("items", [])) >= 1, "audit log contains login_success")

    print("5. logout + session revocation")
    status, body, _ = c.request("POST", "/api/v1/auth/logout", csrf=True)
    expect(status == 200 or status == 204, "POST /api/v1/auth/logout with CSRF -> success")
    status, body, _ = c.request("GET", "/api/v1/auth/me")
    expect(status == 401, "GET /api/v1/auth/me after logout -> 401")

    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
