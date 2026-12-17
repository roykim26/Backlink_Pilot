# BacklinkPilot V1.0 第二轮整改测试计划

> 对应整改计划：`P1_2ND_FIX_PLAN.md`
> 基线：`main @ 69c0cae`。测试在本地 Windows + MSYS 环境执行；API 测试使用本机 Postgres 测试库（`backlinkpilot_test`）；Docker daemon 在本轮环境不可用，因此 P1-05 用真实 Uvicorn 子进程与轻量代理验证，P1-06 用 fake docker 验证调用顺序。
> 总入口：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`（文档链接 + API pytest + worker unittest + web typecheck/test/build）。

## 一、通用原则

- 每个整改项先写失败测试/负控（红），再改实现（绿），保留红绿证据。
- 充分控制：每条断言都要能被故意写坏的实现击穿（至少一个人工验证或负控脚本）。
- 报告只写命令真实退出码与数量，不写推测；区分「代码已提交」「仓库测试通过」「生产已验证（本轮未做）」。

## 二、逐项测试矩阵

### T1（P1-05 客户端 IP 与代理头）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T1-1 | 静态检查 `apps/api/Dockerfile` 与容器入口 | 静态 | 无 `--forwarded-allow-ips`、无 `--proxy-headers`；文档/依赖说明同步 |
| T1-2 | 现有 `test_forwarded_for_is_ignored_without_trusted_proxy_and_parsed_from_right_when_trusted` | unit | 独立 `resolve_client_ip` 语义保持 |
| T1-3 | 现有 `test_proxy_header_cannot_pollute_audit_ip` | integration(FastAPI TestClient) | 非可信对端伪造 XFF 不进入审计；可信对端多跳取最右非可信；不可信对端带可信网段 XFF 仍记对端 |
| T1-4 | 真实 Uvicorn 子进程：非可信直连 + 伪造 `X-Forwarded-For` 登录失败 | integration(真 ASGI/真 DB/真实 socket) | 审计 `login_failed.ip_address` = 真实 socket 对端，非伪造值；响应 401 |
| T1-5 | 真实 Uvicorn 子进程：可信对端（如 127.0.0.1 加入 TRUSTED_PROXIES）+ 多跳 XFF | integration | 审计 IP 取最右非可信项；左侧伪造项被忽略 |
| T1-6 | 真实 Uvicorn：同一被伪造 IP 反复失败触发 IP 限流/锁定时，限流键使用解析后的真实 IP；换真实 IP 不受影响 | integration | 第 21 次 429 `RATE_LIMITED`；审计 IP 一致 |
| T1-7 | 经 Next.js Web 转发（rewrite `/api/:path*` → API）链路 | e2e（可离线：真实 Next 或等价最小代理复现 Next `x-forwarded-for ??= socket.remoteAddress` 行为） | API 看到的 TCP peer 是 Web 地址；Web 未透传 XFF 时补客户端 IP；API 以 `TRUSTED_PROXIES` 含 Web 地址解析出真实客户端；伪造 XFF 场景按最右非可信项判定并留证据 |
| T1-8 | 负控（红 → 绿）：同一 Uvicorn 进程启动参数 | integration | 旧参数（`--proxy-headers --forwarded-allow-ips "*"`）下非可信直连伪造 XFF 会进入审计（红，证明缺陷）；新参数下使用真实 peer（绿） |
| T1-9 | 生产配置 `TRUSTED_PROXIES` 校验 | unit | 生产缺省/空/`0.0.0.0/0` 被拒绝（如与 P1-06 共享，保留独立测试） |

说明：T1-4~T1-8 需启动真实 Uvicorn 进程并连接测试 Postgres。测试脚本应在临时端口起服务、复用 `Settings` 环境变量、等待 `/api/v1/health/live` 就绪，结束清理进程；不得依赖已启动的外部服务。测试断言从数据库 `audit_logs` 回读 IP。

### T2（P1-06 生产部署预检）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T2-1 | 合法生产 env + `--precheck-only` | shell | 退出码 0；输出预检通过 |
| T2-2 | `APP_ENV=development` / 缺失 | 负控 shell | 非零退出，错误包含 `APP_ENV`；fake docker 日志为空（未构建/迁移/启动） |
| T2-3 | `COOKIE_SECURE=false`/缺失 | 负控 shell | 非零退出，错误包含 `COOKIE_SECURE`；docker 未调用 |
| T2-4 | `BIND_ADDRESS=0.0.0.0`/缺失 | 负控 shell | 非零退出，错误包含 `BIND_ADDRESS`；docker 未调用 |
| T2-5 | 任一 `AUTO_*` 为 true（遍历全部已知 AUTO_* 变量） | 负控 shell | 非零退出并汇总全部不合格项；docker 未调用 |
| T2-6 | `SEARCH_PROVIDER=brave`/`AI_ENABLED=true`/`DEEPSEEK_ENABLED=true`/`BRAVE_SEARCH_ENABLED=true` | 负控 shell | 非零退出；docker 未调用 |
| T2-7 | `N8N_ENABLED=true` 无确认 vs 带 `--allow-n8n` | 负控/正控 | 无确认非零退出；带确认可继续预检（仍不放行其他非法项） |
| T2-8 | `TRUSTED_PROXIES` 为空 / `0.0.0.0/0` / `::/0` / 非法网段 | 负控 shell | 非零退出；docker 未调用 |
| T2-9 | 非法项组合（多个错误） | 负控 shell | 一次性输出全部问题，非零退出 |
| T2-10 | 合法生产 env 走普通 `--confirm` 模式 + fake docker | 正控 shell | 通过预检并进入 docker 调用（fake docker 日志记录到 `compose` 等调用），脚本在 stub 返回后按预期停止/完成，不触碰真实 docker |
| T2-11 | 回归：`scripts/check.ps1` 中调用预检测试 | 全量 | 退出码 0 |

### T3（P2-05 每日调用次数）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T3-1 | 20 次循环：reserve 后释放且 `external_requests=0` 的调用不占日次数 | unit/integration(service+PG) | 第 21 次仍可 reserve（不被 `SEARCH_DAILY_LIMIT_REACHED` 拦截） |
| T3-2 | 在途 reserved 占用当日次数 | integration | 达到上限后在途行使下一次拒绝 |
| T3-3 | 实际发起请求但失败的调用（如 brave 计费失败，或外部请求数>0）仍计入 | integration | 达到上限后下一次拒绝 |
| T3-4 | 成功调用计入 | integration | 达到上限后下一次拒绝 |
| T3-5 | 并发：线程同时 reserve 至上限，超限请求被拒 | integration | 总占用不超 `daily_limit`；无超卖 |
| T3-6 | 兼容老数据：`usage_metadata` 缺少 reserved/external_request_count 字段的历史行仍计入 | integration | 构造 NULL/缺字段行后受限 |
| T3-7 | 平台/查询侧汇总字段与 `_billing_summary` 不回退 | unit | 现有 discovery usage 测试全绿 |

### T4（P2-06 未知计费与人工对账）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T4-1 | DeepSeek 超时回收：成本保留为 1 单位（未知占用） | integration | `cost_usd == unit`、`status=unknown`、`billed_basis=unknown`/预算占用标记、`reconcile_required=true`；不再为 0 |
| T4-2 | 未知占用计入当日/当月预算，不虚增可用额度 | integration | 预算接近上限时，未知占用使下一次 reserve 因预算不足被拒；`remaining` 不增加 |
| T4-3 | 对账确认未计费：`confirmed_cost=0` | integration | 成本归零、预算释放、`budget_status=settled`、记录操作人/备注；之后 reserve 可用 |
| T4-4 | 对账确认实际计费：写入确认成本 | integration | `cost_usd=确认值`、`billed_basis=confirmed_actual`、预算按实际继续占用 |
| T4-5 | 重复/非法对账：已结算再对账、负数、超单位成本（按规则）、非 unknown 记录 | 负控 | 明确拒绝，不改变数据 |
| T4-6 | Brave `per_request` 保守计费语义不回归 | integration | `billed_basis=conservative_attempt`、成本 1 单位；回收后可对账 |
| T4-7 | 汇总/报告字段 | unit | `_billing_summary` 或等价输出可区分 actual / conservative / unknown |
| T4-8 | 文档口径同步 | 文档 | `DISCOVERY_PROVIDER_GUIDE.md`、`OPERATIONS_MANUAL.md`（及 `DATABASE.md` 如涉及）不再声称未知成本归零，写清对账流程 |

### T5（P2-07 文档对齐）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T5-1 | 链接检查 | 脚本 | `scripts/check_doc_links.py` 通过（34+ 文件） |
| T5-2 | 基线一致性 | 人工/脚本 | 文档中当前基线 = `git rev-parse --short HEAD`（提交后）；历史记录标注历史时点；不存在把旧 SHA 当作当前状态的表述 |
| T5-3 | 事实核对 | 人工 grep/对照 | 测试数量、worker 调度能力、容器入口、依赖版本与代码/真实测试输出一致；明确「生产未验证」 |
| T5-4 | 矛盾残留扫描 | grep | 旧口径关键词（如「工作树外 git」「P2-01~04 待提交」「超时成本归零」「最新 LTS 6.x 未验证」等）已清理或标注历史 |

### T6（P2-08 镜像 digest 与 n8n 固定）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T6-1 | compose/Dockerfile 镜像扫描 | 脚本 | `postgres`、`python`、`node` 三个基础镜像均为 `name:tag@sha256:<审计指定 digest>`（digest 精确匹配） |
| T6-2 | n8n 镜像检查 | 脚本 | 配置中不存在未固定的 `:latest` 作为启用默认；compose 默认值/校验阻止未固定启用 |
| T6-3 | 回归 | 脚本 | `docker compose config` 语法在无 Docker daemon 环境可用则跑；否则用 YAML 解析校验 + 人工审查证据 |

### T7（P2-09 调度变量迁移）

| 编号 | 测试 | 层 | 断言/证据 |
|---|---|---|---|
| T7-1 | 仅设置 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` | unittest | `scheduler_interval_seconds == 60`，无弃用告警 |
| T7-2 | 仅设置 `LINK_SCHEDULER_INTERVAL_SECONDS=3600`（缺新变量） | unittest | 回退生效 3600，且捕获到 warning 日志（含弃用/迁移提示） |
| T7-3 | 两者同时设置（新 60 / 旧 3600） | unittest | 新变量优先 = 60；旧变量不影响 |
| T7-4 | 都为缺失 | unittest | 默认 60，不告警（合理兼容） |
| T7-5 | 非法值/范围（负数、0、>86400、非数字） | unit/负控 | 与现状一致地拒绝/处理，不静默 |
| T7-6 | RUNBOOK 与 `.env.example` | 文档 | RUNBOOK 部署关键项包含 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 与迁移说明；`.env.example` 注释无「默认 3600」误导 |

