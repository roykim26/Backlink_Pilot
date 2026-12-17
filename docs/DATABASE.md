# 数据库设计说明（DATABASE.md）

> 适用版本：BacklinkPilot V1.0（Sprint 1 首版 schema，Sprint 2/4 增量迁移）
> 数据库：PostgreSQL 18（容器镜像 `postgres:18-alpine`），独立实例/独立数据库 `backlinkpilot`，与 ShikakuCheck 生产数据库完全隔离。
> 迁移版本：`afcdd1e4197b`（initial_schema）→ `9c1f4a7b2e10`（Sprint 2 关键词与发现）→ `c4f8a2d6e910`（Sprint 4 申请模板元数据与表单字段）→ `5d7e9b1c3a20`（Sprint 5 外链验证）→ `7b2e4f6a8c10`（人工政策核实记录）→ `8d4e6f8a0b12`（登录 IP/账号限速状态）→ `b1c2d3e4f5a6`（工作流调度执行记录，当前 head）；ORM 定义见 `apps/api/app/models/__init__.py`。

## 1. 设计约定

- **主键**：除 `app_settings` 使用 `key` 之外，所有表使用 UUID 主键，`server_default gen_random_uuid()`（迁移先 `CREATE EXTENSION IF NOT EXISTS pgcrypto`）。
- **枚举**：一律用 `TEXT + CHECK` 约束，不使用 PostgreSQL ENUM 类型，便于后续以无锁方式扩展取值。
- **时间**：全部使用 `TIMESTAMPTZ`，服务端默认值 `now()`；应用层统一 UTC，展示层按 `APP_TIMEZONE=Asia/Shanghai` 渲染。
- **JSON**：结构化扩展字段使用 `JSONB`，默认值 `{}` 或 `[]`（带类型约束）。
- **外键删除策略**：业务主数据默认 `RESTRICT`（防止误删）；从属明细 `CASCADE`；审计/人工引用字段 `SET NULL`（同时保留快照文本）。用户不提供硬删除 API，只做 `is_active=false` 禁用。
- **命名**：索引 `ix_<table>_<cols>`，唯一约束 `uq_<table>_<cols>`，检查约束 `ck_<table>_<purpose>`。

## 2. 表清单（共 22 张）

### 2.1 业务核心表

