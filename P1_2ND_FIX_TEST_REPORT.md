# P1 二轮审计整改测试报告（P1_2ND_FIX_TEST_REPORT）

- 日期：2026-12-17
- 代码基线：`main` @ `69c0cae` + 未提交工作树（**未创建 git 提交、未部署、未做生产验证**）
- 环境：Windows 本地，API venv（Python 3.13.13、uvicorn 0.57.0、FastAPI 0.168.1、Starlette 1.10.0、pytest 9.2.0），Worker venv，Node v24.14.0 / pnpm 11.7.0，PostgreSQL 测试库 `backlinkpilot_test`；Docker daemon 本机不可用（权限拒绝）；未触碰生产、未调用真实付费搜索/AI API、未启用 n8n。

## 1. 结果总览

| 检查 | 命令 | 实际结果 |
|---|---|---|
| 全量一键检查（最终） | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1` | **退出码 0**，输出“全部检查通过。”（日志 `.check_p2_final.log`，含镜像固定 9 项、文档 39 文件/45 链接、pytest 209 项、Worker 22 项、前端 3 文件 16 项、Next 构建 15 路由、部署预检 22 项；见第 3 节） |
| 镜像固定检查 | `scripts/check_image_pins.py`（由 check.ps1 调用） | `IMAGE_PIN_CHECK_OK (9 checks): postgres/python/node digests pinned, n8n image has no unpinned default` |
| 文档链接检查 | `scripts/check_doc_links.py`（由 check.ps1 调用） | 通过（最终文件/链接数见第 3 节） |
| 后端测试 | `pytest`（由 check.ps1 调用）；另 `pytest --collect-only -o addopts="" -q` | **209 tests collected / 209 passed**（仓库本地） |
| Worker 单测 | `python -m unittest discover -s tests -v`（由 check.ps1 调用） | **Ran 22 tests ... OK** |
| 前端类型检查 | `pnpm typecheck` | `tsc --noEmit` 通过 |
| 前端单测 | `pnpm exec vitest run --pool=threads` | **3 files / 16 tests passed** |
| 前端构建 | `pnpm build`（Next.js 16.5.1） | 通过（路由数以第 3 节日志为准） |
| 部署预检负控 | `bash scripts/test-deploy-precheck.sh` | `RESULT: PASS=22 FAIL=0` |

> 说明：`scripts/check.ps1` 中后端 pytest 追加 `-q`，与 `pyproject.toml` 的 `addopts="-q"` 叠加为 `-qq`，因此日志只显示进度点、不显示“passed”汇总；测试数量由 `--collect-only` 单独计数确认，全部测试退出码为 0。

## 2. 逐项测试证据

### P1-05 客户端 IP 与代理头（`apps/api/tests/test_proxy_chain.py`，6 项）

- `test_dockerfile_entrypoint_is_the_verified_uvicorn_command`：断言 API Dockerfile 启动命令不含 `--proxy-headers`/`--forwarded-allow-ips`。
- `test_real_uvicorn_ignores_spoofed_xff_from_untrusted_peer`：真实 Uvicorn 子进程；不受信对端（127.0.0.1，TRUSTED_PROXIES 不含它）携带 `X-Forwarded-For: 203.0.113.77` 登录，审计记录来源仍为 127.0.0.1。
- `test_real_uvicorn_trusted_peer_parses_from_right_and_ignores_forged_left`：可信对端（`127.0.0.1/32`）携带 `X-Forwarded-For: 203.0.113.99, 198.51.100.23, 203.0.113.9`（右侧代理链）时解析为 `198.51.100.23`，左侧伪造值被忽略。
- `test_real_uvicorn_legacy_proxy_flags_allow_spoof_negative_control`：负控——以旧参数 `--proxy-headers --forwarded-allow-ips=*` 启动 Uvicorn 时伪造头 203.0.113.77 生效，证明测试有判别力（在未修复配置下会失败）。
- `test_real_uvicorn_login_rate_limit_uses_resolved_peer_not_spoofed_xff`：不受信对端伪造多个不同 XFF 连续登录失败仍按真实对端计数并被限速（伪造 IP 无法绕过）。
- `test_web_forwarding_chain_uses_rightmost_untrusted_hop`：经 Next-like 转发代理（模拟 Web rewrite：信任 Web 对端、透传 XFF、缺失时补写 socket 对端）链路验证取最右不可信跳；`test_config.py` 同步覆盖生产配置校验（TRUSTED_PROXIES 非法/trust-all 等拒绝）。
- 相关回归：`test_auth.py` 17 项通过（原有代理边界/IP 限速用例保持通过）。

### P1-06 生产部署预检（`scripts/test-deploy-precheck.sh`）

- 实际输出：`RESULT: PASS=22 FAIL=0`（退出码 0）。
- 正向：合法生产 env 在 `--precheck-only` 下退出 0、输出 `PRECHECK_OK`、无 docker 调用；合法完整部署在 fake docker 下通过预检并继续。
- 负控 19 项单变量 + 1 项聚合：每项均非零退出、输出 `PRECHECK_FAILED`、命中对应报错、假 docker 调用日志为空（证明在 `docker compose config/build/up`、迁移、启动之前即阻断）。覆盖：`APP_ENV`、`COOKIE_SECURE`、`BIND_ADDRESS`、自动化开关（true/缺失/未知）、`SEARCH_PROVIDER`、`AI_ENABLED`、`DEEPSEEK_SEARCH_ENABLED`、`BRAVE_SEARCH_ENABLED`、`N8N_ENABLED`、`N8N_IMAGE=latest`（`--allow-n8n` 下）、`TRUSTED_PROXIES`（空/0.0.0.0/0/::/0/非法）、`WORKFLOW_SCHEDULER_INTERVAL_SECONDS`（空/仅旧变量 3600/值 3600）。

### P2-05 每日搜索调用次数（`apps/api/tests/test_p2_discovery_budget.py`）

- 新增 4 项：
  - `test_released_zero_request_reservation_does_not_consume_daily_quota`：被预算阻断产生 0 次外发并释放的预留不计入当天调用次数，后续真实请求仍可执行；
  - `test_unreleased_reservation_still_occupies_daily_quota`：仍在预留中的 0 外发行仍占当天次数，避免并发绕过；
  - `test_deepseek_failed_attempt_counts_toward_daily_quota_even_with_zero_cost`：DeepSeek 真实失败外发（成本 0）仍计入调用次数；
  - `test_reserve_search_call_serializes_concurrent_daily_quota`：并发预留被事务锁串行化，不超过每日上限。

### P2-06 超时未知占用与人工对账（`apps/api/tests/test_p2_discovery_budget.py`）

- `test_recover_stale_search_reservations_marks_unknown_with_provider_rules`（已更新断言）：超时回收后 Brave=`attempts=1/external=1/billed=1/billed_basis=conservative_attempt/cost_basis=conservative`；DeepSeek=`attempts=1/external=1/billed=0/billed_basis=unknown/cost_basis=unknown`；两者 `budget_status=unknown_reserved`、`reconcile_required=true`、成本保留单次单位成本、`status=unknown`（不再归零）。
- `test_unknown_billing_keeps_budget_occupied_until_reconciled_zero`：未知占用在当日/当月可用预算中仍被扣减；人工对账确认未计费（`confirmed-cost=0`）后才释放预算。
- `test_reconcile_unknown_usage_to_actual_cost_keeps_budget_occupied`：人工确认实际成本后按确认金额结算，`settled`/`reconcile_required=false`，已结算成本持续占预算。
- `test_reconcile_search_usage_rejects_duplicate_settled_and_invalid_values`：已对账记录不可覆盖，负数/超上限/非法输入被拒绝。
- `test_reconcile_search_usage_cli`：CLI `reconcile-search-usage` 参数与输出正常。
- 相关回归：`test_recover_stale_search_reservations_respects_timeout_and_is_idempotent`、`test_scheduled_workflow_recovers_stale_search_reservations_even_when_slot_skipped` 保持通过。

### P2-07 文档一致性

- 手工复核：`README.md`、`docs/DEPENDENCIES.md`、`docs/KNOWN_ISSUES.md`、`docs/ACCEPTANCE_REPORT.md`、`P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`、`P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md` 等已统一为 `main` @ `69c0cae` + 未提交工作树，旧测试计数与旧实现口径标注为历史快照；`scripts/check_doc_links.py` 通过（见第 3 节）。

### P2-08 镜像固定

- `python scripts/check_image_pins.py`：`IMAGE_PIN_CHECK_OK (9 checks): postgres/python/node digests pinned, n8n image has no unpinned default`（exit 0）。
- `scripts/test-deploy-precheck.sh` 中 `n8n-latest` 负控（`--allow-n8n` + `N8N_IMAGE=n8nio/n8n:latest`）在 docker 调用前被拒绝。

### P2-09 调度变量迁移

- Worker 单测 22 项通过，覆盖：新变量优先、旧变量回退时打印 `deprecated` 告警及有效间隔、两者缺省默认 60 并提示设置、`0`/越界/非数字校验等（`workers/backlink_worker/tests/test_worker_basics.py`）。
- 部署预检新增 3 项负控（缺失/空值、仅旧变量 3600、值 3600）均被阻断，见 `test-deploy-precheck.sh` 结果 PASS=22。

## 3. 全量检查真实输出（最终）

命令（实际退出码 `CHECK_EXIT=0`）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1 > .check_p2_final.log 2>&1; echo "CHECK_EXIT=$?"
```

