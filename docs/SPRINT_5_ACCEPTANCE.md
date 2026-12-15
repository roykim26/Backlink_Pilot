# Sprint 5 验收说明：外链验证与 n8n 工作流

> 日期：2026-12-15  
> 范围：外链台账、定时/手动链接验证、站内通知、运营概览真实统计、内部工作流端点、Worker 调度、n8n 工作流 JSON 与启用指南。  
> 约束：仅本地验证；未触碰生产服务器、未启用付费 API、未启动 n8n 容器/未拉取 n8n 镜像、未发送任何外部邮件或通知。

## 1. 本 Sprint 完成内容

### 1.1 外链台账与验证（`apps/api/app/verification/service.py`、`routers/backlinks.py`）

- 新增外链台账 API：
  - `POST /api/v1/backlinks`（运营/管理员 + CSRF）：登记已发布外链，关联机会与可选申请；重复 `referring_page_url` 返回 409 `BACKLINK_ALREADY_EXISTS`；申请不归属该机会返回 400 `SUBMISSION_OPPORTUNITY_MISMATCH`。
  - `GET /api/v1/backlinks`：按 `link_status` / `indexability` / `opportunity_id` / `q` 筛选，分页 `page/page_size`（最大 100）。
  - `POST /api/v1/backlinks/{id}/check`：请求验证；有活跃 `queued/running` 的 `check_link` 任务时复用同一 `job_id`（幂等），否则创建 `priority=50` 任务并写审计 `backlink.check_requested`。
  - `GET /api/v1/backlinks/{id}/checks`：验证历史倒序分页。
- 验证执行（内部端点由 Worker 调用）：
  - 通过 `fetch_page`（沿用 SSRF 防护、robots、主机限速、验证码识别；不绕过任何限制）抓取外链所在页面，提取指向目标 URL 的链接、`rel` 属性、页面 `noindex` 与 robots 结果。
  - 状态判定：可访问且目标链接存在且未跳转 → `active`；目标发生跳转 → `redirected`；可访问但未找到目标链接且历史连续缺失次数达到阈值（默认 2，`LINK_MISSING_ALERT_THRESHOLD`）→ `missing`，未达阈值 → `uncertain`；403/429/超时/验证码/robots 禁止 → `uncertain`；404/410 → `inaccessible`；5xx → `uncertain`。
  - 每次验证向 `link_checks` 追加一条不可变记录（数据库触发器禁止 UPDATE/DELETE，异常含 `link_checks is append-only`），并回写 `backlinks` 的 `link_status`、`indexability`、`first_verified_at`、`last_checked_at`、`last_http_status`、`canonical_url`。
  - 重要状态变化写站内通知（`notification_logs`，`channel='in_app'`）：`link_missing`、`link_redirected`、`link_inaccessible`、`link_attributes_changed`；不发送外部邮件/飞书。
- 机器人/HTTP 头解析注意事项：`page_has_noindex` 对响应头键名大小写不敏感，合并 `X-Robots-Tag` 与页面 meta robots。

### 1.2 工作流编排（`apps/api/app/workflows/service.py`、`routers/internal.py`）

全部工作流均为幂等、可重复调用，供 Worker 定时调度或 n8n 触发（`X-Internal-Token` 鉴权）：