| 表 | 用途 | 关键约束 / 索引 |
|---|---|---|
| `domains` | 外链来源域名主数据 | `domain` 唯一；`domain_status` ∈ active/blocked/unknown；索引 `registrable_domain`、`domain_status` |
| `opportunities` | 潜在外链机会（页面级） | `normalized_url` 唯一；FK `domain_id → domains.id ON DELETE RESTRICT`；质量分 0–100；`review_status` ∈ pending/approved/rejected/needs_review；`free_status` ∈ free/paid/unknown；`exchange_status` ∈ no_exchange/exchange_required/unknown；`automation_policy` ∈ allowed/prohibited/unknown/manual_only；`policy_verification` JSONB（默认 `{}`，保存免费/互链/自动化政策/申请方式的人工核实记录：`value`、`verified_by`、`verified_at`、`evidence_url`、`evidence_note`）；索引 `(domain_id, review_status, quality_score)`、`review_status`、`discovered_at` |
| `discovery_runs` | 每次发现运行记录 | `status` ∈ queued/running/success/failed；`provider`、`provider_detail`、`query`、`language`、`country_code`、`keyword_id`；统计 found/new/duplicate（另有 invalid/truncated 在 `metadata` 中）；`metadata` JSONB（含 request、provider_metadata、errors）；索引 `(status, started_at)` |
| `submissions` | 外链申请与人工提交流程 | `submission_status` ∈ draft/ready/submitted/pending/accepted/rejected/withdrawn/closed；`submission_method` ∈ api/form_manual/email_manual/editorial_manual；`response_status` ∈ none/replied/accepted/rejected/needs_info；`template_version`/`model_version`（可为空）；`form_fields` JSONB（默认 `[]`，表单字段准备清单）；**CHECK `ck_submissions_submitted_requires_approval_evidence`**：状态为 submitted 时必须同时具备 `approved_by/approved_at`、`submitted_by/submitted_at`，以及非空 `evidence_urls` 数组或非空 `execution_note`；索引 `opportunity_id`、`submission_status` |
| `backlinks` | 已发布外链台账 | `link_status` ∈ active/missing/redirected/inaccessible/uncertain；`indexability` ∈ indexable/noindex/blocked/unknown；`rel_values` 为 `TEXT[]`；索引 `(opportunity_id, link_status)`、`ix_backlinks_referring_page_url(referring_page_url)` |
| `link_checks` | 每次外链验证结果 | `fetch_status` ∈ success/timeout/blocked/error；保存 HTTP 状态、最终 URL、`link_found`、实际 href/anchor/rel、`page_noindex`、`robots_allowed`、响应哈希；索引 `(backlink_id, checked_at)`；只追加（触发器 `trg_link_checks_immutable` 禁止 UPDATE/DELETE，异常含 `link_checks is append-only`） |
| `blacklist_domains` | 域名黑名单 | `domain` 唯一；`reason_code` ∈ PAID_LINK_REQUIRED / LINK_EXCHANGE_REQUIRED / SPAM_CONTENT / MALWARE_OR_SCAM / LINK_SELLING / AUTOMATION_PROHIBITED / IRRELEVANT_LOW_VALUE / MANUAL_BLOCK；支持 `expires_at` |
| `whitelist_domains` | 域名白名单 | `domain` 唯一；支持 `expires_at` |
| `audit_logs` | 只增不改的审计日志 | 记录 actor（`actor_id` + `actor_label` 快照）、action、entity、before/after JSONB、IP、request_id；索引 `created_at`、`(entity_type, entity_id)`、`actor_id`、`action`；**数据库触发器禁止 UPDATE/DELETE**（见第 4 节） |
| `jobs` | 数据库任务队列（不用 Redis） | `status` ∈ queued/running/succeeded/failed/cancelled；`priority` 默认 100、`attempts`/`max_attempts`、`scheduled_at`、`locked_at/locked_by`、`last_error`；索引 `(status, scheduled_at)`、`job_type` |

### 2.2 认证与支撑表

| 表 | 用途 | 关键约束 / 索引 |
|---|---|---|
| `users` | 后台用户 | `email` 唯一（应用层强制小写）；`password_hash` 为 Argon2id；`role` ∈ admin/operator/viewer；`is_active`、`failed_login_count`、`locked_until`、`last_login_at`、`must_change_password` |
| `user_sessions` | 服务端会话 | `token_hash` 唯一（SHA-256，不存明文 token）；`csrf_secret` 存 SHA-256；`created_at/last_seen_at/expires_at/revoked_at`；FK `user_id → users.id ON DELETE CASCADE`；索引 `user_id`、`expires_at` |
| `login_rate_limits` | 登录失败限速状态（IP / IP+账号 / 账号跨 IP） | 唯一 `(scope, subject)`；`scope` ∈ ip/ip_account/account；`failure_count`、`window_started_at`、`locked_until`；索引 `locked_until`、`updated_at`；过期记录由登录入口机会式清理 |
| `workflow_executions` | Worker 内置调度/人工补跑的 WF-01~06 执行记录（幂等与失败告警依据） | `workflow_id` ∈ wf01~wf06；`trigger` ∈ scheduled/manual；`status` ∈ running/success/failed；`scheduled_for`、`timezone`、`idempotency_key` 唯一、`started_at/finished_at`、`result_summary` JSONB 默认 `{}`、`error`、`triggered_by → users SET NULL`；索引 `(workflow_id, started_at)`、`(status, started_at)` |
| `keywords` | 发现关键词配置 | 唯一索引 `uq_keywords_keyword_language_country`（`lower(keyword), language, country_code`）；`language` 默认 ja、`country_code` 默认 JP、`priority` 默认 50、`enabled`、`category`（可空）、`run_frequency` ∈ daily/weekly/manual（默认 daily） |
| `discovery_run_items` | 运行明细与原始结果 | 唯一 `(run_id, normalized_url)`；FK run `CASCADE`、opportunity `SET NULL`；`raw_url`、`position`、`is_new`、`raw_item` JSONB |
| `page_snapshots` | 抓取页面快照 | FK opportunity `CASCADE`；HTTP 状态、最终 URL、`content_hash`、标题/描述/语言、`extracted` JSONB；索引 `(opportunity_id, fetched_at)` |
| `ai_evaluations` | AI 评估记录 | `status` ∈ pending/success/failed/skipped；provider/model/prompt_version/input_hash、request/response/suggestions、confidence、tokens、cost_usd；FK opportunity `CASCADE` |
| `submission_revisions` | 申请文案版本历史 | 唯一 `(submission_id, version)`；FK submission `CASCADE`、editor `SET NULL` |
| `external_api_usage` | 付费外部 API 用量与成本 | provider/operation/success/units/cost_usd/occurred_at/metadata（搜索预留记录含 `reserved` / `status=reserved\|unknown` / `recovery_reason` 等）；索引 `(provider, occurred_at)` |
| `notification_logs` | 通知发送记录 | channel/target/event_type/payload_summary/status/error；索引 `created_at` |
| `app_settings` | 应用配置/心跳 | `key` 主键、`value` JSONB、`updated_by`（FK users SET NULL）、`updated_at`；Sprint 1 写入 `worker.heartbeat` |

