# P1 二轮审计整改变更记录（P1_2ND_FIX_CHANGELOG）

- 日期：2026-12-17
- 代码基线：`main` @ `69c0cae` + 未提交工作树（未创建 git 提交、未部署、未做生产验证）
- 依据：`BacklinkPilot_V1.0_第二轮代码审计与整改复核报告` 与 `P1_2ND_FIX_PLAN.md`
- 范围：P1-05、P1-06、P2-05、P2-06、P2-07、P2-08、P2-09；不触碰生产、不执行部署/回滚脚本、不改 ShikakuCheck、不启用付费 API、不自动注册/提交、不 push

## 1. P1-05 关闭 Uvicorn 代理解析，应用层唯一解析客户端 IP（已完成）

- 改动文件：`apps/api/Dockerfile`（移除 `--proxy-headers` 与 `--forwarded-allow-ips "*"`，入口为 `uvicorn app.main:app --host 0.0.0.0 --port 8101 --no-proxy-headers`）、`apps/api/tests/test_proxy_chain.py`（新增 6 项测试）、`apps/api/tests/test_config.py`、`docs/SECURITY.md`、`docs/RUNBOOK.md`、`docs/DEPENDENCIES.md`、`.env.example` 注释。
- 行为变化：Uvicorn 不再解析/信任任何入站 `X-Forwarded-For`；`resolve_client_ip`/`client_ip` 只接受在 `TRUSTED_PROXIES` 内的真实 TCP 对端转发的头，并从右向左跳过可信代理取第一个不可信跳；不受信对端的伪造头一律忽略，回退为真实对端 IP。Caddy（或本机其他代理）接入时，真实 TCP 对端必须按 RUNBOOK 写入 `TRUSTED_PROXIES`；当前链路为公网 → Caddy → Next.js Web（rewrite）→ API，Web 容器是 API 的实际 TCP 对端，需按实际网络地址/网段配置可信。
- 验证证据：
  - `apps/api/tests/test_proxy_chain.py`：Dockerfile 入口显式 `--no-proxy-headers` 且不含 `--proxy-headers`/`--forwarded-allow-ips`（静态）；真实 Uvicorn 子进程启动 API，不受信对端伪造 `X-Forwarded-For` 时审计/响应仍记录真实对端；可信对端多跳（`198.51.100.23, 203.0.113.9`，可信 `127.0.0.1/32`）解析为 `198.51.100.23` 并忽略左侧伪造；负控：用旧参数 `--proxy-headers --forwarded-allow-ips=*` 启动时伪造头生效（证明测试有判别力）；登录失败限速按真实对端计数而非伪造 IP；经 Next-like 转发代理（模拟 Web rewrite：信任 Web 对端、透传/缺省补写 XFF）链路时取最右不可信跳。
  - 定向测试与全量结果见 `P1_2ND_FIX_TEST_REPORT.md`（pytest 209 passed）。

## 2. P1-06 生产部署脚本 fail-closed 预检（已完成）

