#!/usr/bin/env python3
"""BacklinkPilot 本地端到端走查脚本（仅使用 Python 标准库）。

走查链路：
  登录与会话 -> CSRF 负控 -> 关键词增改查 -> seed 发现（Worker）-> 自动抓取评估
  -> 人工核验/审核通过 -> 申请草稿/编辑/提交审核/批准/人工提交/记录反馈
  -> 登记外链/异步验证/验证历史 -> 仪表盘/通知/审计/受保护页面检查

仅面向本地环境，不用于生产。默认连接 http://127.0.0.1:8100（Next.js 反向代理到 API）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


class HttpResult:
    def __init__(self, status: int, body: Any, headers: dict[str, str]):
        self.status = status
        self.body = body
        self.headers = headers


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


class Client:
    def __init__(self, base_url: str, *, follow_redirects: bool = True):
        self.base_url = base_url.rstrip("/")
        self.jar = CookieJar()
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)]
        if not follow_redirects:
            handlers.append(_NoRedirect())
        self.opener = urllib.request.build_opener(*handlers)
        self.csrf: str | None = None

    def cookie(self, name: str) -> str | None:
        for c in self.jar:
            if c.name == name:
                return c.value
        return None

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any | None = None,
        csrf: bool = False,
        headers: dict[str, str] | None = None,
        raw: bool = False,
        timeout: float = 120.0,
    ) -> HttpResult:
        url = self.base_url + path
        data = None
        req_headers = {"Accept": "application/json"}
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        if csrf:
            token = self.cookie("bp_csrf") or self.csrf
            if token:
                req_headers["X-CSRF-Token"] = token
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            resp = self.opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            resp = exc
        status = resp.status
        raw_bytes = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        if raw:
            body: Any = raw_bytes.decode("utf-8", errors="replace")
        else:
            text = raw_bytes.decode("utf-8", errors="replace")
            try:
                body = json.loads(text) if text else None
            except json.JSONDecodeError:
                body = text
        if method == "GET" and not raw:
            pass
        return HttpResult(status, body, resp_headers)

    def get(self, path: str, **kw) -> HttpResult:
        return self.request("GET", path, **kw)

    def post(self, path: str, json_body: Any | None = None, **kw) -> HttpResult:
        return self.request("POST", path, json_body=json_body, **kw)

    def patch(self, path: str, json_body: Any | None = None, **kw) -> HttpResult:
        return self.request("PATCH", path, json_body=json_body, **kw)

    def delete(self, path: str, **kw) -> HttpResult:
        return self.request("DELETE", path, **kw)


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def expect_status(result: HttpResult, status: int, label: str) -> None:
    if result.status != status:
        raise AssertionError(f"{label}: 期望 HTTP {status}，实际 {result.status}，响应={result.body!r}")


def error_code(result: HttpResult) -> str | None:
    if isinstance(result.body, dict):
        err = result.body.get("error")
        if isinstance(err, dict):
            return err.get("code")
    return None


def read_env_value(path: str, key: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
    except OSError:
        return None
    return None


def wait_until(description: str, timeout: float, interval: float, fn):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = fn()
        if last is not None:
            return last
        time.sleep(interval)
    raise AssertionError(f"等待超时（{timeout:.0f}s）：{description}，最后结果={last!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description="BacklinkPilot 本地端到端走查")
    parser.add_argument("--base-url", default=os.environ.get("BP_BASE_URL", "http://127.0.0.1:8100"))
    parser.add_argument("--email", default=os.environ.get("BP_E2E_EMAIL", "e2e-local@example.com"))
    parser.add_argument("--password", default=os.environ.get("BP_E2E_PASSWORD", ""))
    parser.add_argument("--target-url", default=os.environ.get("BP_E2E_TARGET_URL", "https://shikakucheck.com/"))
    parser.add_argument("--discovery-url", default=os.environ.get("BP_E2E_DISCOVERY_URL", "https://example.com/"))
    parser.add_argument("--verify-referring-url", default=os.environ.get("BP_E2E_VERIFY_REFERRING_URL", "https://www.iana.org/domains/reserved"))
    parser.add_argument("--verify-target-url", default=os.environ.get("BP_E2E_VERIFY_TARGET_URL", "https://www.iana.org/domains/reserved"))
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    if not args.password:
        print("缺少 E2E 管理员密码：请通过 --password 或 BP_E2E_PASSWORD 提供", file=sys.stderr)
        return 2

    client = Client(args.base_url)

    def step(name: str) -> None:
        print(f"[STEP] {name}")

    def ok(detail: str) -> None:
        print(f"[ OK ] {detail}")

    # 1. 健康检查
    step("健康检查与未认证拦截")
    r = client.get("/api/v1/health")
    expect_status(r, 200, "health")
    ok("GET /api/v1/health -> 200")
    r = client.get("/api/v1/health/ready")
    expect_status(r, 200, "ready")
    ok("GET /api/v1/health/ready -> 200")
    r = client.get("/api/v1/opportunities")
    expect_status(r, 401, "未登录访问 opportunities")
    ok("未登录 GET /api/v1/opportunities -> 401")

    # 2. 登录
    step("管理员登录与 CSRF 负控")
    r = client.post("/api/v1/auth/login", {"email": args.email, "password": args.password})
    expect_status(r, 200, "登录")
    expect(client.cookie("bp_session") is not None, "登录后应设置 bp_session Cookie")
    expect(client.cookie("bp_csrf") is not None, "登录后应设置 bp_csrf Cookie")
    client.csrf = r.body.get("csrf_token") if isinstance(r.body, dict) else None
    user = r.body.get("user", {})
    expect(user.get("email") == args.email, "登录响应用户邮箱不匹配")
    ok(f"登录成功：{user.get('email')}（role={user.get('role')}）")
    r = client.get("/api/v1/auth/me")
    expect_status(r, 200, "auth/me")
    ok("GET /api/v1/auth/me -> 200")

    r = client.post("/api/v1/keywords", {"keyword": "CSRF 负控不应写入", "language": "en", "country_code": "US"})
    expect_status(r, 403, "缺少 CSRF 头的写请求")
    ok(f"缺少 CSRF 头的写请求被拒绝 -> 403（{error_code(r)}）")

    # 3. 关键词
    step("关键词新增/重复冲突/修改/停用")
    keyword_text = "local e2e walkthrough resources"
    r = client.get("/api/v1/keywords?q=" + urllib.parse.quote(keyword_text) + "&page_size=100")
    expect_status(r, 200, "检索关键词")
    existing = [k for k in r.body.get("items", []) if k.get("keyword") == keyword_text and k.get("language") == "en" and k.get("country_code") == "US"]
    if existing:
        keyword = existing[0]
        ok(f"复用已存在的关键词 {keyword['id']}")
    else:
        r = client.post("/api/v1/keywords", {"keyword": keyword_text, "language": "en", "country_code": "US", "category": "resource_page", "run_frequency": "manual", "priority": 50, "notes": "local e2e walkthrough"}, csrf=True)
        expect_status(r, 201, "创建关键词")
        keyword = r.body
        ok(f"创建关键词 {keyword['id']}")
    r = client.post("/api/v1/keywords", {"keyword": keyword_text, "language": "en", "country_code": "US"}, csrf=True)
    expect_status(r, 409, "重复关键词应冲突")
    expect(error_code(r) == "KEYWORD_EXISTS", f"重复关键词错误码应为 KEYWORD_EXISTS，实际 {error_code(r)}")
    ok("重复关键词 -> 409 KEYWORD_EXISTS")
    r = client.patch(f"/api/v1/keywords/{keyword['id']}", {"priority": 55, "notes": "local e2e walkthrough updated"}, csrf=True)
    expect_status(r, 200, "修改关键词")
    expect(r.body.get("priority") == 55, "关键词优先级未更新")
    ok("修改关键词优先级 -> 200")

    # 4. 发现任务（seed）
    step("发起 seed 发现任务并等待 Worker 执行")
    r = client.post(
        "/api/v1/discovery-runs",
        {
            "provider": "seed",
            "keyword_id": keyword["id"],
            "seed_urls": [args.discovery_url],
            "max_items": 5,
        },
        csrf=True,
    )
    expect_status(r, 202, "创建 seed 发现任务")
    run = r.body
    expect(run.get("status") in {"queued", "running", "success"}, f"发现任务初始状态异常：{run.get('status')}")
    run_id = run["id"]
    ok(f"发现任务已创建：{run_id} status={run.get('status')}")

    def run_done():
        resp = client.get(f"/api/v1/discovery-runs/{run_id}")
        if resp.status != 200:
            return None
        body = resp.body
        if body.get("status") in {"success", "failed"}:
            return body
        return None

    finished = wait_until(f"发现任务 {run_id} 完成", args.timeout, 1.0, run_done)
    expect(finished["status"] == "success", f"发现任务失败：{finished.get('error_message')}")
    expect(int(finished.get("found_count") or 0) >= 1, "发现任务 found_count 应 >= 1")
    ok(f"发现任务完成：found={finished.get('found_count')} new={finished.get('new_count')} dup={finished.get('duplicate_count')}")

    # 重复执行同 URL 应立即去重
    r = client.post(
        "/api/v1/discovery-runs",
        {"provider": "seed", "keyword_id": keyword["id"], "seed_urls": [args.discovery_url], "max_items": 5},
        csrf=True,
    )
    expect_status(r, 202, "重复发现任务")
    run2_id = r.body["id"]
    finished2 = wait_until(
        f"重复发现任务 {run2_id} 完成",
        args.timeout,
        1.0,
        lambda: (lambda x: x.body if x.status == 200 and x.body.get("status") in {"success", "failed"} else None)(client.get(f"/api/v1/discovery-runs/{run2_id}")),
    )
    expect(finished2["status"] == "success", f"重复发现任务失败：{finished2.get('error_message')}")
    expect(int(finished2.get("new_count") or 0) == 0, f"重复 URL 不应新建机会，实际 new_count={finished2.get('new_count')}")
    expect(int(finished2.get("duplicate_count") or 0) >= 1, "重复 URL 应计入 duplicate_count")
    ok(f"相同 URL 重复发现去重生效：new={finished2.get('new_count')} dup={finished2.get('duplicate_count')}")

    # 找到机会
    normalized = args.discovery_url
    normalized_key = normalized.rstrip("/")
    r = client.get("/api/v1/opportunities?page_size=100&q=" + urllib.parse.quote(normalized_key))
    expect_status(r, 200, "查询机会")
    matched = [o for o in r.body.get("items", []) if str(o.get("normalized_url") or "").rstrip("/") == normalized_key]
    expect(len(matched) == 1, f"应只存在一个规范化 URL 的机会，实际 {len(matched)}")
    opportunity = matched[0]
    opportunity_id = opportunity["id"]
    ok(f"机会已发现：{opportunity_id} discovery_source={opportunity.get('discovery_source')}")

    # 5. 等待自动抓取评估完成
    step("等待机会抓取评估完成")

    def evaluated():
        resp = client.get(f"/api/v1/opportunities/{opportunity_id}")
        if resp.status != 200:
            return None
        body = resp.body
        if body.get("page_status") in {"fetched", "inaccessible", "blocked"} and (body.get("quality_score") is not None or body.get("hard_block_reason")):
            return body
        if body.get("page_status") == "inaccessible" and body.get("risk_flags"):
            return body
        return None

    try:
        detail = wait_until("机会抓取评估完成", min(args.timeout, 120.0), 1.0, evaluated)
    except AssertionError:
        r = client.get(f"/api/v1/opportunities/{opportunity_id}")
        detail = r.body
        raise
    expect(detail.get("page_status") == "fetched", f"机会页面应抓取成功，实际 page_status={detail.get('page_status')} risk_flags={detail.get('risk_flags')}")
    expect(detail.get("quality_score") is not None, "规则评分应已生成")
    ok(
        f"抓取评估完成：title={detail.get('page_title')!r} page_status={detail.get('page_status')} "
        f"quality_score={detail.get('quality_score')} review_status={detail.get('review_status')} "
        f"free={detail.get('free_status')} exchange={detail.get('exchange_status')} automation={detail.get('automation_policy')}"
    )
    expect(len(detail.get("snapshots") or []) >= 1, "应存在页面快照")
    expect(len(detail.get("discoveries") or []) >= 1, "应存在发现记录（来源可追溯）")
    expect(detail.get("discovery_query") == keyword_text, f"机会应记录来源关键词，实际 {detail.get('discovery_query')!r}")
    ok("来源证据/关键词/页面快照均可追溯")

    # 6. 人工核验与审核通过
    step("人工核验（免费/无交换/自动化策略）并审核通过")
    r = client.post(
        f"/api/v1/opportunities/{opportunity_id}/verify",
        {
            "free_status": "free",
            "exchange_status": "no_exchange",
            "automation_policy": "manual_only",
            "submission_method": "form",
            "note": "本地走查：人工确认该页免费、无链接交换要求、仅手工提交",
        },
        csrf=True,
    )
    expect_status(r, 200, "机会人工核验")
    ok("人工核验已记录")
    r = client.post(
        f"/api/v1/opportunities/{opportunity_id}/approve",
        {"note": "本地走查：核验通过，批准进入申请准备"},
        csrf=True,
    )
    expect_status(r, 200, "审核通过")
    expect(r.body.get("review_status") == "approved", f"审核后状态应为 approved，实际 {r.body.get('review_status')}")
    ok("opportunity 审核通过 review_status=approved")

    # 7. 申请工作流
    step("申请草稿→编辑→就绪→批准→人工提交→记录反馈")
    r = client.post(
        "/api/v1/submissions",
        {
            "opportunity_id": opportunity_id,
            "language": "en",
            "submission_method": "form_manual",
            "target_submission_url": args.discovery_url,
            "contact_name": "Local Walkthrough",
            "contact_email": "local-e2e@example.com",
        },
        csrf=True,
    )
    existing_sub_str = None
    if r.status in {400, 409}:
        # 可能已存在既有申请（走查重复运行时）
        rlist = client.get("/api/v1/submissions?page_size=100")
        expect_status(rlist, 200, "查询已有申请")
        existing_subs = [s for s in rlist.body.get("items", []) if s.get("opportunity_id") == opportunity_id]
        if existing_subs:
            existing_sub_str = existing_subs[0]["id"]
        else:
            raise AssertionError(f"创建申请失败：{r.status} {r.body!r}")
    if existing_sub_str is not None:
        submission_id = existing_sub_str
        r = client.get(f"/api/v1/submissions/{submission_id}")
        expect_status(r, 200, "读取已有申请")
        detail_sub = r.body
        ok(f"复用已有申请 {submission_id} status={detail_sub.get('submission_status')}")
        if detail_sub.get("submission_status") == "accepted":
            expect(detail_sub.get("approved_by") is not None and detail_sub.get("submitted_by") is not None, "已接受申请应保留批准与提交记录")
            expect(detail_sub.get("response_status") == "accepted", "已接受申请 response_status 应为 accepted")
            ok("既有申请已完成草稿→就绪→批准→提交→反馈全流程（幂等跳过重复操作）")
        else:
            raise AssertionError(f"既有申请处于未完成状态 {detail_sub.get('submission_status')}，请先人工核查或清理本地测试数据")
    else:
        expect_status(r, 201, "创建申请草稿")
        submission = r.body
        submission_id = submission["id"]
        expect(submission.get("submission_status") == "draft", "新申请应为 draft")
        expect(len(submission.get("revisions") or []) == 1, "新申请应生成 1 条模板版本")
        ok(f"创建申请草稿 {submission_id}（revisions={len(submission.get('revisions') or [])}）")

        r = client.patch(
            f"/api/v1/submissions/{submission_id}",
            {
                "subject": "Resource suggestion for example.com",
                "message_body": "Hello, we would like to suggest ShikakuCheck (https://shikakucheck.com/) as a free resource for this page. This message is prepared for manual review only; no automatic submission is performed.",
            },
            csrf=True,
        )
        expect_status(r, 200, "编辑申请草稿")
        ok("编辑申请草稿（生成新修订版本）")

        r = client.post(
            f"/api/v1/submissions/{submission_id}/ready",
            {"content_reviewed": True, "target_entry_verified": True, "rules_confirmed": True, "note": "本地走查：内容与规则已核对"},
            csrf=True,
        )
        expect_status(r, 200, f"申请进入待批准（{r.body!r}）")
        expect(r.body.get("submission_status") == "ready", f"申请状态应为 ready，实际 {r.body.get('submission_status')}")
        ok("申请进入待批准 ready")

        r = client.post(
            f"/api/v1/submissions/{submission_id}/approve",
            {"confirm_rules": True, "note": "本地走查：确认人工提交，不自动发送"},
            csrf=True,
        )
        expect_status(r, 200, "申请批准")
        expect(r.body.get("approved_at") is not None, "批准后应写入 approved_at")
        ok("申请已批准（approved_by/approved_at 已记录）")

        r = client.post(
            f"/api/v1/submissions/{submission_id}/mark-submitted",
            {
                "operator_confirmed": True,
                "evidence_urls": [args.discovery_url],
                "execution_note": "本地走查：人工确认仅模拟执行提交记录，未向第三方真实发送",
            },
            csrf=True,
        )
        expect_status(r, 200, f"标记已提交（{r.body!r}）")
        expect(r.body.get("submission_status") in {"submitted", "pending"}, f"标记提交后状态异常：{r.body.get('submission_status')}")
        ok(f"申请已标记提交 submission_status={r.body.get('submission_status')}")

        r = client.post(
            f"/api/v1/submissions/{submission_id}/record-response",
            {"response_status": "accepted", "response_note": "本地走查：记录第三方同意收录的模拟反馈"},
            csrf=True,
        )
        expect_status(r, 200, f"记录反馈（{r.body!r}）")
        expect(r.body.get("response_status") == "accepted", f"反馈状态应为 accepted，实际 {r.body.get('response_status')}")
        expect(r.body.get("submission_status") == "accepted", f"申请状态应为 accepted，实际 {r.body.get('submission_status')}")
        ok("已记录反馈 accepted，申请状态 accepted")

    # 8. 外链台账
    step("登记外链→触发验证→验证历史")
    # 说明：example.com 当前页面已不含外链，因此正向外链验证改用公开且稳定含内部链接的 IANA 页面，
    # 仅用于本地验证「抓取页面→匹配目标链接→判定 active/indexable」能力，不代表真实外链提交。
    referring_url = args.verify_referring_url
    target_link = args.verify_target_url
    r = client.get("/api/v1/backlinks?page_size=100&opportunity_id=" + opportunity_id)
    expect_status(r, 200, "查询已有外链")
    existing_links = [
        item for item in r.body.get("items", [])
        if item.get("referring_page_url") == referring_url and item.get("target_url") == target_link
    ]
    if existing_links:
        backlink = existing_links[0]
        ok(f"复用已存在外链 {backlink['id']} status={backlink.get('link_status')}")
    else:
        r = client.post(
            "/api/v1/backlinks",
            {
                "opportunity_id": opportunity_id,
                "submission_id": submission_id,
                "referring_page_url": referring_url,
                "target_url": target_link,
                "anchor_text": "Reserved Domains",
                "rel_values": [],
                "notes": "本地走查样本：仅验证既有页面链接检测能力，不代表实际外链提交",
            },
            csrf=True,
        )
        expect_status(r, 201, "登记外链")
        backlink = r.body
        expect(backlink.get("link_status") == "uncertain" and backlink.get("indexability") == "unknown", "新登记外链初始状态不正确")
        ok(f"登记外链 {backlink['id']} 初始状态 status={backlink.get('link_status')} indexability={backlink.get('indexability')}")
    backlink_id = backlink["id"]

    checks_before_resp = client.get(f"/api/v1/backlinks/{backlink_id}/checks")
    expect_status(checks_before_resp, 200, "读取验证历史基线")
    baseline_checks = int(checks_before_resp.body.get("total") or 0)
    r = client.post(f"/api/v1/backlinks/{backlink_id}/check", csrf=True)
    expect_status(r, 202, "触发外链验证")
    ok(f"外链验证任务已入队：{r.body.get('job_id')}")

    def check_done():
        resp = client.get(f"/api/v1/backlinks/{backlink_id}")
        checks = client.get(f"/api/v1/backlinks/{backlink_id}/checks")
        if resp.status == 200 and checks.status == 200 and int(checks.body.get("total") or 0) > baseline_checks:
            return (resp.body, checks.body)
        return None

    backlink_after, checks = wait_until("外链验证完成", min(args.timeout, 120.0), 1.0, check_done)
    first_check = checks["items"][0]
    ok(
        f"验证完成：link_status={backlink_after.get('link_status')} indexability={backlink_after.get('indexability')} "
        f"http={first_check.get('http_status')} fetch_status={first_check.get('fetch_status')} link_found={first_check.get('link_found')} "
        f"actual_href={first_check.get('actual_href')} rel={first_check.get('rel_values')}"
    )
    expect(first_check.get("fetch_status") == "success", f"外链验证抓取应成功，实际 {first_check.get('fetch_status')} {first_check.get('error_message')}")
    expect(backlink_after.get("link_status") == "active", f"应验证为 active，实际 {backlink_after.get('link_status')}（{first_check.get('error_message')}）")
    expect(backlink_after.get("indexability") == "indexable", f"应判定 indexable，实际 {backlink_after.get('indexability')}")
    r = client.get("/api/v1/backlinks?page_size=100")
    expect_status(r, 200, "外链台账列表")
    expect(any(item["id"] == backlink_id for item in r.body.get("items", [])), "台账列表中应能查到新外链")
    ok("外链台账列表可查")

    # 9. 仪表盘 / 通知 / 审计 / 页面
    step("仪表盘聚合、通知、审计与受保护页面")
    r = client.get("/api/v1/dashboard/summary")
    expect_status(r, 200, "仪表盘汇总")
    summary = r.body
    expect(int(summary.get("total_opportunities") or 0) >= 1, "仪表盘 total_opportunities 应 >= 1")
    expect(int(summary.get("applications_total") or 0) >= 1, "仪表盘 applications_total 应 >= 1")
    ok(
        f"仪表盘汇总：opportunities={summary.get('total_opportunities')} applications={summary.get('applications_total')} "
        f"backlinks={summary.get('total_backlinks')} verified_active={summary.get('verified_active_links')}"
    )
    # 通过内部工作流 WF-03 生成一条站内提醒，再验证通知列表可查（不发送任何外部通知）
    internal_token = os.environ.get("INTERNAL_API_TOKEN") or read_env_value(".env", "INTERNAL_API_TOKEN")
    expect(bool(internal_token), "缺少 INTERNAL_API_TOKEN：请通过环境变量或项目根 .env 提供，用于本地调用 WF-03 生成站内提醒")
    r = client.post(
        "/api/v1/internal/workflows/wf03/notify-pending",
        headers={"X-Internal-Token": str(internal_token)},
    )
    expect_status(r, 200, "触发 WF-03 待审核提醒")
    ok(f"WF-03 待审核提醒：created={r.body.get('created')} reason={r.body.get('reason')} pending={r.body.get('pending_count')}")
    r = client.get("/api/v1/notifications?page_size=50")
    expect_status(r, 200, "通知列表")
    notification_items = r.body.get("items", [])
    expect(int(r.body.get("total") or 0) >= 1, "通知列表应有至少一条站内提醒")
    expect(any(item.get("event_type") == "pending_review_summary" for item in notification_items), "应包含 pending_review_summary 通知")
    ok(f"通知列表 total={r.body.get('total')} 首条 event_type={notification_items[0].get('event_type')} channel={notification_items[0].get('channel')}")
    r = client.get("/api/v1/audit-logs?page_size=100")
    expect_status(r, 200, "审计日志")
    audit_body = r.body
    items = audit_body.get("items", audit_body if isinstance(audit_body, list) else [])
    actions = {item.get("action") for item in items if isinstance(item, dict)}
    expect(len(items) > 0, "审计日志不应为空")
    ok(f"审计日志 total={audit_body.get('total') if isinstance(audit_body, dict) else len(items)} actions={sorted(a for a in actions if a)}")

    for page in ["/dashboard", "/opportunities", "/submissions", "/domains", "/audit", "/backlinks", "/notifications"]:
        r = client.get(page, raw=True)
        expect_status(r, 200, f"页面 {page}")
        expect("<html" in str(r.body).lower(), f"页面 {page} 应返回 HTML")
    ok("7 个受保护页面均返回 200 HTML")

    # 10. 未登录页面跳转
    anon = Client(args.base_url, follow_redirects=False)
    r = anon.get("/dashboard", raw=True)
    ok(f"未登录访问 /dashboard -> HTTP {r.status}（预期 307/302 跳转 /login）")
    expect(r.status in {302, 303, 307, 308}, f"未登录访问 /dashboard 应重定向，实际 {r.status}")

    print("LOCAL_E2E_WALKTHROUGH_OK")
    print(json.dumps({
        "keyword_id": keyword["id"],
        "discovery_run_id": run_id,
        "opportunity_id": opportunity_id,
        "submission_id": submission_id,
        "backlink_id": backlink_id,
        "link_status": backlink_after.get("link_status"),
        "indexability": backlink_after.get("indexability"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise SystemExit(1)