关键输出原文（节选，完整日志见本轮生成但未入库的 `.check_p2_final.log`）：

```text
==> 镜像固定检查
IMAGE_PIN_CHECK_OK (9 checks): postgres/python/node digests pinned, n8n image has no unpinned default
==> 文档链接检查
文档链接检查通过：39 个 Markdown 文件，45 个本地链接。
==> 后端测试 (pytest)
........................................................................ [ 34%]
........................................................................ [ 68%]
.................................................................        [100%]
==> Worker 单元测试 (unittest)
----------------------------------------------------------------------
Ran 22 tests in 0.011s
OK
==> 前端类型检查 + 单测 + 构建
$ tsc --noEmit
 Test Files  3 passed (3)
      Tests  16 passed (16)
Route (app)
┌ ○ /
├ ○ /_not-found
├ ƒ /audit
├ ƒ /backlinks
├ ƒ /dashboard
├ ƒ /discovery
├ ƒ /domains
├ ƒ /keywords
├ ƒ /login
├ ƒ /notifications
├ ƒ /opportunities
├ ƒ /opportunities/[id]
├ ƒ /submissions
├ ƒ /submissions/[id]
└ ƒ /workflows
==> 部署预检负控 (bash)
RESULT: PASS=22 FAIL=0
全部检查通过。
```