> 字段级定义以迁移文件 `database/migrations/versions/afcdd1e4197b_initial_schema.py`、`database/migrations/versions/9c1f4a7b2e10_sprint2_keywords_discovery.py` 与 ORM 模型为准，本文列出业务语义与关键约束。

## 3. 外键与级联关系

| 子表.列 | 父表 | ON DELETE | 说明 |
|---|---|---|---|
| `user_sessions.user_id` | users | CASCADE | 删除用户时清理会话（实际只禁用用户） |
| `opportunities.domain_id` | domains | RESTRICT | 有外链机会的域名不可删 |
| `opportunities.reviewer_id`、`submissions.approved_by/submitted_by`、`blacklist_domains.created_by`、`whitelist_domains.created_by`、`submission_revisions.edited_by`、`audit_logs.actor_id`、`app_settings.updated_by` | users | SET NULL | 保留业务/审计记录，仅置空用户引用 |
| `workflow_executions.triggered_by` | users | SET NULL | 人工补跑触发人禁用/删除后保留执行记录 |
| `discovery_run_items.run_id` | discovery_runs | CASCADE | 运行明细随运行记录删除 |
| `discovery_run_items.opportunity_id` | opportunities | SET NULL | 保留运行原始项 |
| `page_snapshots.opportunity_id`、`ai_evaluations.opportunity_id` | opportunities | CASCADE | 附属数据随机会删除 |
| `submissions.opportunity_id` | opportunities | RESTRICT | 有申请记录的商机不可删 |
| `submission_revisions.submission_id` | submissions | CASCADE | 文案版本随申请删除 |
| `backlinks.opportunity_id` | opportunities | RESTRICT | 有外链台账的商机不可删 |
| `backlinks.submission_id` | submissions | SET NULL | 保留外链，解除申请引用 |
| `link_checks.backlink_id` | backlinks | CASCADE | 验证记录随外链删除 |

## 4. 审计日志不可变触发器

迁移创建函数 `audit_logs_immutable()` 与触发器 `trg_audit_logs_immutable BEFORE UPDATE OR DELETE ON audit_logs`：

- 任何 `DELETE` 都会被拒绝并抛出 `audit_logs is append-only; DELETE is not allowed`。
- 任何 `UPDATE` 都会默认被拒绝并抛出 `audit_logs is append-only; UPDATE is not allowed`。
- **唯一例外**：删除用户触发外键 `ON DELETE SET NULL` 时，`actor_id` 由非空变为 `NULL`，且其余所有列（含 `actor_label`、action、before/after、时间等）逐列保持不变——此路径放行，以保留完整日志与 `actor_label` 快照。

> 说明：Sprint 1 计划中曾设想过「审计 SET NULL + 触发器全量禁止 UPDATE」，实测两者冲突（删除用户会被触发器拦截）。现行实现保留了 SET NULL 语义并把放行条件限制到最小。应用层不提供审计修改/删除接口，也不提供用户硬删除接口。

## 5. 迁移（Alembic）

迁移脚本位于仓库根 `database/migrations/`，配置文件为 `apps/api/alembic.ini`（`script_location = %(here)s/../../database/migrations`）。