| 工作流 | 内部端点 | 行为 |
|---|---|---|
| WF-01 每日发现 | `POST /api/v1/internal/workflows/wf01/daily-discovery` | 为启用的关键词按频率创建 `discovery_runs` 与 `discover_run` 任务；同关键词同日不重复（`ALREADY_RUN_TODAY`）；`manual` 关键词跳过；`weekly` 仅周一执行；seed 源每日一次 |
| WF-02 评估入队 | `POST /api/v1/internal/workflows/wf02/enqueue-evaluations?limit=50` | 仅给 `pending/needs_review` 且 `quality_score IS NULL` 且无 `hard_block_reason` 的机会入队 `fetch_evaluate_opportunity`；已在队列中的跳过（`ALREADY_QUEUED`） |
| WF-03 待审核提醒 | `POST /api/v1/internal/workflows/wf03/notify-pending` | 每日汇总待审核机会写入站内通知；同日幂等（`ALREADY_NOTIFIED_TODAY`） |
| WF-04 跟进提醒 | `POST /api/v1/internal/workflows/wf04/followup-reminders` | 已提交超过 `FOLLOWUP_WAIT_DAYS`（默认 7 天）仍无反馈的申请写站内提醒；幂等 |
| WF-05 到期验证入队 | `POST /api/v1/internal/workflows/wf05/enqueue-due-link-checks` | 活跃外链到期（`LINK_VERIFY_INTERVAL_DAYS`，默认 7 天）或从未验证则入队 `check_link`；活跃任务去重（`ALREADY_QUEUED`） |
| WF-06 周报 | `GET /api/v1/internal/workflows/wf06/weekly-report`、`POST /api/v1/internal/workflows/wf06/weekly-report/notify` | 生成周度运营统计；通知同周幂等（`ALREADY_NOTIFIED_THIS_WEEK`） |

另有 `POST /api/v1/internal/backlinks/{id}/check` 供 Worker 执行单条外链验证；所有内部端点未携带正确 `X-Internal-Token` 返回 401 `INTERNAL_AUTH_FAILED`。

### 1.3 运营概览与通知（`routers/dashboard.py`、`routers/notifications.py`）

- `GET /api/v1/dashboard/summary`：真实数据库聚合（7 日新增机会、机会总数、待审核数、已批准待准备数、已提交待反馈数、有效外链数、缺失/异常外链数、不可信/不确定外链数、外链总数、7 日趋势、渠道转化、申请总数/已提交/已接受/成功率、7 日失败任务数、未读站内通知数）。
- `GET /api/v1/notifications`：分页与 `event_type` 筛选。

### 1.4 Worker 调度（`workers/backlink_worker`）

- 新增 `check_link` 任务类型：领取 `jobs` 行后调用内部验证端点完成验证，失败按 `attempts/max_attempts` 指数退避重试（业务错误不可重试、5xx/网络可重试）。
- 新增调度器：启动时以及之后每 `LINK_SCHEDULER_INTERVAL_SECONDS`（默认 3600 秒；设为 0 禁用）调用 WF-05 到期外链入队；异常只记录日志不使 Worker 退出。
- 新增配置 `API_INTERNAL_URL`（compose 默认 `http://api:8101`）与 `LINK_SCHEDULER_INTERVAL_SECONDS`。

### 1.5 管理后台（`apps/web`）

- 新增 `/backlinks` 外链台账页面：列表/筛选、登记外链、触发验证、查看验证历史。
- 新增 `/notifications` 通知提醒页面：站内通知列表与筛选。
- `/dashboard` 接入真实统计卡片与快捷入口；导航新增「外链台账」「通知提醒」。

### 1.6 n8n 工作流（可选启用，默认关闭）

- `n8n/workflows/` 下 6 个可直接导入的 JSON：`wf-01-daily-discovery`、`wf-02-fetch-and-score`、`wf-03-review-notifications`、`wf-04-followup-reminders`、`wf-05-link-verification`、`wf-06-weekly-report`。
- 工作流中的 API 地址与内部令牌通过环境变量引用（`$env.BACKLINKPILOT_API_URL`、`$env.BACKLINKPILOT_INTERNAL_TOKEN`），JSON 内无明文密钥；全部 `active=false`，导入后由人工决定是否启用。
- `docker-compose.yml` 新增可选 `n8n` 服务（`profiles: ["n8n"]`），默认 `docker compose up -d` 仍然只启动 4 个核心服务；启用前需运行 `scripts/init-n8n-db.ps1`（或 `.sh`）创建独立 n8n 数据库与账号，并阅读 `docs/N8N_WORKFLOW_GUIDE.md`。
- 说明：Worker 与 n8n 两套调度器均幂等，可同时存在；只启用其一也可正常工作。