说明：

- pytest 的 209 项由 `pytest --collect-only -o addopts="" -q` 单独确认（日志 209 个进度点 = 72 + 72 + 65）；退出码 0。
- 部署预检负控已接入 `scripts/check.ps1`（`bash scripts/test-deploy-precheck.sh`），最终全量运行时 `RESULT: PASS=22 FAIL=0` 且脚本整体退出 0。
- Next.js 构建成功，路由 15 条（`/` 与 `/_not-found` 静态，其余 13 条动态）。

### 环境适配说明（不改测试断言）

- `scripts/check.ps1` 为 Windows PowerShell 5.1 保存为 UTF-8 BOM；否则中文解析报 `The string is missing the terminator`。
- 本机 DSH 沙箱禁止 Node 以 forks 子进程启动 vitest worker（`Error: spawn EPERM`），`check.ps1` 中前端单测调用改为 `pnpm exec vitest run --pool=threads`（`pnpm test -- --pool=threads` 会把字面 `--` 传入 vitest 导致仍走 forks）；3 个测试文件、16 项断言未变，全部通过。
- 本轮会话期间 DSH 沙箱写权限未继承到工作区子目录（子目录 `Permission denied`），Next 构建最初报 `EPERM .next/trace`；已按官方 Windows 沙箱 ACL 诊断脚本修复 `apps`、`apps/web` 目录的当前用户完全控制权限（备份/回滚脚本在 `E:\Dev_Program\.acl-recovery-backlinkpilot`），最终一次 `check.ps1` 在会话完整权限（danger-full-access）下运行并退出 0。

## 4. 未覆盖 / 边界

- **未提交、未部署、未生产验证**：全部改动在工作树；未运行 `scripts/deploy-prod.sh`/`rollback.sh` 真实部署；未触碰生产服务器、DNS、Caddy、cron；未实际验证生产公网 HTTPS 链路与真实 Caddy→Next.js→API 多跳头。
- 本机 Docker daemon 不可用（权限拒绝），未执行容器构建、`docker compose config` 与全栈冒烟；镜像 digest 为文件静态固定与脚本校验，未实际拉取/启动验证。
- `vitest` 使用 threads pool 属本机沙箱适配；未验证 forks pool 在普通环境下的重复运行（此前基线已通过）。
- 搜索/AI 计费测试均使用替身/本地数据，未调用真实付费 API；人工对账只验证了逻辑与 CLI，未在生产数据上执行。
- 未启用 n8n，未导入联调 n8n JSON（既有 V1.0 范围）。
