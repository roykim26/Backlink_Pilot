# BacklinkPilot P1 整改测试报告

- 日期：2026-12-16（复审整改：2026-12-17）
- 环境：本地 Windows（PowerShell 7 / Git Bash），仓库工作树 `E:\Dev_Program\Backlink Pilot`，受控本地测试，无生产访问。
- 分支基线：本报告覆盖 P1-01~P2-04 各轮测试，编制时为 `main` @ `3211067` + 未提交 P1 工作树改动；二轮审计整改后当前为 `main` @ `69c0cae` + 未提交工作树，P1-05/P1-06/P2-05~P2-09 的测试见 `P1_2ND_FIX_TEST_REPORT.md`。以下测试计数（174/178/194 passed、Worker 16 OK、14/14 或 15 条路由等）均为各轮当时本地运行结果，不代表已提交版本或生产已验证。

## 1. 一键全量检查

命令（项目根目录 PowerShell）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1
```

结果：`全部检查通过。 EXIT:0`（复审整改后日志 `.check_p1_revision.log`；初版日志 `.check_p1_final.log`）。

各段真实输出摘要：

- 后端 pytest：`194` 个测试全部通过（P2 L1/L2 复审整改后最新计数，见第 5 节）；仅有 starlette/httpx 弃用告警。
- Worker unittest：`Ran 16 tests in 0.010s` / `OK`。
- 前端 typecheck：`tsc --noEmit` 通过。
- 前端单测：`Test Files 3 passed (3)` / `Tests 16 passed (16)`。
- 前端构建：`Compiled successfully`、TypeScript 检查通过、`Generating static pages ... (14/14)`，路由包含新增 `/workflows`。

## 2. 分项测试资产

- P1-01：`apps/api/tests/test_ssrf_pinning.py`，覆盖固定 IP + Host/SNI 保留、DNS rebinding、不依赖系统 DNS、混合私网记录拒绝、重定向逐跳校验与固定、连接失败回退不重解析。
- P1-02：`apps/api/tests/test_auth.py` 等，覆盖单 IP 限速、可信代理最右值解析、伪造转发头不污染审计、已知/未知账号一致锁定响应、成功登录清计数、锁定到期恢复、跨 IP 账号攻击保守阈值。
- P1-03：`apps/api/tests/test_policy_verification.py`、`test_policy_inference.py`、`test_sprint4_api.py`，覆盖无人工核验不能 ready、四项独立确认缺一不可、缺少证据 URL/说明被拒、政策变化后旧核验失效、硬性阻断+白名单不能绕过多核验、核验审计记录、ready 新确认校验、approve 阶段复核门禁。
- P1-04：`apps/api/tests/test_workflow_scheduler.py`、`workers/backlink_worker/tests/test_sprint5_worker.py`、`apps/api/tests/test_migrations.py`，覆盖时区周期槽、幂等与遗漏补跑窗口、全部工作流每槽一次、失败记录+通知+同槽重试、内部 scheduled 端点、`/workflows` 查询权限与人工补跑审计、人工补跑失败通知、单工作流失败隔离。
- 复审整改（2026-12-17）：`test_auth.py` 新增/更新单 IP+账号失败仅锁定该组合（`locked_until is None`、另一 IP 正确密码 200）、跨 IP 10 次阈值才全局限锁；`test_workflow_scheduler.py` 新增陈旧 `running` 租约回收、近期 `running` 跳过、人工补跑 `AppError` 失败审计；`test_ssrf_pinning.py` 新增本地自签证书真实 TLS 握手测试（`apps/api/tests/fixtures/`），验证固定 IP 时 SNI 与证书主机名校验按原域名生效；`test_policy_verification.py` 断言核验不覆盖 `review_note`。
- 复审整改期间发现并修复：Windows 系统代理被 `httpx` 默认 `trust_env=True` 读取后，连接走 `httpcore` 代理路径并丢弃 `sni_hostname`，导致固定 IP 的真实 TLS 测试按 IP 校验证书失败；已在 `verification/service.py`、`analysis/service.py`、`discovery/service.py`（公共 provider）设置 `trust_env=False`，真实 TLS 测试转绿。

## 3. 负控证据（故意还原旧逻辑时测试变红）

- P1-02：临时将 `apps/api/app/routers/auth.py` 中限速检查改为 `block = None` 后，限速相关测试失败；恢复后重跑通过。
- P1-03：临时让 `has_complete_verification()` 直接返回 `True`（绕过人工核验校验），`test_policy_verification.py` 中门禁用例失败（缺 `FREE_STATUS_NOT_VERIFIED`/`EXCHANGE_STATUS_NOT_VERIFIED`/`AUTOMATION_POLICY_NOT_VERIFIED` 等 blocker）；已恢复原函数并重跑通过。
- P1-04：将 `workflows/scheduler.py` 幂等判断临时改为 `if False:` 后 `test_scheduled_execution_idempotency_and_catchup_window` 失败；将 worker `SCHEDULED_WORKFLOWS` 中的 `"wf06/run-scheduled"` 删除后 tick 测试失败；均已恢复并全量通过。
- P1-01：临时让 `targets` 恒为 `[None]`（退回直接用原始 URL 连接、不固定 IP），`test_ssrf_pinning.py` 6 个用例失败（含 IP/Host/SNI 绑定、DNS rebinding、不重解析与逐跳固定）；已恢复原实现并重跑通过。
- 复审整改阶段负控：
  - M1：临时把 `if outcome.account_locked and user is not None:` 改回 `if locked and user is not None:`，`test_single_ip_failures_lock_pair_without_locking_account_globally` 失败（exit 1）；恢复后定向重跑通过。
  - M2：临时把陈旧 `running` 租约判断改为 `if True:`，`test_stale_running_execution_is_recovered_and_retried_same_slot` 失败（exit 1）；恢复后定向重跑通过。
  - M3：临时移除 `run_workflow_manually` 的 `except AppError` 审计分支，`test_manual_run_app_error_records_failed_audit` 失败（exit 1）；恢复后定向重跑通过。
  - O2：修复前真实 TLS 测试实际失败：`[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: IP address mismatch, certificate is not valid for '127.0.0.1'`（本机 Windows 系统代理导致 `sni_hostname` 被丢弃）；`trust_env=False` 修复后通过。

## 4. 未覆盖范围

- 未做 Docker/生产环境端到端验证、未部署、未执行生产数据库迁移。
- 未做真实 n8n 导入联调（n8n 为可选，默认内置调度已覆盖 WF-01..06）。
- 未做真实外网目标站点的 SSRF/出站验证（使用本地受控服务器与 stub resolver）。
- 未做浏览器手工全流程验收（前端仅 typecheck/vitest/build 与路由构建验证）。
- 未做真实运营存量数据逐项人工复核。

## 5. P2 整改回归（2026-12-17）

### 5.1 一键全量检查结果

- 命令：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`（经 UTF-8 BOM 修复后执行）。
- 结果：`全部检查通过。 CHECK_EXIT=0`（临时日志 `.p2_check.log` 核对后已清理）。
- 后端 pytest：`194 passed`（P2 L1/L2 复审整改后输出；Starlette/httpx 弃用告警不影响）。
- Worker unittest：`Ran 16 tests ... OK`。
- 前端：`tsc --noEmit` 通过；`Test Files 3 passed (3)` / `Tests 16 passed (16)`；Next build 成功生成 15 条路由（含 `/workflows`）。
- 文档链接检查：`34` 个 Markdown 文件、`41` 个本地链接全部通过（`scripts/check_doc_links.py`，已纳入根目录 Markdown）。

### 5.2 P2 测试资产

- P2-01：`scripts/check_doc_links.py` 校验 README 及 docs 本地链接与文件存在性。
- P2-02：文档口径核对（README/ARCHITECTURE/KNOWN_ISSUES/N8N_WORKFLOW_GUIDE/OPERATIONS_MANUAL 五态一致，无“必须启用 n8n 才定时”表述）。
- P2-03：`apps/api/tests/test_sprint5_verification.py` 新增/覆盖 canonical 跨域风险、canonical 指向不存在页面、canonical 指向内网地址只标记不抓取；通知去重与不判外链失效。
- P2-04：`apps/api/tests/test_p2_discovery_budget.py` 覆盖预算原子预留、两线程并发预算不越界、Brave 外发失败计费与未外发不计费、DeepSeek 失败不计费、execute 成功/失败 429 路径；M3 新增超时预留按供应商规则回收、超时阈值与幂等、工作流执行（含槽位早退）触发回收测试；L1 新增预算阻断 `attempts=0` 与 Brave 本地连接失败保守计费 `attempts=1`/`billed_basis=conservative_attempt` 两项测试（该文件 13 passed）。

### 5.3 负控证据

- P2-03：临时将 `verification/service.py` 的 `is_canonical_mismatch` 返回改为 `False`，`pytest -q tests/test_sprint5_verification.py -k canonical` 两个用例失败（`NEGCTL_CANONICAL_EXIT=1`）；恢复后通过。
- P2-04：临时去掉 `discovery/service.py:211` 预算判断中的 `+ unit_cost`，`pytest -q tests/test_p2_discovery_budget.py -k atomic_budget` 失败（`Failed: DID NOT RAISE ProviderError`，`NEGCTL_BUDGET_EXIT=1`）；恢复后通过。
- P2-04 M3：临时将 `recover_stale_search_reservations()` 中 `billed = bool(failure_billed and external_requests > 0)` 改为 `billed = False`，`pytest -q tests/test_p2_discovery_budget.py -k recover_stale` 两个用例失败（`AssertionError: Decimal('0.000000') == Decimal('0.005')`，`NEGCTL_M3_EXIT=1`）；恢复后定向通过（`..`）。

### 5.4 未覆盖范围（P2）

- 未做真实搜索 API 调用/真实外网计费核对（`SEARCH_PROVIDER=none`、预算 0）；并发预算使用本地 PostgreSQL 测试库验证，未做生产级压测。
- 未做真实浏览器手工 UI 验收；前端仅 typecheck/vitest/build 验证。
- 未创建 git 提交、未部署、未执行生产或 Docker 端到端验证。
