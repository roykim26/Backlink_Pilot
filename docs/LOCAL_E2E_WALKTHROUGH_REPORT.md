# 本地端到端走查报告（Sprint 1–6 全链路）

- 走查日期：2026-12-16
- 走查范围：本地 Docker Compose 栈（`backlinkpilot-postgres` / `backlinkpilot-api` / `backlinkpilot-worker` / `backlinkpilot-web`），**未触碰生产服务器**。
- 走查脚本：`scripts/local_e2e_walkthrough.py`（仅使用 Python 标准库，通过 Next.js 代理 `http://127.0.0.1:8100` 访问，验证浏览器/前端代理视角的真实链路）。
- 浏览器检查：本机 Chrome headless，逐页渲染并采集页面文本、运行时异常与截图（截图仅本地临时保存，未提交仓库）。

## 一、走查结论

本地全链路跑通，最终输出 `LOCAL_E2E_WALKTHROUGH_OK`，退出码 0：

| 环节 | 走查结果 |
|---|---|
| 健康检查 | `/api/v1/health` 200、`/api/v1/health/ready` 200；未登录访问业务 API 401 |
| 登录与 CSRF | 管理员登录 200；缺少 CSRF 头的写请求被拒 403 `CSRF_INVALID` |
| 关键词管理 | 创建/重复冲突 409 `KEYWORD_EXISTS`/修改通过 |
| 发现与去重 | seed 发现任务入队并由 Worker 执行完成；相同 URL found=1 new=0 dup=1 |
| 抓取与评估 | Worker 自动抓取并生成快照；机会 `quality_score=44`、`review_status=needs_review` 初始状态符合预期 |
| 人工核验与审核 | 人工核验免费/无交换/仅人工自动化策略后审核通过 approved |
| 申请工作流 | 草稿→编辑（生成修订）→ready→批准→人工标记提交→记录反馈 accepted；人工提交为模拟，未向第三方真实发送 |
| 外链登记与验证 | 登记→触发异步验证→Worker 抓取 IANA 页面，`link_found=true`、`http=200`、`link_status=active`、`indexability=indexable` |
| 仪表盘/通知/审计 | 仪表盘聚合真实数据；通过 WF-03 生成站内通知 1 条（`channel=in_app`）；审计日志可查 |
| 受保护页面 | `/dashboard` `/opportunities` `/submissions` `/domains` `/audit` `/backlinks` `/notifications` 及机会/申请详情页均 200 且无前端运行时异常；未登录访问 `/dashboard` 返回 307 跳转 `/login` |

本次走查数据（本地库）：机会 5 条、申请 1 条（accepted）、外链 2 条（1 条 active/indexable、1 条 uncertain）、站内通知 1 条。

## 二、走查中发现并修复的问题

1. **缺少外链详情接口**：走查脚本和前端外链详情需要 `GET /api/v1/backlinks/{backlink_id}`，原实现只有列表、创建、触发验证和验证历史，请求详情返回 404。
   - 修复：在 `apps/api/app/routers/backlinks.py` 新增详情接口（返回 `BacklinkOut`，含 domain、opportunity_url、opportunity_title；不存在返回 404 `BACKLINK_NOT_FOUND`；未登录 401）。
   - 测试：`apps/api/tests/test_sprint5_api.py` 增加详情存在/404/未登录断言。
   - 备注：前端列表页不受影响，但详情接口补齐后 API 行为与 `docs/ARCHITECTURE.md` 的详情能力一致。
2. **正向验证样本失效**：`seed` 初始样本 `https://example.com/` 当前页面已不含任何外链，无法用于验证「找到目标链接→active」。
   - 处理：发现/抓取/评估仍使用 `example.com`；正向外链验证改用公开稳定的 IANA 页面 `https://www.iana.org/domains/reserved` 指向自身页面链接，仅用于验证检测能力，不代表真实外链提交。该限制已记录在走查脚本注释中。
3. **未登录跳转断言误判**：脚本最初跟随 307 重定向拿到 200，误报未登录页面未跳转。
   - 处理：脚本增加不跟随重定向模式，明确断言 307。
4. **通知链路覆盖不足**：原走查只查询通知列表（为空）。
   - 处理：走查脚本通过内部端点触发 WF-03（本地使用 `.env` 中的 `INTERNAL_API_TOKEN`，不写日志），断言生成 `pending_review_summary` 站内通知并在列表可见。

## 三、测试与检查结果

- `scripts/check.ps1`：退出码 0，输出「全部检查通过。」
  - 后端 pytest：134 passed
  - Worker unittest：16 OK
  - 前端 Vitest：10 passed；TypeScript 类型检查通过；Next.js build 成功（11 路由）
- 本地 4 个 compose 容器均 healthy；注意本机 DSH 重启后 `bp-pg-dev` 可能处于 Exited，运行本地 pytest 前需 `docker start bp-pg-dev`。

## 四、本地走查使用说明

```powershell
cd E:\Dev_Program\Backlink Pilot
docker start bp-pg-dev   # 本地 pytest 开发数据库（若已退出）
$env:BP_E2E_PASSWORD='<本地走查管理员密码>'
apps\api\.venv\Scripts\python.exe -u scripts\local_e2e_walkthrough.py
```

说明：
- 默认使用 `e2e-local@example.com`（管理员）连接 `http://127.0.0.1:8100`，也可用 `--base-url` / `--email` / `--password` 覆盖。
- 脚本可重复执行：已有 accepted 申请、外链记录会复用并校验关键字段；每次已执行发现任务与链接验证仍会真实调用 Worker。
- 脚本只面向本地环境，不用于生产；会触发本地 Worker 访问公开外网页面（example.com、iana.org），需要本机 Docker 容器可出网。
- 不包含任何真实第三方提交；申请「标记已提交」是人工模拟执行记录。

## 五、当前限制与后续建议

- 本次走查覆盖 seed 发现源；CSV/RSS 发现源由既有 pytest 覆盖，本次未在浏览器层面逐一走查。
- 生产环境差异（服务器 2GB 内存限制、Caddy 反代、HTTPS Cookie、Cloudflare DNS、备份/恢复演练）仍需按 `docs/RUNBOOK.md` 在用户确认 P1–P5 后单独验证。
- AI 评估、搜索 API、外部通知、n8n 均保持默认关闭，符合业务约束。
- 建议下一步：修复或补齐 UI 细节（如需外链详情页/导出能力）后，再进行生产部署前的最终回归。