### 5.1 在 Docker Compose 中执行（本地开发推荐）

```powershell
# 查看当前版本
docker compose exec api alembic current
# 升级到最新
docker compose exec api alembic upgrade head
# 回滚所有迁移（仅空库/开发环境使用）
docker compose exec api alembic downgrade base
# 再升级回去
docker compose exec api alembic upgrade head
```

> `api` 容器启动时**不会自动迁移**，部署/启动脚本显式执行 `alembic upgrade head`（见 `scripts/local-up.ps1`）。

### 5.2 在本机（宿主机）执行

```powershell
$env:DATABASE_URL = "postgresql+psycopg://backlinkpilot:<POSTGRES_PASSWORD>@127.0.0.1:5432/backlinkpilot"
cd apps\api
..\.venv\Scripts\python.exe -m alembic upgrade head
```

### 5.3 迁移验证（已在 Sprint 1 执行并通过）

1. 空库 `alembic upgrade head` 成功，版本 `afcdd1e4197b (head)`。
2. `alembic downgrade base` 成功清空全部表/函数/触发器。
3. 再次 `alembic upgrade head` 成功。
4. 自动测试 `apps/api/tests/test_migrations.py` 校验：表数量、关键列类型、`domains.domain` 唯一约束、`opportunities.normalized_url` 唯一约束、`jobs(status, scheduled_at)` 索引、`submissions` 提交必须有审批/证据 CHECK、审计日志不可篡改、外键 RESTRICT/CASCADE/SET NULL 行为。

### 5.4 Sprint 2 迁移 `9c1f4a7b2e10`（关键词元数据与初始种子）

- 升级内容：`keywords` 新增 `category TEXT NULL`、`run_frequency TEXT NOT NULL DEFAULT 'daily'`（CHECK `daily/weekly/manual`）；新增唯一索引 `uq_keywords_keyword_language_country ON (lower(keyword), language, country_code)`；写入 15 条初始关键词（9 日/JP、6 英/US，`notes='initial_seed_v1'`，`ON CONFLICT DO NOTHING`）。
- 回滚：`alembic downgrade afcdd1e4197b` 删除 `notes='initial_seed_v1'` 的种子行、唯一索引与两列。
- 种子文件：`database/seeds/initial_keywords.sql`（与迁移内容一致，可重复执行）。
- 本地修复步骤：`docker compose up -d api`（镜像已包含迁移）后执行 `docker compose exec api alembic upgrade head`，再启动 worker/web。
- 自动测试 `test_migrations.py` 已扩展校验本迁移升级/降级以及关键词唯一索引、种子数量；`test_sprint2_discovery.py` 覆盖关键词 CRUD 与 409 冲突。

### 5.5 Sprint 3（无新迁移）

- Sprint 3 **不新增表/列/迁移**，全部使用 Sprint 1 初始化的表：`page_snapshots`（每次页面抓取/抓取失败写一条，成功时 `extracted` 保存标题、描述、语言、正文摘录、链接样本、表单与 About/Contact/Privacy 标记，`content_hash` 为响应体 SHA-256）、`ai_evaluations`（每次评估写一条：`provider/model/prompt_version/input_hash/request/response/suggestions/confidence/status`，AI 关闭或硬拦时写 `status='skipped'`、`suggestions={"reason":"..."}`、`cost_usd=0`）、`external_api_usage`（AI 实际调用时记录用量与估算成本；未启用 AI 时不写）、`blacklist_domains` / `whitelist_domains`（CRUD 接口写入，全部留审计；黑名单 `expires_at` 为空的条目长期有效，过期条目不参与风控）、`jobs`（`fetch_evaluate_opportunity` 任务，payload 含 `opportunity_id`、`force_fetch`；Worker 行锁消费并按 `attempts/max_attempts` 重试）。
- 评分与风险结果落在 `opportunities`：`quality_score`（0–100 整数）、`score_breakdown`（JSONB：`scoring_version=rule-v1`、六维权重与明细、规则分/AI 分、档位、`auto_approved=false`、`requires_human_review`、`uncertainties`、`risk_evidence`、`evaluated_at` 等）、`risk_flags`（JSONB 字符串数组，如 `BLACKLISTED`、`PAID_LINK_REQUIRED`、`CAPTCHA_DETECTED`、`AI_FAILED`）、`hard_block_reason`、`free_status`、`exchange_status`、`automation_policy`、`page_status`、`review_status`。
- 审计新增动作：`opportunity.evaluate_requested`、`blacklist.domain_added/updated/removed`、`whitelist.domain_added/updated/removed`（写操作需管理员/运营角色 + CSRF）。
- 迁移验证仍为 `upgrade head → downgrade base → upgrade head`（当时 head 为 `9c1f4a7b2e10`），`test_migrations.py` 继续通过。

