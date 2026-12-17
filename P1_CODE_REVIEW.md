# P1 代码复审报告

- 当前状态同步（2026-12-17 二轮审计整改后）：本报告是 P1-01~P1-04 首轮复审的历史记录；下文“不通过”为当时结论，后续整改复核见第五节。P2-01~P2-04 已完成（见 `P2_CODE_REVIEW.md`），二轮审计 P1-05、P1-06、P2-05~P2-09 也已完成本地实现与自动化验证（见 `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`）。代码基线：`main` @ `69c0cae` + 未提交工作树；**未创建 git 提交、未部署、未做生产验证**。
- 历史测试计数说明：本报告中的 pytest 174/178/194 等为各次复审时点的仓库本地运行结果（当时工作树），不代表已提交版本，也不代表生产已验证；最新结果以 `P1_2ND_FIX_TEST_REPORT.md` 为准。
- 复审日期：2026-12-16
- 复审范围：`P1_FIX_PLAN.md` 的 P1-01 ~ P1-04 当前工作区改动（未提交）
- 复审依据：源码、测试、`scripts/check.ps1` 全量检查日志 `.check_p1_final.log`
- 已有自动化验证：pytest 174 通过、worker unittest 16 通过、vitest 16 通过、typecheck/build 通过（日志末行 `全部检查通过。` `EXIT:0`）
- 复审整改复核（2026-12-17）：M1–M5、O1、O2 已闭环，聚焦复核通过，详见第五节；未提交、未部署。

## 一、复审结论

**不通过，需整改后复审。**

P1-01、P1-03、P1-04 的主流程基本按计划落地，但 P1-02 存在一项直接违反验收口径的阻断问题（单 IP 少量失败可全局锁死管理员账号），P1-04 还存在重启后 `running` 记录永久跳过、人工补跑 AppError 缺审计等缺口。修复并补充回归测试后，建议再做一次聚焦复审。

## 二、问题清单（按优先级）

### M1（阻断，P1-02）单 IP 5 次失败会写全局 `user.locked_until`，可轻易锁死管理员

- 证据：
  - `apps/api/app/routers/auth.py:127`：`locked = outcome.pair_locked or outcome.account_locked`
  - `apps/api/app/routers/auth.py:135`：任一维度命中即写 `user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)`
  - `apps/api/app/routers/auth.py:172-175`：登录时即使其他 IP 未触发限速，只要 `user.locked_until > now` 就返回 `block="account"` → 429 `AUTH_LOCKED`
  - `apps/api/tests/test_auth.py:100-126`：现有测试把「同 IP 第 5 次失败 → 全局 `locked_until` + 后续正确密码也 429」固化为预期
- 影响：攻击者从单个 IP 对管理员账号提交 5 次错误密码，即可让管理员在 15 分钟内**从任意 IP 都无法登录**；每 15 分钟重复 5 次即可持续锁死，直接违反 P1-02 验收「正常管理员不会因少量恶意请求而持续锁定」。
- 建议修法：
  1. 仅当 `outcome.account_locked`（跨 IP 分布式账号维度达到保守阈值）时写 `user.locked_until` 并记全局 `account_locked` 审计；
  2. 单 IP+账号的 `pair_locked` 依赖 `login_rate_limits` 中 `ip_account` 记录生效即可（现有 `check_login_blocks` 已会拦截同 IP+同账号）；不要污染全局 `user.locked_until`；
  3. 更新 `test_five_failed_logins_lock_account_for_configured_minutes`，并新增回归测试：同 IP 第 5 次失败后，该 IP 得到 429，但**另一 IP 登录正确密码应 200**、`user.locked_until is None`；保留 `test_distributed_account_attack_uses_conservative_threshold`（10 个不同 IP 才全局限锁）。
- 备注：`login_limits.py` 的三层限速结构本身合理；问题集中在路由层把 `pair_locked` 也映射成了全局账号锁。

### M2（高/中，P1-04）`running` 执行记录无租约/超时恢复，重启遇到执行中会永久跳过该槽位

- 证据：`apps/api/app/workflows/scheduler.py:247`（及 `:286`）对 `existing.status in {"success", "running"}` 一律返回 `ALREADY_EXECUTED`；`models` 中没有 `running` 租约/超时字段恢复逻辑。
- 场景：Worker/API 在 `execute_workflow` 把记录置为 `running` 后、置为 `success/failed` 前崩溃或重启。重启后同一槽位只看到永久 `running`，永远返回 `ALREADY_EXECUTED`；每日/每周槽位一旦错过只能等下一个周期，违反「重启不永久错过」。
- 建议：增加 running 租约或最大执行超时（例如用 `started_at` 判定超过合理时长视为陈旧失败，允许同槽位复用重跑），并补测试：陈旧 `running` 会被回收重跑、近期 `running` 仍跳过以防并发重复；或在文档/审计口径中明确极限，但目前按验收建议修实现。

### M3（中，P1-04）人工补跑遇 `AppError` 不写 `workflow.manual_run` 审计

