"""Sprint 5 E2E smoke against the running local stack (through the Web proxy).

Usage: python scripts/sprint5_e2e.py --base-url http://127.0.0.1:8100 \
    --email e2e@example.com --password "..." [--internal-token "..."]
Never prints passwords or tokens.
"""
from __future__ import annotations
import argparse, http.cookiejar, json, sys, urllib.error, urllib.request

class Client:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
    def cookie(self, name: str):
        for c in self.jar:
            if c.name == name:
                return c.value
        return None
    def request(self, method, path, *, json_body=None, headers=None, csrf=False):
        data = json.dumps(json_body).encode() if json_body is not None else None
        hdrs = {"Accept": "application/json"}
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        if csrf and self.cookie("bp_csrf"):
            hdrs["X-CSRF-Token"] = self.cookie("bp_csrf")
        req = urllib.request.Request(self.base_url + path, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8")
                try:
                    body = json.loads(raw) if raw else None
                except json.JSONDecodeError:
                    body = raw
                return resp.status, body, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                body = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                body = raw
            return exc.code, body, dict(exc.headers)

def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print(f"  OK  {msg}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8100")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--internal-token", default="")
    args = ap.parse_args()
    c = Client(args.base_url)
    print("1. Web proxy health")
    st, body, _ = c.request("GET", "/api/v1/health/ready")
    expect(st == 200 and body.get("checks", {}).get("database") == "ok", "GET /api/v1/health/ready via web proxy -> 200 database ok")
    print("2. Login + CSRF")
    st, body, _ = c.request("POST", "/api/v1/auth/login", json_body={"email": args.email, "password": args.password})
    expect(st == 200 and c.cookie("bp_session") and c.cookie("bp_csrf"), "login via web proxy -> 200 with cookies")
    print("3. Sprint 5 APIs")
    st, body, _ = c.request("GET", "/api/v1/dashboard/summary")
    expect(st == 200 and "verified_active_links" in body and "unread_notifications" in body, "GET /dashboard/summary -> 200 with Sprint 5 metrics")
    st, body, _ = c.request("GET", "/api/v1/backlinks?page=1&page_size=10")
    expect(st == 200 and isinstance(body.get("items"), list), "GET /backlinks -> 200 list")
    st, body, _ = c.request("GET", "/api/v1/notifications?page=1&page_size=10")
    expect(st == 200 and isinstance(body.get("items"), list), "GET /notifications -> 200 list")
    print("4. Internal workflow auth")
    st, body, _ = c.request("POST", "/api/v1/internal/workflows/wf05/enqueue-due-link-checks")
    expect(st == 401 and body.get("error", {}).get("code") == "INTERNAL_AUTH_FAILED", "WF-05 without token -> 401 INTERNAL_AUTH_FAILED")
    if args.internal_token:
        st, body, _ = c.request("POST", "/api/v1/internal/workflows/wf05/enqueue-due-link-checks", headers={"X-Internal-Token": args.internal_token})
        expect(st == 200 and body.get("workflow") == "wf05", "WF-05 with token -> 200 wf05")
        st, body, _ = c.request("GET", "/api/v1/internal/workflows/wf06/weekly-report", headers={"X-Internal-Token": args.internal_token})
        expect(st == 200 and body.get("workflow") == "wf06" and "discovery" in body, "WF-06 weekly report with token -> 200")
    print("5. Protected pages")
    for path in ("/dashboard", "/backlinks", "/notifications"):
        st, body, _ = c.request("GET", path)
        expect(st == 200, f"GET {path} (HTML) -> 200")
    print("SPRINT5_E2E_OK")
    return 0

if __name__ == "__main__":
    sys.exit(main())