### 5.6 Sprint 4 迁移 `c4f8a2d6e910`（申请模板元数据与表单字段）

- 升级内容：`submissions` 新增 `template_version TEXT NULL`、`model_version TEXT NULL`、`form_fields JSONB NOT NULL DEFAULT '[]'::jsonb`，用于记录生成草稿时采用的日语/英语模板版本、渲染模型版本以及目标网站表单需填写的字段清单；不改变既有列与约束，不新增表。
- 回滚：`alembic downgrade 9c1f4a7b2e10` 删除上述三列。
- 迁移验证：临时空库 `upgrade head` 成功（版本 `c4f8a2d6e910 (head)`）→ `downgrade base` 成功清空 → 再 `upgrade head` 成功；`test_migrations.py` 新增 `test_submissions_sprint4_template_columns_and_form_fields_default` 校验列、默认值与写入。
- 申请与审核数据落在既有表：`submissions`（状态、人工批准/提交人及时间、`evidence_urls`、`execution_note`、`response_status`/`response_note`/`follow_up_at`、模板元数据）、`submission_revisions`（草稿每次创建/编辑/状态变更保存版本历史，含编辑人/时间/修改说明）、`blacklist_domains`/`whitelist_domains`（域名规则）、`audit_logs`（全部状态变化）。
- 审计新增动作：`opportunity.approved`、`opportunity.rejected`、`opportunity.needs_research`、`opportunity.verified`、`opportunity.domain_blocked`、`opportunity.domain_whitelisted`、`blacklist.domain_added/updated`、`whitelist.domain_added`、`submission.created`、`submission.updated`、`submission.marked_ready`、`submission.approved`、`submission.marked_submitted`、`submission.response_recorded`。
- 门禁保护在应用层实现（`apps/api/app/submissions/service.py` 的 `evaluate_ready_gate`）：机会必须已人工批准、非硬拦、非有效黑名单、页面非 blocked、`free_status=free`、`exchange_status=no_exchange`、`automation_policy != prohibited`、方式必须为人工提交（`form_manual`/`email_manual`/`editorial_manual`）、目标入口/主题/正文齐全；全部通过才允许 `ready`。

### 5.7 Sprint 5 迁移 `5d7e9b1c3a20`（外链验证）

- 升级内容：新增索引 `ix_backlinks_referring_page_url ON backlinks(referring_page_url)`；新增函数 `link_checks_immutable()` 与触发器 `trg_link_checks_immutable BEFORE UPDATE OR DELETE ON link_checks`，阻止修改/删除验证历史（抛出 `link_checks is append-only`）。
- 回滚：`alembic downgrade c4f8a2d6e910` 删除触发器、函数与索引。
- 数据写入：验证结果只追加到 `link_checks`，并回写 `backlinks` 的 `link_status`、`indexability`、`first_verified_at`、`last_checked_at`、`last_http_status`、`canonical_url`；状态变化通知写入 `notification_logs`（`channel='in_app'`）；定时与手动任务写入 `jobs`（`job_type='check_link'`）。
- 审计新增动作：`backlink.created`、`backlink.check_requested`。
- 迁移验证：本地临时空库 `upgrade head → downgrade base → upgrade head` 通过；`test_sprint5_api.py` 校验索引存在与触发器拒绝 UPDATE/DELETE。

### 5.8 审计整改 P1-03 迁移 `7b2e4f6a8c10`（政策人工核实记录）