- 证据：`apps/api/app/routers/workflows.py:67-68` 直接 `raise`，仅 `except Exception` 分支（`:69-70`）写失败审计；成功路径在 `:87` 写审计。
- 场景：`_ACTIONS`/工作流动作抛出 `AppError` 时，执行记录为 failed（由 scheduler 写），但人工补跑审计缺失，审计链不完整。
- 建议：对已产生执行记录的 `AppError` 也写 `workflow.manual_run` failed 审计（带错误码/错误信息）后再抛出；补 monkeypatch 抛 `AppError` 的用例断言审计存在。若 404 `WORKFLOW_NOT_FOUND` 之前无执行记录，可单独决定是否审计。

### M4（中/低，P1-03）核实状态 `expired` 与历史保留未按计划落地

- 证据：
  - `P1_FIX_PLAN.md:101-110` 要求核实状态 `verified/unverified/expired`、可建历史表/保留历史、UI 展示失效状态；
  - 实际 `apps/api/app/submissions/service.py:77-91` 的 `prune_stale_policy_verifications` 只是从 `policy_verification` 字典中删掉不匹配字段；UI（`apps/web/src/app/(protected)/opportunities/[id]/page.tsx:268` 附近）只有「已核验/未核验」两态；失效历史只存在 `audit_logs` 的 before/after 快照里。
- 影响：政策变化后旧确认确实失效（ready 门禁会拦），且审计有快照，不绕过安全门禁；但与计划写的 `expired` 状态、历史表/UI 失效展示不一致。需要么补齐实现，要么修订 `P1_FIX_PLAN.md`/`P1_FIX_CHANGELOG.md` 把「历史由 audit_logs 快照保留」写明，避免复审口径冲突。

### M5（低/中，文档，P1-04）`docs/N8N_WORKFLOW_GUIDE.md` 第五节仍与已实现行为矛盾

