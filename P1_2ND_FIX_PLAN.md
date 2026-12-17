# BacklinkPilot V1.0 第二轮代码审计整改计划

> 制定时间：2026-12-17
> 基线：`main @ 69c0cae`（`fix: complete P1/P2 audit remediation`），工作树干净
> 对照报告：`BacklinkPilot_V1.0_第二轮代码审计与整改复核报告 (1).md`（2026-12-13）
> 约束：只改本仓库；不操作生产与远程服务器；不执行 `deploy-prod.sh` / `rollback.sh` 的真实部署分支；不修改 ShikakuCheck / `/opt/jpqm`；不启用任何付费 API 或自动注册；每次只改一项，改完即回归，再进入下一项。

## 一、审计结论映射

| 审计项 | 严重级 | 现状（main@69c0cae） | 整改目标 |
|---|---|---|---|
| P1-05 | P1 | `apps/api/Dockerfile` 启动命令带 `--proxy-headers --forwarded-allow-ips "*"`，Uvicorn 在应用解析前改写 `scope.client`，`deps.resolve_client_ip` 的 `TRUSTED_PROXIES` 白名单形同虚设，未认证匿名请求可伪造 `X-Forwarded-For` 污染审计/限流 IP | 关闭 Uvicorn 代理解析，只由 FastAPI 应用层按 `TRUSTED_PROXIES` 与真实 TCP peer 解析；补齐真实 Uvicorn/ASGI 与经 Web 转发链路的回归及伪造负控 |
| P1-06 | P1 | `scripts/deploy-prod.sh` 对 `APP_ENV`、`COOKIE_SECURE` 仅告警，未校验 `BIND_ADDRESS`、`AUTO_*`、付费开关、`N8N_ENABLED`、`TRUSTED_PROXIES` | 非法生产配置在 docker build / 迁移 / 启动任何容器之前失败退出；合法生产配置通过预检；新增 fake docker 负控测试 |
| P2-05 | P2 | `discovery/service.py::_check_search_allowed_locked` 的 `attempts_today` 统计当天所有 `ExternalApiUsage` 行，已释放且 0 次实际请求的占用也计入 | 每日调用次数只统计真实占用：在途 reserved、实际发起请求的失败调用、成功调用；排除已释放且 `external_request_count=0` |
| P2-06 | P2 | `recover_stale_search_reservations` 对 DeepSeek（success_only）超时未知结果直接记 `cost_usd=0`、`billed_basis=none` | 未知占用按保守单位成本保留预算（`unknown_reserved`），区分 actual / conservative / unknown；人工对账后按确认用量结算并释放多余占用；有回归与负控 |
| P2-07 | P2 | `P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`、`P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`、`docs/DEPENDENCIES.md`、`README.md` 等多处与本轮 GitHub main 基线、已提交代码、实际测试数/worker 能力/容器入口不一致 | 所有文档以当前 main SHA 为基线，区分「代码已提交」「仓库报告测试通过」「生产已验证（本轮未做）」三层事实，历史整改记录标注历史时点 |
| P2-08 | P2 | `docker-compose.yml` 的 postgres/python/node 镜像使用可变 tag；`N8N_IMAGE=n8nio/n8n:latest` 未固定 | 固定审计指定的三个 digest；n8n 启用前固定版本/摘要并在配置中阻止/警告未固定镜像 |
| P2-09 | P2 | worker 配置缺失新变量时静默回退到旧 `LINK_SCHEDULER_INTERVAL_SECONDS`（默认 3600）且无告警；RUNBOOK 未要求设置 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` | 旧变量回退打印显式弃用告警（并记录生效值）；RUNBOOK/部署配置强制写明新变量=60；补充旧/新变量优先级与迁移测试 |

## 二、逐项任务清单

> 状态图例：待办 / 进行中 / 已完成。每完成一项后在此更新状态，并把证据写入 `P1_2ND_FIX_CHANGELOG.md` 与 `P1_2ND_FIX_TEST_REPORT.md`。

> **完成汇总（2026-12-17）**：任务 1–8 全部完成（基线 `main` @ `69c0cae` + 未提交工作树）。逐项证据见 `P1_2ND_FIX_CHANGELOG.md`，测试与全量检查真实输出见 `P1_2ND_FIX_TEST_REPORT.md`：`scripts/check.ps1` 退出码 0（镜像固定 9、文档 39 文件/45 链接、pytest 209、Worker 22、前端 16、Next 15 路由、部署预检 22 项 PASS）。未提交、未部署、未做生产验证。

### 任务 1：P1-05 关闭 Uvicorn 代理解析，应用层唯一解析客户端 IP（P1）

- 修改范围：`apps/api/Dockerfile`、`apps/api/app/deps.py`（如需增强头解析健壮性）、`.env.example`、`docs/SECURITY.md`、`docs/RUNBOOK.md`、`docs/DEPENDENCIES.md`（容器入口说明）、`apps/api/tests/test_auth.py` 或新增代理链路测试。
- 要点：
  1. 移除 `--proxy-headers` 与 `--forwarded-allow-ips "*"`；Uvicorn 不再信任任何代理头，`request.client.host` 恒为 TCP 对端。
  2. 应用层 `resolve_client_ip` 仅在直接对端命中 `TRUSTED_PROXIES` 时从右向左解析 `X-Forwarded-For`，第一个非可信项为客户端；非法值回退对端；保留现有 `test_forwarded_for_*` 与 `test_proxy_header_cannot_pollute_audit_ip` 语义。
  3. 明确生产链路 `公网 → Caddy → Next.js Web → API`：API 直接对端是 Web 容器地址，`TRUSTED_PROXIES` 必须填写 Web 在 `backlinkpilot_net` 中的地址/网段，不得宽泛配置。
  4. 真实 Uvicorn 子进程回归：未认证直连（IP 不在 TRUSTED_PROXIES）携带伪造 XFF，审计 `login_failed.ip_address` 仍为真实对端；可信对端多跳 XFF 取最右非可信 IP；伪造左侧项无效；登录限流与审计使用同一 IP；经 Web 转发（Next.js rewrite 会补 `x-forwarded-for`）的链路能取到原始客户端 IP 并可被限流。负控：按旧命令 `--proxy-headers --forwarded-allow-ips "*"` 启动同一代码，证明能伪造成功（红），再证明新命令下失败（绿）。
  5. 检查 `config.py` 生产 `TRUSTED_PROXIES` 校验；如生产缺少该变量则 fail-closed（与 P1-06 联动）。
- 验收：新增测试全部通过；`scripts/check.ps1` 全绿；文档与 Dockerfile 无残留 `--forwarded-allow-ips`。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 1 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P1-05）

### 任务 2：P1-06 生产部署脚本 fail-closed 预检（P1）

- 修改范围：`scripts/deploy-prod.sh`（可抽 `scripts/lib` 或内联功能）、`docs/RUNBOOK.md`、新增测试脚本（例如 `scripts/tests/test_deploy_precheck.ps1` 或 bash 测试，由 `scripts/check.ps1` 调用）。
- 要点：
  1. 在任何 `docker` 调用之前校验：`APP_ENV == production`、`COOKIE_SECURE == true`、`BIND_ADDRESS == 127.0.0.1`、全部 `AUTO_* == false`、`SEARCH_PROVIDER=none`、`AI_ENABLED=false`、`DEEPSEEK_ENABLED=false`、`BRAVE_SEARCH_ENABLED=false`、`N8N_ENABLED=false`（除显式 `--allow-n8n` 确认）、`TRUSTED_PROXIES` 非空且为本链路合法网段（不包含 `0.0.0.0/0`、`::/0`）。
  2. 报错信息明确列出所有不合格项，一次性汇总，非零退出；不得先执行构建/迁移/启动再报错。
  3. 提供 `--precheck-only` 便于只读预检与测试；真实部署流程（`--confirm`、备份、回滚标记、迁移、健康检查）保持不变。
  4. 测试使用临时 env 文件 + fake `docker`（记录调用参数），负控：每类非法配置在 fake docker 首次调用前失败；正控：合法生产配置通过 `--precheck-only`，且在普通模式下能走到 docker 预检步骤。
- 验收：正负控测试通过、`scripts/check.ps1` 全绿、RUNBOOK 更新。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 2 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P1-06）

### 任务 3：P2-05 每日调用次数排除零请求已释放占用（P2）

- 修改范围：`apps/api/app/discovery/service.py`、新增/更新 `apps/api/tests/test_p2_discovery_budget.py`、相关文档（`docs/DISCOVERY_PROVIDER_GUIDE.md`、`docs/OPERATIONS_MANUAL.md` 如有口径说明）。
- 要点：
  1. `_check_search_allowed_locked` 的 `attempts_today` 统计条件改为：当天、同 provider、operation=search，且不满足「`usage_metadata.reserved` 非真 且 `external_request_count` 为 0」（具体 SQL 用 JSONB 表达式，兼容老数据缺字段时仍计入）。
  2. 仍计入：在途 reserved（`reserved=true`，即使 ext=0）、实际发起请求后失败/被计费的调用（ext>0）、成功调用；排除：已释放/finalize 且实际外部请求为 0。
  3. 峰值查询与 `reserve_search_call` 继续使用咨询锁保证并发不超限，不改变其他配额逻辑。
  4. 测试：20 次 0 请求释放后不占额；`reserve` 在途占额；实际失败计费占额；并发达到上限后第 N+1 次拒绝；老数据（无 metadata）仍计入。
- 验收：相关 pytest 与并发用例通过、`scripts/check.ps1` 全绿。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 3 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P2-05）

### 任务 4：P2-06 未知计费占用保留预算并支持人工对账（P2）

- 修改范围：`apps/api/app/discovery/service.py`、`apps/api/app/cli.py`（新增对账命令，若适用）、`apps/api/tests/test_p2_discovery_budget.py`、`docs/DISCOVERY_PROVIDER_GUIDE.md`、`docs/OPERATIONS_MANUAL.md`、`docs/DATABASE.md`（如涉及）。
- 要点：
  1. `recover_stale_search_reservations`：DeepSeek 超时未知结果不再记 0，先按 `unit_cost_usd` 保留占用（`cost_usd=unit`），`status="unknown"`、`billed_basis="unknown"`、`budget_status="unknown_reserved"`、`reconcile_required=true`；Brave `per_request` 的保守计费语义保留（`conservative_attempt`），同样标记需核对。
  2. `_check_search_allowed_locked` 的花费统计已包含 `cost_usd`，未知占用自然占用预算（不虚增可用额度）；日/月限额检查拒绝时保持 `SEARCH_BUDGET_LIMIT_REACHED` / 对应错误码不变。
  3. 新增人工对账入口（服务函数 + CLI 命令，如 `python -m app.cli reconcile-search-usage --usage-id ... --confirmed-cost ... --confirmed-requests ... --by ... --note ...`）：仅允许对 `status=unknown` 或 `reconcile_required=true` 的记录执行；把 `cost_usd` 结算为确认值（0 或实际值）、`billed_basis` 改为 `confirmed_zero`/`confirmed_actual`、`status=completed` 或 `failed`、`budget_status=settled`、`reconcile_required=false`，记录操作人/时间/备注；不重复结算（幂等/拒绝已结算）。
  4. 汇总展示 `_billing_summary` 区分 actual / conservative / unknown，报告/操作手册同步旧口径（原「超时未知成本归零」删除或标注历史）。
  5. 测试：DeepSeek 未知占用保留 1 单位成本、不虚增可用预算；未对账前不释放；对账确认未计费后结算为 0 并释放额度；确认实际计费后按实际值结算并占额；重复对账拒绝；并发/汇总断言。
- 验收：相关 pytest 通过、`scripts/check.ps1` 全绿、文档口径一致。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 4 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P2-06）

### 任务 5：P2-07 文档口径与真实状态对齐（P2）

- 修改范围：`P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`、`P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`、`docs/DEPENDENCIES.md`、`README.md`、`docs/KNOWN_ISSUES.md`、`docs/RUNBOOK.md` 相关段落。
- 要点：
  1. 以当前 `main` SHA 为基线，全文核对并修正「未提交/工作树外 git/旧 SHA 3211067」等过期表述；历史整改记录标注历史时点，不改写事实。
  2. 区分并显式标注：已提交代码（main SHA）、本轮仓库内可复现测试结果（命令与退出码/数量）、生产已验证（本轮未做，不声称）。
  3. 对齐 worker 能力（WORKFLOW_SCHEDULER_INTERVAL_SECONDS 调度 wf01–wf06）、测试数量（以本轮真实运行结果为准）、依赖版本/容器入口（与 Dockerfile/requirements 一致）。
  4. 更新 KI-09 / KI-10 等已知问题状态与本轮遗留。
- 验收：`scripts/check_doc_links.py` 通过；抽查关键断言与代码/git 一致；无「生产已验证」虚假声称。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 5 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P2-07）

### 任务 6：P2-08 固定生产镜像 digest 与 n8n 版本（P2）

- 修改范围：`docker-compose.yml`、`.env.example`、`docs/DEPENDENCIES.md`、`docs/RUNBOOK.md`、`docs/N8N_WORKFLOW_GUIDE.md`（如涉及）、测试/校验脚本。
- 要点：
  1. `postgres:18-alpine` 固定为审计给出的 digest `sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58`；`python:3.13-slim` 固定为 `sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7`；`node:24-alpine` 固定为 `sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4`；保持 `python` 在 `apps/api/Dockerfile`、`node` 在 `apps/web/Dockerfile`（按实际文件位置落地）。
  2. `N8N_IMAGE` 不再使用 `:latest`；选择固定版本（如 `n8nio/n8n:1.x.y` 并附 digest，若无法确认具体版本则在 compose 中保持 profile 禁用并用 fail-closed 配置校验阻止启用未固定镜像，同时 `.env.example` 写清启用前必须固定）。本轮不联网拉取镜像；优先审计要求的「固定版本/摘要」，以可验证的 digest 或明确版本号 + 校验脚本实现，不臆造 digest。
  3. 校验：新增脚本/测试断言 compose 中无 `:latest`、三个基础镜像均带 `@sha256:`，并在 `scripts/check.ps1` 或文档检查中执行。
- 验收：校验脚本通过、文档同步、`scripts/check.ps1` 全绿。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 6 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P2-08）

### 任务 7：P2-09 调度变量迁移告警与 RUNBOOK 要求（P2）

- 修改范围：`workers/backlink_worker/backlink_worker/config.py`、`workers/backlink_worker/tests/test_worker_basics.py`、`docs/RUNBOOK.md`、`.env.example`。
- 要点：
  1. `WORKFLOW_SCHEDULER_INTERVAL_SECONDS` 缺失而回退 `LINK_SCHEDULER_INTERVAL_SECONDS` 时打印明确 warning（含生效秒数与旧变量弃用提示）；两者同时存在时新变量优先且旧变量忽略（可提示）。
  2. RUNBOOK 部署章节将 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 列入必填关键项，说明缺失回退旧值 3600 会导致调度延迟；提供旧部署配置迁移说明与验证命令（检查 worker 日志/配置生效值）。
  3. 测试：新变量生效；缺失新变量回退旧值并告警；两者同时存在新变量优先；旧值非法范围校验；保留现有默认 60 行为。
- 验收：worker 单测（unittest）通过、`scripts/check.ps1` 全绿。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md` 第 7 节、`P1_2ND_FIX_TEST_REPORT.md` 第 2 节 P2-09）

