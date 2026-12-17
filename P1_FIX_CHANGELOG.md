# BacklinkPilot P1 整改变更记录

- 基线（首轮 P1 整改时）：`main` @ `3211067`；二轮审计同步时当前 `main` 为 `69c0cae` + 未提交工作树（二轮 P1-05/P1-06/P2-05~P2-09 改动见 `P1_2ND_FIX_CHANGELOG.md`，本文件不改写二轮事实）
- 日期：2026-12-16
- 历史说明：以下各节测试计数（如 174/178/189/192/194 passed、Worker 16 OK、34 文件/41 链接）均为对应整改时点的仓库本地运行结果，不代表已提交版本或生产已验证；最新全量结果见 `P1_2ND_FIX_TEST_REPORT.md`。
- 范围：审计报告 P1-01 ~ P1-04 本地实现与验证；**未提交、未部署、未触碰生产**。

## P1-01 SSRF DNS 校验与实际连接绑定

- 改动文件：`apps/api/app/discovery/http.py`、`apps/api/tests/test_ssrf_pinning.py`（新增）、`docs/SECURITY.md`。
- 行为变化：预检解析后固定已校验 IP 建立连接，Host 头与 TLS SNI 保留原域名；禁止连接阶段重新解析域名；重定向每跳独立解析、校验并固定，阻断 `127.0.0.1`、`169.254.169.254`、`100.100.100.200`、IPv4-mapped IPv6 等私网目标；连接失败只在已校验 IP 之间回退。
- 测试：`apps/api/tests/test_ssrf_pinning.py` 覆盖 IP/Host/SNI 绑定、DNS rebinding、不调用系统 DNS、混合公网/私网记录拒绝、重定向私网阻断、逐跳固定、回退不重解析。

## P1-03 政策核实与 ready 门禁收紧

- 迁移：`database/migrations/versions/7b2e4f6a8c10_sprint6_policy_verification.py`（`opportunities.policy_verification` JSONB 字段）。
- 改动文件：`apps/api/app/submissions/service.py`、`apps/api/app/routers/submissions.py`、`apps/api/app/routers/opportunities.py`、`apps/api/app/schemas.py`、`apps/api/app/analysis/service.py`、`apps/api/app/routers/opportunity_reviews.py`、`apps/api/tests/test_policy_verification.py`（新增）、`apps/api/tests/test_policy_inference.py`、`apps/api/tests/test_sprint4_api.py`、前端机会/提交详情页与 `labels.ts`/`types.ts`、`docs/AUTO_POLICY_INFERENCE.md`、`docs/DATABASE.md`。
- 行为变化：机器推断状态与人工核实记录分离；`/opportunities/{id}/verify` 记录四项政策的人工核验（核实人、时间、证据 URL、说明，缺证据拒绝）；ready 必须四项独立确认，通用 `rules_confirmed` 不再替代；政策值变化或与当前字段不一致时旧核实自动失效；硬性阻断（付费/互链等）不可被人工核验、白名单或勾选绕过；ready/approve 阶段均检查门禁。
- 安全默认：存量机会迁移后默认无人工核实，需运营重新核验。

## P1-02 登录 IP/账号联合限速与可信代理边界

- 迁移：`database/migrations/versions/8d4e6f8a0b12_login_rate_limits.py`（新增 `login_rate_limits` 表）。
- 改动文件：`apps/api/app/login_limits.py`（新增）、`apps/api/app/routers/auth.py`、`apps/api/app/deps.py`、`apps/api/app/config.py`、`.env.example`、`apps/api/tests/test_auth.py`、`apps/api/tests/test_config.py`。
- 行为变化：仅当直连 peer 属于 `TRUSTED_PROXY_CIDRS` 时才解析 `X-Forwarded-For` 且取可信代理追加的最右值；实现单 IP、IP+账号、账号跨 IP 三层限速；不存在账号与存在账号返回一致的锁定响应防枚举；成功登录清理计数；锁定期到期恢复；新增配置项与范围校验。
- 默认阈值：单 IP 15 分钟内 20 次失败；同 IP+账号连续失败 5 次仅锁定该 IP+账号组合（不写全局 `user.locked_until`）；账号跨 IP 15 分钟内累计 10 次失败才触发账号级全局锁定；均可按配置调整，可信代理默认为空。

## P1-04 默认模式下 WF-01..06 全量调度