- 改动文件：`scripts/deploy-prod.sh`、`scripts/test-deploy-precheck.sh`（新增）、`scripts/check.ps1`（接入预检负控）、`P1_2ND_DEPLOY_PRECHECK_PLAN.md`（新增）、`docs/RUNBOOK.md`。
- 行为变化：部署（含 `--precheck-only`）在任何 `docker compose config/build/up`、迁移与启动之前，先校验配置并在不合格时 `PRECHECK_FAILED` 非零退出：
  - 必须 `APP_ENV=production`、`COOKIE_SECURE=true`、`BIND_ADDRESS=127.0.0.1`；
  - 必须存在且为 false：`AUTO_SUBMIT_ENABLED`、`AUTO_REGISTER_ENABLED`、`AUTO_EMAIL_ENABLED`、`AUTO_*`（未知自动化开关也拒绝）、`AI_ENABLED`、`SEARCH_PROVIDER=none`、`DEEPSEEK_SEARCH_ENABLED=false`、`BRAVE_SEARCH_ENABLED=false`；
  - `N8N_ENABLED=false`（启用需显式 `--allow-n8n` 且 `N8N_IMAGE` 必须为带版本的固定引用，拒绝 `:latest`/空值）；
  - `TRUSTED_PROXIES` 必填、每个条目为合法 IP/CIDR，禁止 `0.0.0.0/0`、`::/0` 等 trust-all；
  - `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 必须显式设置（旧变量 `LINK_SCHEDULER_INTERVAL_SECONDS` 不可替代）；
  - `IMAGE_TAG` 固定（拒绝空值/`latest`）并校验 compose 与脚本兼容。
- 验证证据（负控脚本）：`bash scripts/test-deploy-precheck.sh` → `RESULT: PASS=22 FAIL=0`：
  - 正向：合法生产环境 `--precheck-only` 退出 0、输出 `PRECHECK_OK` 且零 docker 调用；合法完整部署路径（fake docker）通过预检并继续调用 compose；
  - 负控（19 项单变量 + 1 项聚合）：错误生产环境、Cookie 非安全、监听 0.0.0.0、自动化开关 true/缺失/未知、付费搜索/AI/deepseek/brave 开启、n8n 开启或镜像未固定、TRUSTED_PROXIES 缺失/trust-all v4/v6/非法、调度变量缺失/旧变量 3600/值 3600；每项均非零退出、缺少 `PRECHECK_OK`、输出 `PRECHECK_FAILED`、假 docker 调用日志为空（未触发 build/迁移/启动）。

## 3. P2-05 每日调用次数排除零请求已释放占用（已完成）

- 改动文件：`apps/api/app/discovery/service.py`、`apps/api/tests/test_p2_discovery_budget.py`、`docs/DISCOVERY_PROVIDER_GUIDE.md`。
- 行为变化：`_check_search_allowed_locked` 的 `attempts_today` 统计改为只计入发生过外部请求的占用（排除 `reserved=True` 且 `external_request_count == 0` 的已释放/阻断预留）；仍在预留中的行照常计入，真实外发（`external_request_count > 0`）按既有口径计入，不放松预算限制。`reserve_search_call` 事务级锁与并发上限不变。
- 验证证据：新增 `test_released_zero_request_reservation_does_not_consume_daily_quota`、`test_unreleased_reservation_still_occupies_daily_quota`、`test_deepseek_failed_attempt_counts_toward_daily_quota_even_with_zero_cost`、`test_reserve_search_call_serializes_concurrent_daily_quota`；覆盖零请求释放不占次、未释放仍占次、真实失败外发仍计入、并发原子性。详见 `P1_2ND_FIX_TEST_REPORT.md`。

## 4. P2-06 超时未知占用保留预算并支持人工对账（已完成）

- 改动文件：`apps/api/app/discovery/service.py`、`apps/api/app/cli.py`、`apps/api/tests/test_p2_discovery_budget.py`、`.env.example`、`docs/DATABASE.md`、`docs/OPERATIONS_MANUAL.md`、`docs/DISCOVERY_PROVIDER_GUIDE.md`、`README.md`。
- 行为变化：
  - `recover_stale_search_reservations`（超时默认 15 分钟）回收 `reserved=True` 的行时，**不再将 DeepSeek 未知计费归零**：Brave 记录 `attempts=1`、`external_request_count=1`、`billed_request_count=1`、`billed_basis=conservative_attempt`、`cost_basis=conservative`；DeepSeek 记录 `attempts=1`、`external_request_count=1`、`billed_request_count=0`、`billed_basis=unknown`、`cost_basis=unknown`；两者均保留单次单位成本，写 `budget_status=unknown_reserved`、`reconcile_required=true`，对账前可用预算不被抬高。
  - 新增服务函数 `reconcile_search_usage` 与 CLI `python -m app.cli reconcile-search-usage --usage-id <uuid> --confirmed-cost <USD> --confirmed-requests <N> --by <操作人> --note <依据>`：确认未计费（`confirmed-cost=0`）置 `billed_basis=confirmed_zero`、释放占用；确认实际计费置 `confirmed_actual`；两者均置 `budget_status=settled`、`reconcile_required=false`，记录对账人/时间/依据与对账前旧值；已对账记录拒绝重复覆盖，非法值拒绝。
- 验证证据：新增/更新 `test_recover_stale_search_reservations_marks_unknown_with_provider_rules`（原预期 DeepSeek 归零的断言改为保留单位成本与 `unknown_reserved`）、`test_unknown_billing_keeps_budget_occupied_until_reconciled_zero`、`test_reconcile_unknown_usage_to_actual_cost_keeps_budget_occupied`、`test_reconcile_search_usage_rejects_duplicate_settled_and_invalid_values`、`test_reconcile_search_usage_cli`。

## 5. P2-07 文档口径与真实状态对齐（已完成）

- 改动文件：`P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`、`P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`、`README.md`、`docs/DEPENDENCIES.md`、`docs/KNOWN_ISSUES.md`、`docs/ACCEPTANCE_REPORT.md`、`docs/SPRINT_5_ACCEPTANCE.md`、`docs/VERIFICATION_TEST_REPORT.md`、`docs/SECURITY.md`、`docs/RUNBOOK.md`、`docs/OPERATIONS_MANUAL.md`、`docs/DATABASE.md`、`docs/DISCOVERY_PROVIDER_GUIDE.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`。
- 对齐内容：
  - 明确基线为 `main` @ `69c0cae` + 未提交工作树；历史文档标注“当时快照/历史记录”，不再把未提交工作树写成已提交或把旧测试计数当作最新；
  - 修正 P1/P2 复审文档中“P2-01~P2-04 待执行”“仅创建本地 git 提交”“DeepSeek 超时归零”等过期结论，保留历史并指向后续变更；
  - 更新 README 状态、文档导航、依赖文档（镜像 digest 固定引用、Worker 当前能力与 22 项单测、升级回归命令）、KNOWN_ISSUES（KI-09/KI-10 与测试边界）、ACCEPTANCE_REPORT（当前状态/测试计数/Compose 行为）；
  - Sprint 5 历史文档中 3600 秒默认调度描述加注“历史口径，现行见 OPERATIONS_MANUAL/RUNBOOK”；
  - 统一表述：已本地实现/仓库报告测试通过/未提交、未部署、未生产验证分开陈述。

## 6. P2-08 固定生产镜像 digest 与 n8n 版本（已完成）

- 改动文件：`docker-compose.yml`、`apps/api/Dockerfile`、`apps/web/Dockerfile`、`workers/backlink_worker/Dockerfile`、`scripts/check_image_pins.py`（新增）、`scripts/check.ps1`（接入检查）、`.env.example`、`docs/DEPENDENCIES.md`、`docs/KNOWN_ISSUES.md`、`docs/RUNBOOK.md`。
- 行为变化：
  - PostgreSQL：`postgres:18-alpine@sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58`；Python：`python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7`；Node：`node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4`；
  - n8n：compose 使用 `${N8N_IMAGE:-}`（无 `:latest` 默认），`.env.example` 留空并注释启用前需固定已验证版本+digest；部署预检在启用 n8n 时拒绝空值/`:latest`/未固定引用；
  - 新增 `scripts/check_image_pins.py` 并接入 `scripts/check.ps1` 首步：校验三个基础镜像在 compose/Dockerfile 均以 digest 固定、n8n 无未固定默认值（9 项检查）。
- 验证证据：`python scripts/check_image_pins.py` → `IMAGE_PIN_CHECK_OK (9 checks): postgres/python/node digests pinned, n8n image has no unpinned default`；`test-deploy-precheck.sh` 中 `n8n-latest`/`n8n` 相关负控通过。

## 7. P2-09 调度变量迁移告警与 RUNBOOK 要求（已完成）

- 改动文件：`workers/backlink_worker/backlink_worker/config.py`、`workers/backlink_worker/tests/test_worker_basics.py`、`scripts/deploy-prod.sh`、`scripts/test-deploy-precheck.sh`、`.env.example`、`docs/OPERATIONS_MANUAL.md`、`docs/RUNBOOK.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/DATABASE.md`。
- 行为变化：
  - Worker 优先读取 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS`；仅在缺失时回退旧 `LINK_SCHEDULER_INTERVAL_SECONDS` 并输出弃用告警（含有效值）；两者均缺省时默认 60 并输出设置提示；新变量已设置时旧变量被忽略并告警；
  - 生产部署预检要求 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 显式设置，拒绝缺失/空值/非 60/仅旧变量回退；
  - RUNBOOK 给出旧部署迁移步骤与验证命令（`docker compose exec -T worker ...` 应输出 60，日志无弃用告警）。
