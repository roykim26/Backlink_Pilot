#!/usr/bin/env python3
"""BacklinkPilot 本地 CSV / RSS 发现源全链路走查（仅使用 Python 标准库）。

覆盖：CSV 导入（规范化、同轮去重、非法协议/内网地址跳过、来源证据、重复导入幂等）
与 RSS 发现（参数校验、公网 feed 抓取、关键词过滤、Worker 执行、机会入库）。
仅面向本地环境，不用于生产。默认连接 http://127.0.0.1:8100。

RSS 走查需要容器能访问公网 feed；默认使用 AWS Training and Certification 官方博客
RSS（与 ShikakuCheck 主题相关、包含 certification 内容），可用 --rss-feed 覆盖。
若离线或外部 Feed 临时故障，可加 --skip-rss 跳过 RSS 部分，或先运行后端单测
（MockTransport 覆盖 sample_feed.xml）。
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

from local_e2e_walkthrough import Client, error_code, expect, expect_status, wait_until

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = REPO_ROOT / "database" / "seeds" / "sample_candidates.csv"
DEFAULT_FEED = "https://aws.amazon.com/blogs/training-and-certification/feed/"

CSV_EXPECTED_URLS = [
    "https://example.com/qualification-resources",
    "https://example.com/certification-directory",
    "https://example.org/study-links",
]
CSV_FORBIDDEN_FRAGMENTS = ["not-http", "127.0.0.1", "utm_source", "#section"]
FRESH_CSV_ROW = "https://example.net/csv-walkthrough-resource?utm_source=test,Walkthrough 新增资源页,用于验证新机会字段保留,exam_resources,resource_page,ja,JP"


def step(name: str) -> None:
    print(f"[STEP] {name}")


def ok(detail: str) -> None:
    print(f"[ OK ] {detail}")


def create_run(client: Client, payload: dict[str, Any], label: str) -> dict[str, Any]:
    r = client.post("/api/v1/discovery-runs", payload, csrf=True)
    expect_status(r, 202, label)
    run = r.body
    expect(isinstance(run, dict) and run.get("id"), f"{label}: 响应缺少 id")
    return run


def wait_run(client: Client, run_id: str, timeout: float) -> dict[str, Any]:
    def terminal():
        r = client.get(f"/api/v1/discovery-runs/{run_id}")
        expect_status(r, 200, "查询发现任务")
        body = r.body
        if body.get("status") in {"success", "failed"}:
            return body
        return None

    run = wait_until(f"发现任务 {run_id} 完成", timeout, 2.0, terminal)
    if run.get("status") != "success":
        raise AssertionError(f"发现任务失败：{run.get('error_message')}，run={run!r}")
    return run


def list_all_opportunities(client: Client) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page = 1
    while True:
        r = client.get(f"/api/v1/opportunities?page={page}&page_size=100")
        expect_status(r, 200, "机会列表")
        batch = r.body.get("items", [])
        items.extend(batch)
        if len(items) >= int(r.body.get("total", 0)) or not batch:
            return items
        page += 1


def has_rss_discovery(opportunity: dict[str, Any]) -> bool:
    evidence = opportunity.get("source_evidence") or {}
    discoveries = evidence.get("discoveries") if isinstance(evidence, dict) else None
    if isinstance(discoveries, list):
        for item in discoveries:
            if isinstance(item, dict) and item.get("provider") == "rss":
                return True
    # 兼容扁平结构
    return evidence.get("provider") == "rss" or evidence.get("discovery_source") == "rss"


def main() -> int:
    parser = argparse.ArgumentParser(description="BacklinkPilot 本地 CSV/RSS 走查")
    parser.add_argument("--base-url", default=os.environ.get("BP_BASE_URL", "http://127.0.0.1:8100"))
    parser.add_argument("--email", default=os.environ.get("BP_E2E_EMAIL", "e2e-local@example.com"))
    parser.add_argument("--password", default=os.environ.get("BP_E2E_PASSWORD", ""))
    parser.add_argument("--rss-feed", default=os.environ.get("BP_RSS_FEED", DEFAULT_FEED))
    parser.add_argument("--skip-rss", action="store_true", help="离线环境跳过 RSS 部分")
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    if not args.password:
        print("缺少管理员密码：请通过 --password 或 BP_E2E_PASSWORD 提供", file=sys.stderr)
        return 2
    if not CSV_PATH.is_file():
        print(f"找不到 CSV 测试文件：{CSV_PATH}", file=sys.stderr)
        return 2
    csv_content = CSV_PATH.read_text(encoding="utf-8")
    csv_content = csv_content.rstrip("\r\n") + "\n" + FRESH_CSV_ROW + "\n"

    client = Client(args.base_url)

    step("健康检查与管理员登录")
    expect_status(client.get("/api/v1/health/ready"), 200, "ready")
    r = client.post("/api/v1/auth/login", {"email": args.email, "password": args.password})
    expect_status(r, 200, "登录")
    client.csrf = r.body.get("csrf_token") if isinstance(r.body, dict) else None
    ok(f"登录成功：{r.body.get('user', {}).get('email')}")

    step("CSV 参数校验（空内容应拒绝）")
    r = client.post("/api/v1/discovery-runs", {"provider": "csv", "csv_content": "   "}, csrf=True)
    expect_status(r, 400, "空 CSV 应被拒绝")
    expect(error_code(r) == "CSV_CONTENT_REQUIRED", f"空 CSV 错误码应为 CSV_CONTENT_REQUIRED，实际 {error_code(r)}")
    ok("空 CSV -> 400 CSV_CONTENT_REQUIRED")

    step("CSV 导入 sample_candidates.csv 并等待 Worker 执行")
    run = create_run(client, {"provider": "csv", "csv_content": csv_content, "max_items": 50}, "创建 CSV 发现任务")
    run = wait_run(client, run["id"], args.timeout)
    ok(
        f"CSV 发现任务完成：found={run.get('found_count')} new={run.get('new_count')} "
        f"duplicate={run.get('duplicate_count')} invalid={run.get('invalid_count')} warnings={run.get('warnings')}"
    )
    expect(int(run.get("found_count") or 0) >= 7, f"CSV 至少应产生 7 个候选，实际 {run.get('found_count')}")
    expect(int(run.get("new_count") or 0) + int(run.get("duplicate_count") or 0) <= int(run.get("found_count") or 0), "new+duplicate 不应超过 found")

    step("核对 CSV 规范化结果、去重与来源证据")
    opportunities = list_all_opportunities(client)
    by_url = {o.get("normalized_url"): o for o in opportunities}
    for url in CSV_EXPECTED_URLS:
        expect(url in by_url, f"机会列表缺少 CSV 候选：{url}")
        opp = by_url[url]
        evidence = opp.get("source_evidence") or {}
        discoveries = evidence.get("discoveries") if isinstance(evidence, dict) else None
        expect(isinstance(discoveries, list) and discoveries, f"{url} 缺少 discoveries 来源证据：{evidence!r}")
        expect(
            any(d.get("provider") == "csv" and d.get("run_id") == run["id"] for d in discoveries),
            f"{url} 来源证据未记录本次 CSV 任务 {run['id']}：{discoveries!r}",
        )
        ok(f"CSV 候选入库且可追溯：{url}（本次 run_id 已写入 discoveries）")
    for frag in CSV_FORBIDDEN_FRAGMENTS:
        unexpected = [u for u in by_url if u and frag in u]
        expect(not unexpected, f"不应入库包含 {frag} 的 URL：{unexpected}")
    ok("非法协议、内网地址、utm 参数与 fragment 均未入库/已清洗")

    fresh_url = "https://example.net/csv-walkthrough-resource"
    expect(fresh_url in by_url, f"新增行未入库：{fresh_url}")
    fresh = by_url[fresh_url]
    expect(fresh.get("discovery_source") == "csv", f"新增行 discovery_source 应为 csv，实际 {fresh.get('discovery_source')}")
    expect(fresh.get("opportunity_type") == "resource_page", f"新增行 opportunity_type 未保留：{fresh.get('opportunity_type')}")
    expect(fresh.get("language") == "ja", f"新增行 language 未保留：{fresh.get('language')}")
    expect(fresh.get("source_url", "").endswith("utm_source=test"), f"source_url 应保留原始 URL：{fresh.get('source_url')}")
    # 同一 URL 多行只应保留一个机会
    study_links = [o for o in opportunities if o.get("normalized_url") == "https://example.org/study-links"]
    expect(len(study_links) == 1, f"study-links 应只有 1 条机会，实际 {len(study_links)}")
    ok("原始 URL 保留、规范化 URL 去重、CSV 字段（type/language/source_url）保留")

    step("CSV 重复导入幂等验证")
    run2 = create_run(client, {"provider": "csv", "csv_content": csv_content, "max_items": 50}, "创建第二次 CSV 发现任务")
    run2 = wait_run(client, run2["id"], args.timeout)
    expect(int(run2.get("new_count") or 0) == 0, f"第二次导入不应新增机会，实际 new={run2.get('new_count')}")
    expect(int(run2.get("duplicate_count") or 0) >= 3, f"第二次导入应识别重复，实际 duplicate={run2.get('duplicate_count')}")
    ok(f"重复导入幂等：new={run2.get('new_count')} duplicate={run2.get('duplicate_count')}")

    if not args.skip_rss:
        step("RSS 参数校验（无 query 应拒绝）")
        r = client.post(
            "/api/v1/discovery-runs",
            {"provider": "rss", "feed_urls": [args.rss_feed]},
            csrf=True,
        )
        expect_status(r, 400, "无 query 的 RSS 任务应被拒绝")
        expect(error_code(r) == "QUERY_REQUIRED", f"RSS 无 query 错误码应为 QUERY_REQUIRED，实际 {error_code(r)}")
        ok("RSS 无 query -> 400 QUERY_REQUIRED")

        step(f"RSS 抓取公网 feed 并关键词过滤：{args.rss_feed}")
        run_rss = create_run(
            client,
            {
                "provider": "rss",
                "query": "certification",
                "language": "en",
                "country_code": "US",
                "feed_urls": [args.rss_feed],
                "max_items": 10,
            },
            "创建 RSS 发现任务",
        )
        run_rss = wait_run(client, run_rss["id"], args.timeout)
        feeds = run_rss.get("feeds") or []
        expect(bool(feeds), "RSS 任务应返回 feeds 元数据")
        expect(feeds[0].get("success") is True, f"RSS feed 抓取失败：{feeds[0]!r}")
        expect(int(feeds[0].get("matched") or 0) >= 1, f"RSS 未匹配到关键词：{feeds[0]!r}")
        expect(int(run_rss.get("found_count") or 0) >= 1, f"RSS 未产生候选：found={run_rss.get('found_count')}")
        expect(
            int(run_rss.get("new_count") or 0) + int(run_rss.get("duplicate_count") or 0) <= int(run_rss.get("found_count") or 0),
            "RSS new+duplicate 不应超过 found",
        )
        ok(
            f"RSS 任务完成：entries={feeds[0].get('entries')} matched={feeds[0].get('matched')} "
            f"found={run_rss.get('found_count')} new={run_rss.get('new_count')} duplicate={run_rss.get('duplicate_count')}"
        )

        step("核对 RSS 机会入库与来源证据")
        opportunities = list_all_opportunities(client)
        rss_opps = [o for o in opportunities if has_rss_discovery(o) or o.get("discovery_source") == "rss"]
        expect(bool(rss_opps), "机会列表中找不到任何 RSS 来源的机会")
        expect(any(o.get("discovery_query") == "certification" for o in rss_opps), "RSS 机会缺少 discovery_query=certification")
        sample = rss_opps[0]
        ok(f"RSS 机会入库：{sample.get('normalized_url')} source={sample.get('discovery_source')} query={sample.get('discovery_query')} 共 {len(rss_opps)} 条")

    step("审计日志中的发现任务记录")
    r = client.get("/api/v1/audit-logs?page=1&page_size=50")
    expect_status(r, 200, "审计日志")
    actions = [entry.get("action") for entry in r.body.get("items", [])]
    expect("discovery_run.create" in actions, "审计日志缺少 discovery_run.create")
    ok("审计日志包含 discovery_run.create")

    print("LOCAL_CSV_RSS_WALKTHROUGH_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