- 迁移：`database/migrations/versions/b1c2d3e4f5a6_workflow_scheduler.py`（新增 `workflow_executions` 表）。
- 新增文件：`apps/api/app/workflows/scheduler.py`、`apps/api/app/routers/workflows.py`、`apps/web/src/app/(protected)/workflows/page.tsx`、`apps/api/tests/test_workflow_scheduler.py`。
- 改动文件：`workers/backlink_worker/backlink_worker/main.py`、`workers/backlink_worker/backlink_worker/config.py`、`workers/backlink_worker/tests/test_sprint5_worker.py`、`apps/api/app/main.py`、`apps/api/app/models/__init__.py`、`apps/api/app/routers/internal.py`、`apps/api/app/schemas.py`、`apps/web/src/components/ProtectedNav.tsx`、`apps/web/src/lib/labels.ts`、`apps/web/src/lib/types.ts`（及相关页面展示）。
- 行为变化：`N8N_ENABLED=false` 默认配置下 Worker 内置调度器按配置时刻调度 WF-01..06（沿用内部 token 调内部端点）；Worker 停机/重启后单 tick 只补最近遗漏周期；幂等键（scheduled + workflow + 周期槽 / manual + 请求）保证重复 tick 不产生重复任务或通知；单项 workflow 失败独立隔离、记录失败并生成站内通知，可在同周期重试；新增 `GET /api/v1/workflows` 执行状态查询与 `POST /api/v1/workflows/{workflow_id}/run` 人工补跑（operator/admin、CSRF、审计 action `workflow.manual_run`）；后台 `/workflows` 页面展示最近/下次时间、状态、失败原因与补跑按钮；旧 `LINK_SCHEDULER_INTERVAL_SECONDS` 兼容，新增配置校验。n8n JSON 保留为可选，不删除端点。

## 文档与配置同步

- `.env.example`、`README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/OPERATIONS_MANUAL.md`、`docs/DATABASE.md`、`docs/SECURITY.md`、`docs/AUTO_POLICY_INFERENCE.md`。
- 文档统一工作流交付口径：API 已实现 / 默认自动执行 / 执行记录+人工补跑 / n8n JSON 未导入联调 / 必须启用 n8n 的功能：无。

## 复审整改（2026-12-17）

针对 `P1_CODE_REVIEW.md` 的 M1–M5、O1、O2 逐项整改并回归验证：

- **M1（P1-02 阻断）**：`apps/api/app/routers/auth.py` 仅当 `outcome.account_locked`（跨 IP 账号维度达保守阈值）时写全局 `user.locked_until` 与 `account_locked` 审计；单 IP+账号 5 次失败仅由 `login_rate_limits` 的 `ip_account` 记录拦截，另一 IP 仍可正常登录。`apps/api/tests/test_auth.py` 更新为“单 IP 失败锁定组合但不全局锁账号”，新增跨 IP 正确密码 200 与 `locked_until is None` 断言。
- **M2（P1-04）**：`apps/api/app/workflows/scheduler.py` 增加 `running` 执行租约超时（`RUNNING_LEASE_TIMEOUT`）：陈旧 `running` 视为失败可在同槽位复用重跑，近期 `running` 仍跳过以防并发重复；`apps/api/tests/test_workflow_scheduler.py` 新增陈旧回收、近期跳过两条回归。
- **M3（P1-04）**：`apps/api/app/routers/workflows.py` 人工补跑遇 `AppError` 也写 `workflow.manual_run` 失败审计（含错误码/信息）；`test_workflow_scheduler.py::test_manual_run_app_error_records_failed_audit` 覆盖。
- **M4（P1-03 口径）**：统一 `P1_FIX_PLAN.md` 等文档口径：不单独建历史表、不持久化 `expired` 状态；政策变化后旧核实记录立即从活跃 `policy_verification` 删除使门禁失效，历史由 `audit_logs` 的 before/after 快照保留，UI 展示“已核验/未核验”并提示重新核验；`test_policy_verification.py` 覆盖失效清理与门禁阻断。
- **M5（P1-04 文档）**：`docs/N8N_WORKFLOW_GUIDE.md` 第五节改为 Worker 默认每 60 秒 tick 调度 WF-01~06（`WORKFLOW_SCHEDULER_INTERVAL_SECONDS`，兼容 `LINK_SCHEDULER_INTERVAL_SECONDS`），n8n 为可选定时源及同时启用时的幂等说明。
- **O1（P1-03）**：`apps/api/app/routers/opportunity_reviews.py` 核验操作不再覆盖 `opportunity.review_note`；核验说明仅存 `policy_verification[*].evidence_note` 与审计；测试断言原审核备注保留。
- **O2（P1-01 测试与代理）**：`apps/api/tests/test_ssrf_pinning.py` 新增本地自签名证书/真实 TLS 握手测试（`tests/fixtures/` 自签证书），验证固定 IP 连接时 SNI 与证书主机名校验按原域名生效；同时发现 Windows 系统代理（`httpx` 默认 `trust_env=True`）会走 `httpcore` 代理路径并丢弃 `sni_hostname` 导致证书按 IP 校验失败，已在 `apps/api/app/verification/service.py`、`apps/api/app/analysis/service.py`、`apps/api/app/discovery/service.py`（公共 provider）设置 `trust_env=False`，`docs/SECURITY.md`、`docs/ARCHITECTURE.md` 同步说明。
- **文档更新**：`docs/SECURITY.md` 修正单 IP/账号锁定口径并补充出站代理说明；`docs/ARCHITECTURE.md` 9.2 补充 IP 固定与 `trust_env=False`；`docs/KNOWN_ISSUES.md` 更新测试计数；`P1_FIX_PLAN.md` 同步 M4 口径。全量检查结果见 `P1_FIX_TEST_REPORT.md`（日志 `.check_p1_revision.log`）。