- 验证证据：Worker 单测 22 passed（新增变量优先级/回退告警/范围校验用例）；`test-deploy-precheck.sh` 新增 3 项调度负控并全部通过（PASS=22 FAIL=0）。

## 8. 验证与环境说明

- 完整命令、真实输出、负控证据与未覆盖范围见 `P1_2ND_FIX_TEST_REPORT.md`。
- 本机验证环境为 Windows 本地 venv + PostgreSQL 测试库；Docker daemon 在本机不可用（权限拒绝），未执行容器构建/端到端冒烟；未触碰生产、未调用真实付费搜索/AI API、未启用 n8n。
- `scripts/check.ps1` 为 Windows PowerShell 5.1 保持 UTF-8 BOM；因本机 DSH 沙箱禁止 Node `fork` 子进程（vitest 默认 forks pool `spawn EPERM`），脚本内前端单测改为 `pnpm exec vitest run --pool=threads`，测试文件与断言未改动；并把 `bash scripts/test-deploy-precheck.sh` 接入一键检查。
- 最终 `scripts/check.ps1` 退出码 0：“全部检查通过”（镜像固定 9 项、文档 39 文件/45 链接、pytest 209 项、Worker 22 项、前端 3 文件 16 项、Next 构建 15 路由、部署预检 PASS=22 FAIL=0）。运行环境权限说明见 `P1_2ND_FIX_TEST_REPORT.md` 第 3 节。