### 1.7 数据库迁移 `5d7e9b1c3a20`

- 新增索引 `ix_backlinks_referring_page_url ON backlinks(referring_page_url)`。
- 新增触发器 `link_checks_immutable()` / `trg_link_checks_immutable`：`link_checks` 只允许 INSERT/SELECT，UPDATE/DELETE 抛出 `link_checks is append-only`。
- 回滚：`alembic downgrade c4f8a2d6e910` 删除触发器与索引。

### 1.8 配置与文档

- `.env.example` 新增：`LINK_SCHEDULER_INTERVAL_SECONDS`、`FOLLOWUP_WAIT_DAYS`、`N8N_IMAGE`；第 9 节说明 V1.0 仅站内通知，`NOTIFY_ENABLED=false`、`NOTIFY_CHANNEL=none`；配置校验拒绝 `email`/`feishu_webhook` 外部通知通道。
- 新增 `docs/N8N_WORKFLOW_GUIDE.md`、`docs/VERIFICATION_TEST_REPORT.md`、本文件。

## 2. 测试结果（本地实跑）

| 项目 | 命令 | 结果 |
|---|---|---|
| 后端全量测试 | `cd apps/api; .venv\Scripts\python.exe -m pytest -q` | **128 passed**（含 Sprint 5 新增 19 条：外链台账/验证/WF-01~06/内部鉴权/迁移触发器/n8n JSON 结构） |
| Worker 单测 | `cd workers/backlink_worker; .venv\Scripts\python.exe -m unittest discover -s tests -v` | **Ran 16 tests OK**（新增 5 条） |
| 前端类型检查 | `cd apps/web; pnpm typecheck` | 通过 |
| 前端单元测试 | `cd apps/web; pnpm test` | **2 files / 10 tests passed** |
| 前端生产构建 | `cd apps/web; pnpm build` | 成功；新增路由 `/backlinks`、`/notifications` 均进入构建产物 |
| Compose 配置 | `docker compose config -q` 与 `docker compose --profile n8n config -q` | 均通过；默认 4 服务不变，n8n 仅在 profile 下出现 |
| 本地重建与迁移 | `scripts/local-up.ps1` + `alembic upgrade head` | 见第 5 节运行时验证记录 |

已知提示（非失败）：pytest 的 httpx/Starlette TestClient 弃用警告；Vitest/Vite `configLoader: 'native'` 与 `vitest.config.ts` ESM 提示。

## 3. 文件变更清单

### 新增
- `apps/api/app/verification/__init__.py`、`apps/api/app/verification/service.py`
- `apps/api/app/workflows/__init__.py`、`apps/api/app/workflows/service.py`
- `apps/api/app/routers/backlinks.py`、`apps/api/app/routers/dashboard.py`、`apps/api/app/routers/notifications.py`
- `apps/api/tests/test_sprint5_verification.py`、`apps/api/tests/test_sprint5_api.py`
- `database/migrations/versions/5d7e9b1c3a20_sprint5_link_verification.py`
- `workers/backlink_worker/tests/test_sprint5_worker.py`
- `apps/web/src/app/(protected)/backlinks/page.tsx`、`apps/web/src/app/(protected)/notifications/page.tsx`、`apps/web/src/components/DashboardStats.tsx`
- `n8n/workflows/wf-01-daily-discovery.json` ~ `wf-06-weekly-report.json`（6 个）
- `scripts/init-n8n-db.ps1`、`scripts/init-n8n-db.sh`、`scripts/sprint5_e2e.py`
- `docs/N8N_WORKFLOW_GUIDE.md`、`docs/VERIFICATION_TEST_REPORT.md`、`docs/SPRINT_5_ACCEPTANCE.md`

