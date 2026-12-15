# BacklinkPilot V1.0 Sprint 3 验收说明

日期：2026-12-15

> 范围：页面抓取、硬性风控、规则/AI 评分、黑名单/白名单管理、评估任务入队与 Worker 消费。**未触碰生产服务器，未启用任何付费 API。**

## 1. 本 Sprint 交付内容

- 页面抓取模块 `apps/api/app/fetching/`：URL 安全解析（复用 SSRF 防护）、robots.txt 检查、域名/全局限速（基于数据库 `app_settings` 计数）、HTTP 抓取（超时、重定向校验、响应体上限）、验证码/反爬页面识别（不绕过）、HTML 正文/标题/描述/语言/链接/表单/About/Contact/Privacy 提取、页面快照存储。
- 硬性风控引擎 `apps/api/app/risk_engine/rules.py`：黑名单（精确/子域、过期忽略、最高优先级）、白名单仅标记不绕过、付费/链接交换/外链出售/垃圾/诈骗/低价值/AI 禁止自动提交规则、免费/交换/自动化三态判定与证据记录。
- 评分模型 `apps/api/app/scoring/model.py`：六维权重（25/20/15/15/15/10，合计 100）、0–100 规则分、四档建议、`auto_approved=false` 恒不自动通过。
- AI 评估适配 `apps/api/app/ai/`：提示词 `eval-v1`、严格 JSON 校验、DeepSeek 调用封装、成本估算；默认关闭，跳过原因记录（`HARD_BLOCK`/`AI_DISABLED`/`AI_KEY_MISSING`/`AI_DAILY_REQUEST_LIMIT`/`EXTERNAL_API_BUDGET`）。
- 评估编排 `apps/api/app/analysis/service.py`：抓取或复用快照 → 风控 → 规则分 → AI（可选）→ 写 `page_snapshots` / `ai_evaluations` / `opportunities.score_breakdown`。
- API 新增：`POST /api/v1/opportunities/{id}/evaluate`（202 入队，支持 `force_fetch`）、`GET /api/v1/opportunities` / `{id}`（含快照与评估记录）、`/api/v1/blacklist-domains` 与 `/api/v1/whitelist-domains` 的增删改查（写操作需管理员/运营 + CSRF，全部留审计）。
- Worker：消费 `fetch_evaluate_opportunity` 任务，通过内部端点执行评估；可重试错误按退避重试（`JOB_MAX_ATTEMPTS=3`）。
- 文档：`docs/SCORING_MODEL.md`、`docs/RISK_TEST_REPORT.md`、本文件；更新 `README.md`、`docs/DATABASE.md`、`.env.example`。

## 2. 自动化测试结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端测试 | `cd apps\api; .\.venv\Scripts\python.exe -m pytest -q` | **104 passed** |
| Worker 测试 | `cd workers\backlink_worker; .\.venv\Scripts\python.exe -m unittest discover -s tests -v` | **Ran 11 tests OK** |
| 全部检查 | `.\scripts\check.ps1` | 退出码 0，「全部检查通过。」（pytest + worker + 前端 typecheck + vitest 6 passed + next build 成功） |
| 容器状态 | `docker compose ps` | postgres / api / worker / web 全部 healthy（api、worker 已用新镜像重建） |
| 本地端到端 | 临时验证脚本（已删除） | `SPRINT3_E2E_OK` |

## 3. 本地端到端验证（真实 HTTP + Worker + PostgreSQL）

验证流程与结果：

1. 管理员登录 200；`GET /api/v1/opportunities` 200。
2. 黑名单新增 201 → 修改 200 → 删除 200；审计日志包含 `blacklist.domain_added/updated/removed`。
3. 对临时机会 `https://example.com/` 调用 `POST /api/v1/opportunities/{id}/evaluate`（`force_fetch=false`）返回 202 job；Worker 实抓成功并评估：`page_status=fetched`、`review_status=needs_review`、`quality_score=46`、`free_status=unknown`、`exchange_status=unknown`、`automation_policy=unknown`、`ai_status=skipped`、`auto_approved=false`、`evaluations=2`、`snapshots=1`。
4. 将 `example.com` 加入黑名单（`PAID_LINK_REQUIRED`）后再次调用评估（复用快照）：`review_status=rejected`、`quality_score=0`、`hard_block_reason=PAID_LINK_REQUIRED`、`risk_flags=["BLACKLISTED","PAID_LINK_REQUIRED"]`。
5. 未登录 `GET /api/v1/opportunities` 返回 401；审计日志包含 `opportunity.evaluate_requested`。
6. 测试创建的临时用户、临时机会与黑名单记录已清理；开发库恢复原有 4 条机会与 3 个用户（admin + 2 个 smoke-*）。

> 说明：本机访问 `example.com` 偶发网络超时，Worker 按配置重试；硬拦验证使用已抓取快照保证确定性。未产生任何付费调用。

## 4. 补充修复（Sprint 3 测试过程中发现并修复）