## 未包含

- 未创建 git 提交、未部署、未执行生产或 Docker 端到端验证。

## P2 整改（2026-12-17，按用户确认的方案 A 执行）

### P2-01 文档归档与链接检查

- 改动文件：`.gitignore`、`scripts/check_doc_links.py`（新增）、`scripts/check.ps1`、`docs/ACCEPTANCE_REPORT.md`。
- 行为变化：README 引用的交付文档与规格书纳入版本库，`docs/账号密码.txt` 等敏感文件仍保持忽略；新增文档链接检查（初版 28 个 Markdown / 41 个本地链接，L2 整改后纳入根目录 Markdown 为 34 个 / 41 个），并纳入一键检查；验收报告更新为本轮实测结果与未覆盖范围。

### P2-02 工作流交付状态说明统一

- 改动文件：`README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/OPERATIONS_MANUAL.md`、`P1_FIX_PLAN.md`。
- 行为变化：统一为「API 已实现 / Worker 默认自动调度 WF-01~06 / 执行记录+人工补跑 / n8n JSON 仅模板未导入联调 / 必须启用 n8n 的流程：无」；修正 N8N 指南第五节与现状不一致的旧说明。

### P2-03 canonical 变化独立风险提示

- 改动文件：`apps/api/app/verification/service.py`、`apps/api/app/routers/backlinks.py`、`apps/api/app/fetching/extract.py`（沿用 canonical 解析）、API/前端展示文件、`apps/api/tests/test_sprint5_verification.py`。
- 行为变化：区分 HTTP 最终 URL 与 `<link rel=canonical>`；canonical 与**最终 URL（重定向后的地址）**不同（含跨域、指向不存在页面、指向内网地址）时打独立 `canonical_mismatch` 风险标记并发送去重的 `link_canonical_mismatch` 站内通知，不直接判定外链失效；canonical 目标不会被主动抓取，内网 canonical 仍受 P1-01 出站阻断保护。
- 测试：跨域 canonical、canonical 指向不存在页面、canonical 指向内网地址只产生风险标记且不产生额外抓取；负控（临时令判定恒 False）两测试变红，恢复后通过。

### P2-04 搜索 API 预算原子预留与计费口径

- 改动文件：`apps/api/app/discovery/service.py`、`apps/api/app/config.py`、`apps/api/app/discovery/providers/search.py`、前端发现运行展示与类型、`apps/api/tests/test_p2_discovery_budget.py`（新增）。
- 行为变化：`reserve_search_call` 在 PostgreSQL 事务内使用 `pg_advisory_xact_lock(0x424C5001)` 完成预算检查与预留，提交后调用供应商；请求未外发则释放预留，已外发则按供应商规则记账；`finalize_search_usage` 区分 DeepSeek（仅成功计费，失败不计）与 Brave（按外发请求计费，失败也计，未外发不计）；`DiscoveryRun` 记录尝试数、外部请求数、成功/计费请求数与计费说明；默认预算 0、搜索 API 保持关闭。
- 测试：预留后第二次超预算拒绝、两线程并发不越界、失败计费规则、execute 成功/失败 429 审计路径；负控（临时去掉预留成本判断）预算原子预留测试变红，恢复后通过。

## 未包含（P2 完成后更新）

- 仍未创建 git 提交、未部署、未执行生产或 Docker 端到端验证。

## P2 代码复审整改（2026-12-17）