- 证据：`docs/N8N_WORKFLOW_GUIDE.md:133` 仍写 Worker 内置调度默认每 3600 秒（`LINK_SCHEDULER_INTERVAL_SECONDS`）只调用 `wf05`；`:135` 写「WF-01~04、06 不会由 Worker 自动调用」；同文件第 3/22-27/32 行及 P1-04 实现均为默认 60 秒 tick 调度 WF-01~06。
- 建议：改写第五节，说明 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60`（兼容旧 `LINK_SCHEDULER_INTERVAL_SECONDS`），Worker 默认调用 WF-01~06，n8n 为可选同时启用时的去重说明。

### O1（低，P1-03）核验操作覆盖了 `opportunity.review_note`

- 证据：`apps/api/app/routers/opportunity_reviews.py:198` 把 `opportunity.review_note = note`；核验说明本已保存在 `policy_verification[*].evidence_note` 和审计中。
- 影响：原先的审核备注/拒绝理由会被核验说明覆盖（audit before/after 仍可追溯，但当前机会对象上丢失）。
- 建议：核验不修改 `review_note`，或单独设置 `verification_note` 字段/返回体。

### O2（低，P1-01 测试缺口）固定 IP 的 HTTPS/SNI 只验证了请求扩展，未做真实 TLS 握手测试

- 已核实：当前环境 `httpcore 1.0.9` 确实消费 `request.extensions["sni_hostname"]`（`httpcore/_sync/connection.py:107,151`，`_async/connection.py:107,151`），实现方向正确；`apps/api/tests/test_ssrf_pinning.py` 只用了 `RecordingTransport` 断言 `sent.extensions["sni_hostname"]`。
- 建议：补一条本地自签名证书/真实 TLS 监听测试（或对公网可信目标的可选集成测试），验证固定 IP 连接时证书主机名校验与 SNI 仍按原域名生效，避免 httpx/httpcore 升级回归；同时可补 `HTTP_PROXY/trust_env` 环境变量场景的说明或禁用策略。

## 三、已确认符合预期的部分

- P1-02：可信代理 CIDR 解析、IP / IP+账号 / 账号三层 PostgreSQL 限速、429 枚举防护、成功登录清理、过期清理、相关迁移/配置校验与大部分测试已实现；问题集中在 M1 的全局锁映射。
- P1-03：`verify_opportunity` 要求证据 URL/说明并写核实人/时间/值，硬性拦截/黑名单不可绕过；`evaluate_ready_gate` 要求四项完整人工记录且值匹配；`mark-ready` 五项独立确认；`approve`/`mark-submitted` 二次过门禁；`inferred/medium/low/unknown` 不满足人工核实要求。
- P1-04：`scheduler.py` 按 `APP_TIMEZONE` 计算日/周/10 分钟槽位，唯一幂等键、补跑窗口、失败记录与站内通知、失败行复用重试、人工唯一键与审计（成功/普通异常路径）、`/api/v1/workflows` 查询与前端 `/workflows` 页面存在；Worker 默认 tick 调用 WF-01~06 并隔离异常；`test_sprint5_worker.py::test_scheduler_tick_runs_all_workflows_and_isolates_failures` 与 `test_workflow_scheduler.py` 覆盖主要路径。

## 四、复审通过前的最小整改清单

1. 修 M1（P1-02 阻断）并更新/新增测试，重跑 `scripts/check.ps1`。
2. 修 M2、M3（P1-04）并补对应回归测试。
3. 处理 M4（补实现或修订计划口径）与 M5（文档矛盾），补 O1，视时间补 O2 测试。
4. 复审时重点复核：单 IP 失败后跨 IP 管理员可登录、陈旧 running 回收、AppError 人工补跑审计、文档与实现一致。

## 五、复审整改核验（2026-12-17）

> 说明：以下是同一执行会话内的聚焦复核记录（非独立第三方复审）。

| 项 | 结论 | 核验证据 |
|---|---|---|
| M1 P1-02 全局锁 | 已修 | `apps/api/app/routers/auth.py` 仅 `outcome.account_locked` 时写 `user.locked_until`；`test_auth.py::test_single_ip_failures_lock_pair_without_locking_account_globally` 断言同 IP 第 5 次 429、`locked_until is None`、另一 IP 正确密码 200、无 `account_locked` 审计；把条件改回旧逻辑时该测试失败（exit 1），恢复后通过。 |
| M2 P1-04 running 租约 | 已修 | `apps/api/app/workflows/scheduler.py` 增加 `RUNNING_LEASE_TIMEOUT` 与 `_running_lease_expired`，陈旧 running 可回收重跑、近期 running 仍跳过；`test_stale_running_execution_is_recovered_and_retried_same_slot`、`test_recent_running_execution_is_skipped_without_duplicate_run` 覆盖；把判断改成 `if True:` 时陈旧回收测试失败（exit 1），恢复后通过。 |
| M3 P1-04 AppError 审计 | 已修 | `apps/api/app/routers/workflows.py` 的 `except AppError` 写 `workflow.manual_run` 失败审计（`error_code`/`error`）；`test_manual_run_app_error_records_failed_audit` 覆盖；临时移除该分支时测试失败（exit 1），恢复后通过。 |
| M4 P1-03 expired 口径 | 已闭环（文档口径统一） | `P1_FIX_PLAN.md` 与 `P1_FIX_CHANGELOG.md` 明确不建历史表、不持久化 `expired`：旧核实从活跃 JSONB 删除使门禁失效，历史由 `audit_logs` before/after 快照保留，UI 展示已核验/未核验并提示重新核验；`test_policy_verification.py` 覆盖失效清理与门禁阻断。 |
| M5 文档矛盾 | 已修 | `docs/N8N_WORKFLOW_GUIDE.md` 第五节已改为 Worker 默认 60 秒 tick 调度 WF-01~06、`WORKFLOW_SCHEDULER_INTERVAL_SECONDS` 兼容旧变量、n8n 可选及同时启用时幂等说明，与 `docs/ARCHITECTURE.md`、`docs/OPERATIONS_MANUAL.md` 一致。 |
| O1 review_note 覆盖 | 已修 | `apps/api/app/routers/opportunity_reviews.py` 核验操作不再写 `opportunity.review_note`；`test_policy_verification.py` 断言原始 `review_note="原始审核备注（核验不应覆盖）"` 保留，核验说明在 `evidence_note`。 |
| O2 真实 TLS/SNI 与代理 | 已修 | `apps/api/tests/test_ssrf_pinning.py::test_real_tls_handshake_uses_original_hostname_for_sni_and_cert_verification` 使用本地自签证书真实握手，断言 `seen["sni"] == "pinned.test"` 且请求成功；`verification/service.py`、`analysis/service.py`、`discovery/service.py`（公共 provider）设 `trust_env=False`，修复 Windows 系统代理丢弃 `sni_hostname` 导致证书按 IP 校验失败；`docs/SECURITY.md`、`docs/ARCHITECTURE.md` 同步。 |

### 复审后自动化验证（2026-12-17 当时快照）

- `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1` → `全部检查通过。 EXIT:0`（日志 `.check_p1_revision.log`）。
- 后端 pytest `178` 通过；Worker unittest `16` 通过；前端 typecheck 通过、vitest `3 files / 16 tests` 通过、next build 成功（14/14 路由，含 `/workflows`）。
- 新增负控 M1/M2/M3 均为红→绿，O2 修复前为真实 TLS 失败→修复后通过，详见 `P1_FIX_TEST_REPORT.md` 第 3 节。

### 复审结论

**原 M1–M5、O1、O2 已全部闭环，聚焦复核通过。** 工作区仍未提交、未部署；P2-01~P2-04 后续已完成（见 `P2_CODE_REVIEW.md` 与 `P1_FIX_CHANGELOG.md`），二轮审计 P1-05、P1-06、P2-05~P2-09 也已完成本地实现与自动化验证（见 `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`）。当前仍基于 `main` @ `69c0cae` 的未提交工作树，生产未验证。