### 任务 8：整体回归与收尾报告（P2）

- 修改范围：`P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`、`P1_2ND_FIX_PLAN.md`（状态）、`docs/KNOWN_ISSUES.md`。
- 要点：按 `P1_2ND_FIX_TEST_PLAN.md` 跑全量 `scripts/check.ps1`（记录真实退出码与输出摘要），汇总逐项结论、证据、遗留风险；更新 REVIEW/依赖/KNOWN_ISSUES；最后审阅 `git diff`，提交建议（不自动推远端除非用户要求——本轮只做本地提交或等待指示，不 push 除非明确要求）。
- 验收：全量检查通过、报告含真实命令输出、工作树仅包含本轮改动。
- 实现状态：已完成（证据见 `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md` 第 3 节；`scripts/check.ps1` 退出码 0）

## 三、执行顺序与依赖

`P1-05 → P1-06 → P2-05 → P2-06 → P2-07 → P2-08 → P2-09 → 任务 8`。P2-07 的文档数字最终以任务 1–6 完成后的真实测试结果为准，安排在代码项之后。

## 四、交付物

1. `P1_2ND_FIX_PLAN.md`（本文件）与 `P1_2ND_FIX_TEST_PLAN.md`、`P1_2ND_DEPLOY_PRECHECK_PLAN.md`（先行提交）。
2. `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`（逐项证据与最终回归）。
3. 更新后的 `P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`、`docs/KNOWN_ISSUES.md`、`docs/DEPENDENCIES.md`。
4. 代码与测试改动、可复现的 `scripts/check.ps1` 真实输出。