### T8（任务 8 全量回归）

- 执行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`，记录退出码与各子项通过数量。
- 执行 `git diff --stat` 审阅范围，确认无生产/敏感文件改动（`.env` 本地文件不入库）。
- 更新 `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`。

## 三、测试环境与命令

- API：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/tests -q`（或 `scripts/check.ps1` 内部等价命令）；本机 Postgres `127.0.0.1:5432` 可用；测试库 `backlinkpilot_test`。
- Worker：`apps/api/.venv/Scripts/python.exe -m unittest discover -s workers/backlink_worker/tests -t workers/backlink_worker -v`（以 `scripts/check.ps1` 实际为准）。
- Web：`pnpm --dir apps/web test` / `typecheck` / `build`（由 `scripts/check.ps1` 驱动）。
- 文档链接：`scripts/check_doc_links.py`。
- 部署预检：bash 测试脚本 + fake docker（无真实 Docker daemon）。

## 四、停止条件与手工验证

- 若本机 Postgres 不可用，先只跑不依赖 PG 的测试并在报告中如实标注阻塞，不伪造通过。
- 若 Next.js 无法在测试中离线启动，用等价最小 HTTP 代理复现「Web 作为 API 的 TCP 对端并注入/透传 `x-forwarded-for`」行为，同时在真实 `next.config.ts` rewrite 路径上做代码级核对，并在报告标注边界。
- 所有「生产已验证」均不在本轮范围；最终报告写「生产未验证」。