- 升级内容：`opportunities` 新增 `policy_verification JSONB NOT NULL DEFAULT '{}'::jsonb`，用于保存四项政策（`free_status` / `exchange_status` / `automation_policy` / `submission_method`）的人工核实记录。每条记录包含核实值、核实人、核实时间、证据 URL、证据摘录/说明；机器推断字段与 `score_breakdown.policy_assessment` 保持独立，不自动写成人工资格。
- 回滚：`alembic downgrade 5d7e9b1c3a20` 删除 `policy_verification`。
- 失效规则：政策字段被重新评估、人工修改或分析任务更新后，`prune_stale_policy_verifications()` 会删除对应旧核实记录；需要重新人工核实才能通过 ready 门禁。
- 门禁变化：`evaluate_ready_gate()` 要求四项人工核实记录完整且与当前字段值一致；`ready` 需逐项确认免费、无需互链、当前人工提交方式（旧 `rules_confirmed` 不再替代）。
- 迁移验证：`test_migrations.py::test_opportunities_sprint6_policy_verification_column_and_default` 校验列存在与默认空对象；`test_policy_verification.py` 覆盖门禁、核实证据、政策变化失效与硬性规则不可绕过。

### 5.9 审计整改 P1-04 迁移 `b1c2d3e4f5a6`（工作流调度执行记录）

- 升级内容：新增表 `workflow_executions`（UUID 主键、`workflow_id`/`trigger`/`status` CHECK 约束、`scheduled_for`、时区、起止时间、结果摘要 JSONB、错误、`triggered_by` FK `SET NULL`）；唯一约束 `uq_workflow_executions_idempotency_key` 保证同一调度槽位只成功/运行中一次；索引 `(workflow_id, started_at)`、`(status, started_at)`。
- 回滚：`alembic downgrade 8d4e6f8a0b12` 删除索引与表（不影响既有业务表）。
- 幂等键：定时执行使用 `scheduled:{workflow_id}:{slot_start_iso}`，人工补跑使用 `manual:{workflow_id}:{uuid}`；已有 success/running 定时记录时返回 `ALREADY_EXECUTED`，失败记录允许同槽位重试并复用原记录（不重复通知）。
- 迁移验证：`apps/api/tests/test_migrations.py` 与 `test_workflow_scheduler.py` 在迁移库上验证建表、唯一键、执行记录落库、幂等/补跑/权限/审计。
- 配置：`WORKFLOW_SCHEDULER_INTERVAL_SECONDS`（生产必填 60，0 禁用）；旧 `LINK_SCHEDULER_INTERVAL_SECONDS` 仅作兼容回退：新变量未设置时 Worker 会打印弃用告警并采用旧值，生产部署预检会拒绝未显式设为 60 的配置。

### 5.10 审计整改 P2-04 计费预留回收口径（无新迁移）

- `external_api_usage` 在搜索调用前写入预留行（`metadata.reserved=true`、`metadata.status="reserved"`、`cost_usd=unit_cost`）。
- 正常路径由 `finalize_search_usage` 落账：DeepSeek 仅成功计费，Brave 按已外发请求计费；未外发则释放预留。
- 进程崩溃遗留的超时预留由 `recover_stale_search_reservations` 回收（`apps/api/app/discovery/service.py`，由 `workflows/scheduler.py` 在每次工作流执行前调用）：超过 `SEARCH_RESERVATION_TIMEOUT_MINUTES`（默认 15）的预留改为 `success=false`、`cost_usd` 保留单次预留成本、`metadata.reserved=false`、`metadata.status="unknown"`、`metadata.recovery_reason="reservation_lease_expired"`、`recovered_at`；已 finalized 行不变。
- 未知占用口径（P2-06）：Brave（`per_request`）保守保留单次成本（`attempts=1`、`external_request_count=1`、`billed_request_count=1`、`billed_basis=conservative_attempt`、`cost_basis=conservative`）；DeepSeek（`success_only`）无法从响应确认是否计费，**不再归零**，同样保留单次单位成本占用预算（`attempts=1`、`external_request_count=1`、`billed_request_count=0`、`billed_basis=unknown`、`cost_basis=unknown`）。两者均标记 `budget_status=unknown_reserved`、`reconcile_required=true`，在人工对账前可用预算不会被抬高。
- 人工对账：`reconcile_search_usage(db, usage_id, confirmed_cost_usd, confirmed_requests, by, note)` 或命令 `python -m app.cli reconcile-search-usage --usage-id <uuid> --confirmed-cost <USD> --confirmed-requests <N> --by <操作人> --note <依据>`。仅接受 `status=unknown` 且 `reconcile_required=true` 的行（`FOR UPDATE` 行锁）；确认成本为 0 时写 `status=failed`、`billed_basis=confirmed_zero`、`cost_basis=none` 并释放占用，确认成本大于 0 时写 `status=completed`、`billed_basis=confirmed_actual`、`cost_basis=actual`；两种情况均写 `budget_status=settled`、`reconcile_required=false`、`reconciled_by/at/note`、`pre_reconcile` 旧值与 `final_cost_usd`。已对账/正常终结记录拒绝重复对账。
- 回收操作按行锁（`FOR UPDATE SKIP LOCKED`）与 `metadata.status="reserved"` 条件保证幂等，重复 tick 不会重复计费。
- 计费字段口径（L1）：`usage_metadata` 与运行摘要记录 `attempts`、`external_request_count`、`billed_request_count`、`billed_basis`、`cost_basis`、`budget_status` 与 `reconcile_required`。预留行 `attempts=0`、`external_request_count=0`、`billed_basis="none"`；最终化后仅在搜索成功或已外发请求时 `attempts=1`；`billed_basis="actual"` 表示成功请求计费，`"conservative_attempt"` 表示 Brave 本地连接失败按尝试保守计费，`"none"` 表示不计费；超时未知行为 `unknown`（DeepSeek）/`conservative_attempt`（Brave），对账后为 `confirmed_actual`/`confirmed_zero`。`cost_basis` 在运行摘要中区分 `actual`/`conservative`/`none`，未知占用行区分 `unknown`。`budget_status` 为 `settled`（已结算/已释放）或 `unknown_reserved`（未知占用待对账）。