### 修改
- `apps/api/app/config.py`、`main.py`、`models/__init__.py`、`routers/internal.py`、`schemas.py`
- `workers/backlink_worker/backlink_worker/config.py`、`jobs.py`、`main.py`
- `apps/web/src/app/(protected)/dashboard/page.tsx`、`apps/web/src/components/ProtectedNav.tsx`、`apps/web/src/lib/labels.ts`、`apps/web/src/lib/types.ts`
- `docker-compose.yml`、`.env.example`、`README.md`、`docs/DATABASE.md`

## 4. 验收标准对照

| 规格要求 | 实现与验证 |
|---|---|
| 跟踪已发布外链并记录验证历史 | `backlinks` 台账 + `link_checks` 只追加历史 + `/backlinks` 页面；测试覆盖 |
| 自动验证外链存在与属性 | `check_link` 任务 + 验证服务提取 href/anchor/rel/noindex/robots；`test_sprint5_verification.py` 8 条场景 |
| 状态变化通知 | 站内通知 `link_missing/link_redirected/link_inaccessible/link_attributes_changed` 与 WF-03/04/06；不外发 |
| 定时检查 | Worker 调度 WF-05（默认每小时检查到期项）+ n8n WF-05 可选；均幂等 |
| 运营统计 | `GET /dashboard/summary` 真实聚合 + 管理后台展示；测试校验全部字段 |
| 不绕过反爬/验证码 | 验证复用 `fetch_page`，验证码/403/429/robots 一律记 `uncertain`，不重试绕过 |
| 合规约束 | 未新增自动提交/自动注册/自动群发；迁移与代码均未放开 `AUTO_*` 开关 |
| n8n 默认关闭 | profile 方式可选；默认 compose 配置仅 4 服务；n8n JSON 无明文密钥 |

## 5. 运行时验证记录（2026-12-15 本地）

- 本地重建：`scripts/local-up.ps1` 重新构建 `api`/`worker`/`web` 并启动，4 个容器均为 `healthy`；`docker compose exec api alembic current` 输出 `5d7e9b1c3a20 (head)`。
- 迁移回环：在临时空库 `backlinkpilot_migtest` 执行 `upgrade head → current → downgrade base → upgrade head → current` 全部成功，最终为 `5d7e9b1c3a20 (head)`，验证后已删除临时库。
- E2E（经 Web 反向代理 `http://127.0.0.1:8100`，脚本 `scripts/sprint5_e2e.py`）：
  - `GET /api/v1/health/ready` → 200，database ok；
  - 登录获取 `bp_session`/`bp_csrf` 成功；
  - `GET /api/v1/dashboard/summary` → 200，包含 `verified_active_links`、`unread_notifications`；
  - `GET /api/v1/backlinks`、`GET /api/v1/notifications` → 200 列表；
  - 内部端点无令牌 → 401 `INTERNAL_AUTH_FAILED`；携带正确 `X-Internal-Token` 调用 WF-05 → 200 `wf05`，调用 WF-06 周报 → 200；
  - `/dashboard`、`/backlinks`、`/notifications` 页面 → 200；最终输出 `SPRINT5_E2E_OK`。
- 临时 E2E 管理员 `sprint5-e2e@example.com` 验证完成后已禁用（`is_active=false`）。
- 未启动 n8n 容器、未拉取 n8n 镜像、未发送任何外部通知/邮件。

## 6. 已知限制与后续建议

- V1.0 按已确认决策仅发送站内通知；`NOTIFY_CHANNEL` 不允许设为 `email`/`feishu_webhook`，如后续需要外发通知需另立变更并重新确认。
- n8n 与 Worker 调度均幂等，可同时开启；默认不使用 n8n，按 `docs/N8N_WORKFLOW_GUIDE.md` 由人工决定是否启用。
- Sprint 6 可在用户确认后处理：生产部署、Caddy 子域名与 HTTPS、备份与恢复演练。