- **M1（P2-03 canonical 基准）**：`apps/api/app/verification/service.py:266` 改为用 HTTP 最终 URL `final_url` 比较 canonical；通知文案改为「页面 canonical 与最终 URL 不一致」。`apps/api/app/routers/backlinks.py` 的 `_serialize` 新增 `final_url` 入参，并批量读取每个外链最近一次成功检查的 `final_url`（失败检查不覆盖），列表/详情接口的风险标记与检查结果保持一致。`apps/api/tests/test_sprint5_verification.py::test_canonical_mismatch_uses_final_url_after_redirect` 覆盖：重定向后 canonical 等于最终 URL 不报风险且详情/列表序列化为空；后续失败检查不改变风险标记；重定向后 canonical 指向来源地址时正确报风险。
- **M2（P2-04 搜索成功后的异常计费摘要）**：`apps/api/app/discovery/service.py` 新增 `search_request_succeeded` 标志；`provider.search` 成功后即使后续候选处理/入库/事务抛异常，`except ProviderError` 与 `except Exception` 分支的 `metadata["billing"]` 仍按搜索请求成功生成，且未完成 finalize 时按搜索成功状态 finalize，避免 DeepSeek/Brave 的 run billing 摘要与 `ExternalApiUsage` 实际成功扣费不一致。新增参数化测试 `test_search_success_then_post_processing_failure_preserves_success_billing`（Brave/DeepSeek），全量检查通过（当次 pytest 189 passed、Worker 16 OK、前端 16 passed、构建通过；M3 整改后最新为 pytest 192 passed）。

### M3（P2-04 崩溃遗留的搜索计费预留自动回收）

- 改动文件：`apps/api/app/discovery/service.py`、`apps/api/app/workflows/scheduler.py`、`apps/api/app/config.py`、`.env.example`、`apps/api/tests/test_p2_discovery_budget.py`、相关文档。
- 行为变化：新增 `SEARCH_RESERVATION_TIMEOUT_MINUTES`（默认 15，范围 1–1440）；`recover_stale_search_reservations()` 使用 `FOR UPDATE SKIP LOCKED` 选取超过超时且 `metadata.reserved=true`、`metadata.status="reserved"` 的行，标记为 `success=false`、`reserved=false`、`status="unknown"`，记录 `recovered_at` 与 `recovery_reason="reservation_lease_expired"`；成本按供应商规则保守处理（DeepSeek 失败不计费→0；Brave 按外发请求→保留单次成本并 billed=1），不修改已 finalized 行，重复执行幂等。`workflows/scheduler.py::execute_workflow` 在定义校验后、槽位早退前调用回收，即使本 tick 为 `ALREADY_EXECUTED`/`STALE_CYCLE` 也会执行，回收异常回滚并记录日志、不阻塞工作流。
- 测试：`test_p2_discovery_budget.py` 新增 `test_recover_stale_search_reservations_marks_unknown_with_provider_rules`、`test_recover_stale_search_reservations_respects_timeout_and_is_idempotent`、`test_workflow_tick_recovers_stale_search_reservations`。定向测试 32 passed；负控（临时令回收计费 `billed=False`）两测试失败（exit 1），恢复后通过；全量 `scripts/check.ps1` 通过（pytest 192 passed）。
- 说明：未新增数据库迁移，复用 `ExternalApiUsage.usage_metadata` 记录预留/回收信息。
- 后续口径变更（二轮 P2-06）：上述“DeepSeek 失败不计费→0”仅为本节整改当时的实现快照；二轮 P2-06 改为超时未知预留保留单次单位成本（`cost_basis=unknown`、`budget_status=unknown_reserved`、`reconcile_required=true`），直到人工对账确认未计费才释放预算，详见 `P1_2ND_FIX_CHANGELOG.md` 与 `docs/DATABASE.md` 5.10。

### L1/L2（P2 复审低优先级口径整改）

- **L1（P2-04 计费口径）**：`apps/api/app/discovery/service.py` 统一 `_billing_summary`、`reserve_search_call`、`finalize_search_usage`、`recover_stale_search_reservations` 的计费字段：`attempts` 仅在搜索成功或 `external_request_count > 0` 时为 1，否则为 0；新增 `billed_basis`（`none` / `actual` / `conservative_attempt`）；预留行写入 `attempts=0`、`external_request_count=0`、`billed_basis="none"`；Brave 本地连接失败仍按保守策略计 1 次尝试与费用，但通过 `conservative_attempt` 与供应商确认账单区分。`apps/api/tests/test_p2_discovery_budget.py` 新增预算阻断 0 attempts 与 Brave 本地连接失败保守计费两项测试；负控（临时将 `attempts` 恒置 1）按预期失败（exit 1），恢复后定向 13 passed。同步更新 `docs/OPERATIONS_MANUAL.md`、`docs/DATABASE.md`、`docs/DISCOVERY_PROVIDER_GUIDE.md`。
- **L2（P2-01 文档链接扫描范围）**：`scripts/check_doc_links.py::_doc_files()` 纳入根目录 `*.md`（合并 `docs/**/*.md`、去重排序），当前检查通过 34 个 Markdown 文件 / 41 个本地链接。
- **全量验证（2026-12-17）**：`scripts/check.ps1` 退出码 0（全部检查通过），pytest 194 passed、Worker 16 OK、前端 16 passed、Next build 15 路由、文档链接 34 文件 / 41 链接。