## 6. 备份与恢复（Sprint 6 部署时纳入定时任务）

> 生产端口未对公网开放；以下命令在项目根目录执行。

```powershell
# 逻辑备份（自定义格式，便于选择性恢复）
docker compose exec -T postgres pg_dump -U backlinkpilot -d backlinkpilot -Fc -f /tmp/backlinkpilot.dump
docker compose cp postgres:/tmp/backlinkpilot.dump .\data\backups\backlinkpilot-$(Get-Date -Format yyyyMMdd-HHmmss).dump
# 恢复到一个空库（示例库名 backlinkpilot_restore）
docker compose exec -T postgres createdb -U backlinkpilot backlinkpilot_restore
docker compose cp .\data\backups\<file>.dump postgres:/tmp/restore.dump
docker compose exec -T postgres pg_restore -U backlinkpilot -d backlinkpilot_restore --no-owner /tmp/restore.dump
```

- 数据库数据卷：`backlinkpilot_postgres_data`（挂载到容器内 `/var/lib/postgresql`，PostgreSQL 18 的 `PGDATA=/var/lib/postgresql/18/docker`）。
- `data/backups/` 已加入 `.gitignore`，不会进入 Git。
- 建议保留策略（Sprint 6 确认）：每日备份保留 14 天、每周备份保留 8 周；与服务器现有 `/opt/jpqm` 备份错开时间。

## 7. 数据保留与清理约定

- `audit_logs`：只增不改，保留至少 1 年；本 Sprint 未实现自动归档。
- `user_sessions`：过期/吊销会话保留作审计线索；后续 Sprint 可增加定期清理任务（保留期需先确认）。
- `users`：不硬删除，仅 `is_active=false` 禁用；审计日志保留 `actor_label` 快照。
- `external_api_usage`、`notification_logs`：作为成本与通知追溯依据保留。
- `jobs`：保留最近执行记录；后续 Sprint 增加已完结任务的归档/清理策略。

## 8. 变更流程

1. 修改 `apps/api/app/models/__init__.py`。
2. 生成新迁移：`cd apps\api; .\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "<说明>"`（需设置指向开发库的 `DATABASE_URL`）。
3. 人工审阅迁移（CHECK 约束、索引、外键删除策略、审计触发器）。
4. 在空库/副本库验证 `upgrade head → downgrade base → upgrade head`。
5. 更新本文件与 `docs/DEPENDENCIES.md`（如版本变化），补充测试并更新 README/CHANGELOG。
6. 生产迁移前先备份，且必须单独获得用户确认。