- `schemas.py`：`PageSnapshotOut` / `AiEvaluationOut` 增加 `from_attributes=True`，修复机会详情接口序列化异常。
- `fetching/extract.py`：`<title>` 位于 `<head>` 被跳过导致标题为空，调整解析顺序。
- `risk_engine/rules.py`：避免「相互リンク不要」等否定表述被误判为 `LINK_EXCHANGE_REQUIRED`。
- `fetching/robots.py`：robots 缓存键使用正确的 scheme+host+port 拼接。
- `analysis/service.py`：补全抓取成功时 `final_url` 赋值；确保新风险标记写回数据库。
- `tests/`：修正测试中三反引号字符串与导入/断言顺序问题。

## 5. 文件变更清单（相对上一提交 `9c0db87`）

修改文件：

- `apps/api/app/config.py`：新增抓取/AI/外部预算配置字段与校验。
- `apps/api/app/discovery/http.py`：复用/扩展安全 HTTP 抓取支持。
- `apps/api/app/discovery/service.py`：评估入队与去重调整。
- `apps/api/app/main.py`：注册黑名单/白名单路由。
- `apps/api/app/routers/internal.py`：内部评估执行端点。
- `apps/api/app/routers/opportunities.py`：评估入队端点、详情扩展快照/评估。
- `apps/api/app/schemas.py`：Sprint 3 请求/响应模型与序列化修复。
- `apps/api/tests/test_sprint2_units.py`：适配调整。
- `workers/backlink_worker/backlink_worker/jobs.py`：`fetch_evaluate_opportunity` 消费与重试。
- `workers/backlink_worker/backlink_worker/main.py`：注册新任务类型/启动日志。
- `README.md`、`docs/DATABASE.md`、`.env.example`：文档与配置模板更新。

新增文件：

- `apps/api/app/ai/__init__.py`、`deepseek.py`、`prompt.py`
- `apps/api/app/analysis/__init__.py`、`service.py`
- `apps/api/app/fetching/__init__.py`、`extract.py`、`fetcher.py`、`rate_limit.py`、`robots.py`
- `apps/api/app/risk_engine/__init__.py`、`rules.py`
- `apps/api/app/routers/blacklist.py`、`whitelist.py`
- `apps/api/app/scoring/__init__.py`、`model.py`
- `apps/api/tests/test_sprint3_units.py`、`test_sprint3_api.py`
- `workers/backlink_worker/tests/test_sprint3_jobs.py`
- `docs/SCORING_MODEL.md`、`docs/RISK_TEST_REPORT.md`、`docs/SPRINT_3_ACCEPTANCE.md`

数据库：本 Sprint **无新迁移、无新表**，使用 Sprint 1 初始化的全部表结构（`page_snapshots`、`ai_evaluations`、`blacklist_domains`、`whitelist_domains`、`external_api_usage`、`jobs` 等）。

## 6. 验收标准对照

| 验收项 | 结果 | 证据 |
|---|---|---|
| 页面抓取遵守 robots/限速/SSRF 防护/不绕过验证码 | ✅ | `test_sprint3_units.py`、`test_sprint3_api.py`、`RISK_TEST_REPORT.md` 第 2 节 |
| 付费/交换/垃圾/诈骗/外链出售硬性拦截 | ✅ | 规则单测 + E2E 黑名单硬拦（score=0、rejected） |
| 黑名单最高优先级；白名单不绕过 | ✅ | `test_sprint3_units.py` + `test_sprint3_api.py` |
| 六维评分与档位、永不自动 approved | ✅ | `SCORING_MODEL.md`；E2E `auto_approved=false` |
| AI 默认关闭、无调用；跳过原因与记录可追溯 | ✅ | E2E `ai_status=skipped`；`ai_evaluations` skipped 记录；测试均使用假客户端 |
| 页面快照、评分明细、风险标记可追溯 | ✅ | `page_snapshots`、`opportunities.score_breakdown/risk_flags`、`ai_evaluations` |
| 写接口需认证 + 角色 + CSRF，审计留痕 | ✅ | `test_sprint3_api.py`；E2E 审计断言 |
| 全量测试与构建通过 | ✅ | pytest 104 passed、worker 11 OK、`scripts/check.ps1` 退出码 0、4 容器 healthy |

## 7. 未包含 / 下一步（Sprint 4）

本 Sprint 不包含人工审核后台页面、申请（Submission）管理、外链验证与 n8n 工作流。Sprint 4 计划（待用户确认后开始）：

1. 管理后台机会审核页：列表筛选（质量分档位/风险标记/审核状态）、详情（页面快照、评分明细、风险证据、AI 建议）、人工通过/拒绝/需复核操作（写审计、记录审核人/时间/备注）。
2. 申请（Submission）管理：草稿/就绪/已提交/待回复/接受/拒绝状态流转；人工确认与提交记录（必须满足 CHECK 约束：审批人/时间、提交人/时间、证据或执行说明）。
3. 外链登记与基础统计接口/页面。
4. 前端及后端自动化测试、验收文档。

生产部署仍按计划留到 Sprint 6，并在每一步操作前单独说明风险、获得确认。
