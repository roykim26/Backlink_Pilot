# BacklinkPilot 审计整改行动计划

- 依据：`docs/审计文档/BacklinkPilot_V1.0_第一版代码审计与规划偏差报告.md`（2026-12-16）
- 代码基线（本计划编制时）：`main` @ `3211067`；二轮审计同步基线（2026-12-17）：`main` @ `69c0cae` + 未提交工作树（下文行号与测试计数为各时点历史记录，最新见 `P1_2ND_FIX_TEST_REPORT.md`）
- 编制日期：2026-12-16
- 复审整改：2026-12-17（M1–M5、O1、O2 已闭环，复核结论见 `P1_CODE_REVIEW.md` 第五节；未提交、未部署）；二轮审计整改 P1-05、P1-06、P2-05~P2-09 已完成本地实现与自动化验证，见 `P1_2ND_FIX_PLAN.md`、`P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`；本计划只覆盖 P1-01~P1-04 与 P2-01~P2-04，文中测试计数为各轮时点快照
- 定位：本文件是整改执行计划，不是生产部署授权

---

## 一、现状核对结论

审计结论与当前工作树一致，关键缺口均可在代码中定位：

| 编号 | 现状（本次复核） | 关键位置 |
|---|---|---|
| P1-01 | `resolve_and_validate()` 预检 DNS 后，直接用原始 URL 调 `client.stream()`，未把已校验 IP 固定到连接；重定向循环每跳只做预检 | `apps/api/app/discovery/http.py:44`、`:90`、`:125`；调用方 `fetching/fetcher.py:107`、`fetching/robots.py:59`、`discovery/providers/rss.py:151` |
| P1-02 | 登录只有账号级锁定（默认 5 次锁 15 分钟），无 IP/来源限速；`client_ip()` 无条件信任 `X-Forwarded-For` 首值 | `apps/api/app/routers/auth.py:87`；`apps/api/app/deps.py:25`；`apps/api/app/config.py:45-46` |
| P1-03 | 推断出 `free/inferred/medium`、`no_exchange/inferred/medium`；`evaluate_ready_gate()` 只比较字段值，不校验证据来源/人工核实；ready 仅有笼统 `rules_confirmed` | `apps/api/app/risk_engine/inference.py:163-230`；`apps/api/app/submissions/service.py:65`；`apps/api/app/routers/submissions.py:360` |
| P1-04 | Worker 内置 scheduler 只调 `wf05/enqueue-due-link-checks`；WF-01/02/03/04/06 仅在 n8n 启用时才会定时；无执行记录/补跑入口 | `workers/backlink_worker/backlink_worker/main.py:36-52`；`apps/api/app/routers/internal.py:138-174`；`.env.example:68,171` |
| P2-01 | 本地 `docs/` 下 13 个被 README 引用的文件实际存在，但被 `.gitignore` 排除（`docs/SPRINT_*.md`、`docs/*_REPORT.md`、`docs/*_ACCEPTANCE.md`、`docs/*_PLAN.md`、`docs/evidence/`、根目录规格书），因此公开仓库 main 上 13 个链接失效 | `.gitignore` 第 12-19 行；`README.md:32-58` |

补充事实：
- 测试资产存在：`apps/api/tests`（pytest）、`workers/backlink_worker/tests`（unittest）、`apps/web/tests`（vitest）。
- 全量检查入口：`scripts/check.ps1`（pytest → worker unittest → typecheck → vitest → next build）。
- 技术栈无 Redis；限速/调度状态应落在 PostgreSQL（与现有 `jobs`、`audit_logs` 设计一致）。

---

## 二、执行边界（来自审计报告第七节，全程遵守）

1. 先完成 P1，不扩大重构范围。
2. 每个 P1 必须有自动化测试，并以真实命令输出取证。
3. 不开启 DeepSeek Search / Brave Search / AI 付费调用；保持默认关闭、预算 0。
4. 不自动注册网站、不自动提交外链、不自动发邮件或评论。
5. 不修改 ShikakuCheck、生产 Caddy、DNS、防火墙、服务器配置；不 SSH 生产、不跑生产部署脚本。
6. 不把"测试文件存在"写成"测试通过"。
7. 交付 `P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`，更新 `KNOWN_ISSUES.md`、`README.md`。
8. 完成后暂停，等待代码复审，不自行部署。

---

## 三、总体批次与顺序

| 批次 | 编号 | 任务 | 级别 | 预估 | 依赖 |
|---|---|---|---:|---:|---|
| 批次 0 | — | 基线验证：跑通 `scripts/check.ps1`，记录现有通过数作为对照 | 前置 | 0.5h | 无 |
| 批次 1 | P1-01 | SSRF DNS 校验与实际连接绑定（IP pinning + 每跳重校验） | P1 | 1–1.5d | 批次 0 |
| 批次 1 | P1-03 | 免费/互链/自动化政策：机器推断与人工核实分离，收紧 ready 门禁 | P1 | 1.5–2d | 批次 0（含 DB 迁移） |
| 批次 2 | P1-02 | 登录 IP/账号联合限速 + 可信代理边界 | P1 | 1–1.5d | 批次 0（含 DB 迁移） |
| 批次 2 | P1-04 | Worker 补齐 WF-01..06 调度、执行记录、幂等、补跑入口 | P1 | 2–3d | 批次 0（含 DB 迁移） |
| 批次 3 | 复审 | 自查 + 全量检查 + 三份 P1 交付文档，提交复审 | P1 | 0.5d | 批次 1–2 |
| 批次 4 | P2-01 | README 失效链接处理、规格书归档、文档链接检查脚本 | P2 | 0.5d | 需产品/负责人决策（见下） |
| 批次 4 | P2-02 | 统一 n8n/工作流交付状态描述（README/ARCHITECTURE/KNOWN_ISSUES） | P2 | 0.5h | P1-04 |
| 批次 4 | P2-03 | canonical 与最终 URL 分离、变化风险标记与通知 | P2 | 0.5–1d | 无 |
| 批次 4 | P2-04 | 搜索 API 预算原子预留与计费口径 | P2 | 1d | 无 |

> P1 完成并复审通过前，不启动 P2（除 P2-02 文档随 P1-04 一并更新外）。

---

## 四、P1 详细任务

### P1-01：SSRF DNS 校验与实际连接绑定

> **执行状态（2026-12-16）：已完成实现与自动化验证**。新增固定 IP 连接传输层（`apps/api/app/discovery/http.py`），解析并校验全部地址后只连接已校验 IP，Host/SNI 保留原域名，重定向每跳独立解析与固定；新增 `apps/api/tests/test_ssrf_pinning.py` 覆盖 DNS rebinding、混合私网记录、重定向到私网字面量/逐跳重解析、连接失败回退不重解析。已随全量 `scripts/check.ps1` 通过。

**目标**：消除"预检 DNS → 再让 HTTPX 自行解析"的 TOCTOU；证明实际连接 IP 就是已校验公网 IP，同时保留原始域名用于 Host 和 TLS SNI。

**实施步骤**
1. 新增受控连接层（建议放在 `apps/api/app/discovery/http.py` 或新模块 `safe_transport.py`）：
   - 解析域名得到全部 IP → 按 `is_public_ip()` 全部校验（混合记录含私网即拒绝，维持现语义）。
   - 选定并固定一个已校验 IP（按序尝试已校验地址，失败时不重新解析域名）。
   - 用自定义 `httpx.AsyncHTTPTransport`/httpcore 网络后端（或等价 IP-pinning 方案）把 TCP 连接建到固定 IP，HTTP `Host` 头与 TLS `server_hostname`/SNI 仍用原始域名，证书校验按域名进行。
   - 禁止任何隐式重解析：连接建立后不调用 `socket.getaddrinfo(host)`。
2. 重定向循环：每跳重新解析、校验并固定下一跳 IP；IP 字面量 URL 直接校验。
3. 统一入口：`fetch_public_url()` 使用固定 IP 连接；确认 `fetcher.py`、`robots.py`、`rss.py` 三处调用方无需各自绕过（可保留注入的 `client` 兼容测试，但生产路径必须走安全 transport）。
4. 对 `allow_http_errors=True`、字节上限、超时、User-Agent 等既有行为保持不回归。

**自动化测试（新增/扩展 `apps/api/tests/test_sprint3_units.py` 或新 `test_ssrf_pinning.py`）**
- 公网→私网 DNS rebinding：resolver 首次返回公网 IP、实际连接过程中再次解析返回 `127.0.0.1`，断言连接仍只到已校验 IP（可用本地回环监听见证是否收到连接，必须为"未连接"）。
- 混合 DNS 记录（公网 + 私网）直接拒绝。
- 重定向到 `127.0.0.1`、`169.254.169.254`、`100.100.100.200`、IPv4-mapped IPv6（`::ffff:127.0.0.1`）被阻断。
- 每跳重新校验：第一跳公网、第二跳解析到私网时阻断。
- IP 固定生效：启动本地测试服务器，注入 resolver 返回其地址，断言实际连接 IP 等于校验 IP、Host 头为原始域名；TLS 场景用测试证书断言 SNI 为原始域名（或在单元层面断言 sni/hostname 参数）。
- 负控：故意改回旧实现（直接 `client.stream(current_url)`）时，本地监听端口应能被连接命中，证明测试具备判别力。

**验收**：DNS 预检通过但实际连接试图访问私网 IP 时必须阻断；测试证明实际连接 IP 即已校验 IP。

**风险**：HTTPS 证书校验与 SNI 是最易出错点；Android/系统代理环境变量可能干扰 IP pinning，需在测试中隔离 `trust_env=False` 或显式处理。改动后要回归 RSS 发现与页面抓取既有测试。

---

### P1-03：政策核实与 ready 门禁收紧（合规红线，优先于一般功能）

> **执行状态（2026-12-16）：已完成实现与自动化验证**。新增迁移 `7b2e4f6a8c10`、`policy_verification` 人工核实记录、四项独立确认与门禁检查；政策值变化后旧核实失效，硬性规则不可被核验或勾选绕过。全量 `scripts/check.ps1` 通过（pytest 174、worker 16、vitest 16、typecheck/build）。

**目标**：机器推断状态与人工核实状态彻底分离；`inferred/medium/low/unknown` 不得进入 ready/approved/submitted；硬性收费/互链规则不可被勾选绕过。

**实施步骤**
1. 数据模型（Alembic 迁移，增量）：
   - 在 `opportunities.policy_verification` JSONB 中为 `free_status`、`exchange_status`、`automation_policy`、`submission_method` 各保存一条**当前有效**的人工核实记录（键为该字段名）：核实值 `value`、核实人 `verified_by`、核实时间 `verified_at`、证据 URL `evidence_url`、证据摘录/说明 `evidence_note`。状态派生自记录是否存在且与当前字段值一致：存在且一致为已核验（verified），缺失/不匹配为未核验（unverified）；不单独建 `policy_verifications` 历史表，也不持久化 `expired` 状态。
   - 政策相关字段值变化、重新抓取/重新评估或人工修正后，`prune_stale_policy_verifications()` 立即删除不匹配的旧活跃核实记录（等效于失效），`evaluate_ready_gate()` 以缺失记录拦截；旧记录与新记录均通过 `audit_logs` 的 `opportunity.verified` before/after 快照保留可追溯历史，重新核实写回同一字段键。
2. `risk_engine/inference.py`：保持推断能力，但明确输出 `source=inferred` 与置信度，不把推断写成人工资格；`needs_research` 默认态，找不到明确依据保持 `needs_research`，不默认按免费处理。
3. `submissions/service.py` `evaluate_ready_gate()`：新增 blocker——四项政策均需存在有效人工核实记录（核实人非空、证据 URL/摘录非空，且核实记录与当前字段值一致），核实值分别匹配免费状态、无需互链、允许人工辅助/仅人工的自动化政策、当前人工提交方式；字段值仍须匹配，硬性规则（`AUTOMATION_PROHIBITED` 等）保持最高优先级。新增 blocker code（如 `POLICY_NOT_VERIFIED`、`POLICY_VERIFICATION_STALE`、`HARD_RULE_CONFLICT`），实际落地为四个 `*_NOT_VERIFIED` blocker。
   - 实际落地 blocker code：`FREE_STATUS_NOT_VERIFIED`、`EXCHANGE_STATUS_NOT_VERIFIED`、`AUTOMATION_POLICY_NOT_VERIFIED`、`SUBMISSION_METHOD_NOT_VERIFIED`（字段值不匹配/硬性规则仍由既有 blocker 拦截）。
4. API（`routers/opportunities.py` / `routers/submissions.py`）：
   - 新增政策核实接口（operator/admin 权限，CSRF，审计日志记录核实人/时间/证据/前后值）。
   - ready 接口将笼统 `rules_confirmed` 扩展/收紧为独立确认项：已核实免费、已核实无需互链、已核实允许当前人工提交方式（保留旧字段兼容需明确必填新确认项）。
   - 政策变更/重新抓取/推断状态变化时触发旧核实失效；提供重新核实路径。
5. 前端：
   - `apps/web/src/app/(protected)/opportunities/[id]/page.tsx` 与 `submissions/[id]/page.tsx` 清楚区分"机器推断"与"人工核实"，展示证据、核实人、时间，并提示"政策变化后旧核验自动失效，需要重新核验"（不单独展示 `expired` 标记，因为失效记录已从活跃 JSONB 删除、历史留在审计日志），提供核实操作入口。
6. 审计：核实与失效均写 `audit_logs`。

**自动化测试（`apps/api/tests/test_policy_inference.py` 扩展 + 新 `test_policy_verification_gate.py`）**
- 仅 `free/inferred/medium` + `no_exchange/inferred/medium` 的机会：ready 被拒，blocker 明确。
- 已人工核实三项且值正确：ready 通过；缺任一项/证据为空/核实人空 → 拒绝。
- `inferred/low/unknown` 全部不可通过。
- 硬性收费/互链规则命中的机会，即使提交核实确认也被拒绝（不可绕过）。
- 证据 URL/摘录被清空、政策字段变化后旧核实失效、需重新核实。
- 权限/CSRF/审计：非 operator 无权核实；核实动作留痕核实人、时间、证据。
- 迁移测试：`test_migrations.py` 覆盖新表/新列升级与回退。

**验收**：纯推断机会不能进 ready；硬性规则不可被勾选绕过；后台明确区分推断与核实。

**风险**：涉及 DB 迁移与 Web 表单，需同步更新 `docs/DATABASE.md`、`docs/AUTO_POLICY_INFERENCE.md`、`docs/OPERATIONS_MANUAL.md`。存量数据迁移后默认无人工核实（安全默认），不自动补核实。

---

### P1-02：登录 IP/账号联合限速 + 可信代理边界

> **执行状态（2026-12-16）：已完成实现与自动化验证**。新增迁移 `8d4e6f8a0b12`（`login_rate_limits`），实现可信代理 CIDR 解析、IP / IP+账号 / 账号跨 IP 三层限速、统一 429 枚举防护、成功登录清理与过期清理；全量 `scripts/check.ps1` 通过（pytest 174、worker 16、vitest 16、typecheck/build），负控（临时绕过限速检查）按预期变红后恢复重跑通过。

**目标**：单 IP 高频尝试被限制；账号锁定不易被少量恶意请求长期锁死；伪造 `X-Forwarded-For` 不污染可信来源；不存在账号一致限速防枚举。

**实施步骤**
1. 配置（`apps/api/app/config.py` + `.env.example`）：
   - 新增可信代理配置（如 `trusted_proxies` CIDR 列表，或 `trust_proxy_headers` + trusted proxy IP），默认不信任转发头（仅当直连 peer 在可信代理内才解析 `X-Forwarded-For`，且取可信代理追加的最右可信值而非最左任意值）。
   - 新增 IP 维度限速参数（窗口、每 IP 失败阈值、锁定/退避时长），有合理默认与校验范围。
2. `deps.py` `client_ip()`：按可信代理链解析；无法确认时回退 `request.client.host`；保持返回长度截断。
3. 限速实现（PostgreSQL，无 Redis）：新建登录尝试/限速状态（按 IP、按账号/IP 组合计数，带窗口与锁定时间，可在 `audit_logs` 统计或独立表，推荐独立表含索引与过期清理），在 `routers/auth.py` 登录入口统一执行：
   - 检查 IP 维度短时限制（超限统一返回 429 + 不泄露具体账号是否存在）。
   - 账号锁定逻辑与 IP 限速联合：仅同 IP 失败不轻易锁死管理员；跨 IP 对同一账号的失败累计使用更保守阈值/延长检查，避免 DoS 锁管理员。
   - 不存在的账号走相同限速计数与失败路径（审计仍记录 unknown_email）。
   - 登录成功清理对应计数器。
4. 保持现有密码哈希/常数时间比较/会话/CSRF 行为不回归。

**自动化测试（`apps/api/tests/test_auth.py` / `test_security.py` 扩展）**
- 单 IP 连续失败超过阈值 → 第 N+1 次 429（账号存在与不存在两条路径均限速，响应不区分枚举）。
- 伪造 `X-Forwarded-For`：未配置可信代理时被忽略，配置可信代理后只有来自可信代理的请求才采信，且无法通过首值伪造污染审计 IP。
- 多 IP 少量失败不锁死管理员；单账号集中攻击的应对符合配置（记录预期行为并测覆盖）。
- 锁定期到期恢复、成功登录后计数清零。
- 负控：去掉限速检查时对应测试失败。

**验收**：单 IP 高频受限；伪造转发头不污染可信审计来源；正常管理员不被少量恶意请求轻易持续锁定。

---

### P1-04：默认运行模式下 WF-01..06 全量调度

> **执行状态（2026-12-16）：已完成实现与自动化验证**。新增迁移 `b1c2d3e4f5a6` 与 `workflow_executions` 表、`apps/api/app/workflows/scheduler.py` 调度核心、`apps/api/app/routers/workflows.py` 查询/人工补跑（operator/admin + CSRF + 审计）、`/workflows` 后台页面；Worker 默认调度 WF-01..06（单 tick 补最近遗漏周期、幂等键去重、单项失败隔离与站内通知）；n8n 保持可选。全量 `scripts/check.ps1` 通过。

**目标**：`N8N_ENABLED=false` 默认配置下必要工作流仍自动执行；重启不永久错过；重复执行不产生重复任务/通知；后台可查执行状态并人工补跑。

**实施步骤**
1. 调度设计（不引入 Redis，复用 PostgreSQL）：
   - 新建调度定义/执行记录表（workflow_id、计划时间、时区、状态、开始/结束时间、结果摘要、错误、幂等键、触发方式 scheduled/manual），明确 WF-01..06 频率（与 n8n 现有 JSON 等价）：WF-01 每日发现、WF-02 候选评估入队、WF-03 待审核提醒、WF-04 跟进提醒、WF-05 到期验证（现有每小时）、WF-06 周报（每周）。
   - 幂等键：沿用/统一 local date / ISO week 等，重复 tick 不产生重复任务/通知。
   - 错过补跑：启动或 tick 时基于 DB 中上次成功执行时间与计划表，补齐未执行的最近周期（不无限补历史，限定窗口）。
2. Worker `main.py`：调度改为按配置调用多个 workflow 内部端点（沿用 `call_internal_workflow` 及内部 token），每项独立 try/except，互不拖垮；`LINK_SCHEDULER_INTERVAL_SECONDS` 兼容，新增/明确调度间隔配置。n8n 保持可选，不删除现有 n8n JSON/端点。
3. API（`routers/internal.py` 或新管理端点）：提供执行状态查询（最近/下次执行时间、成功/失败）与人工补跑入口（operator/admin + CSRF + 审计）；失败告警走站内通知/日志，不新增外部邮件依赖。
4. 前端后台页面：展示各 WF 最近/下次执行时间、状态、失败原因，提供人工补跑按钮。
5. 文档：`README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/OPERATIONS_MANUAL.md` 明确区分：API 逻辑已实现 / n8n JSON 未导入联调 / 默认自动执行 / 仅人工调用 / 必须启用 n8n 才定时（P2-02 一并处理）。

**自动化测试（`workers/backlink_worker/tests` 扩展 + API 集成测试）**
- 默认 `N8N_ENABLED=false` 配置下，一次调度 tick 调用全部应当调度的工作流（mock 内部端点，断言调用集合与参数）。
- 同一周期重复 tick 不产生重复 job/通知（幂等）。
- Worker 重启/停机跨越多个周期后，补跑最新遗漏周期且不重复补跑已成功周期。
- 单个工作流失败不影响其他工作流继续调度，失败状态落库。
- 执行记录查询与人工补跑接口：权限/CSRF/审计、补跑结果记录。
- 时间边界：按 `APP_TIMEZONE` 计算日/周边界（含跨日测试）。

**验收**：默认配置必要工作流自动执行；重启不永久错过；重复不产生重复；后台可见执行状态。

---

## 五、P2 详细任务（P1 复审通过后执行）

### P2-01：README 13 个失效链接与规格书归档 —— **需先决策**

> **执行状态（2026-12-17）：已完成（方案 A）**。`.gitignore` 调整后 README 引用的交付文档与 `docs/evidence/` 纳入版本管理，敏感文件（如 `docs/账号密码.txt`）仍保持忽略；新增 `scripts/check_doc_links.py` 校验根目录与 `docs/` 下共 34 个 Markdown（41 个本地链接）并接入 `scripts/check.ps1`；`docs/ACCEPTANCE_REPORT.md` 已更新为 2026-12-17 实测结果与未覆盖范围。

- 现状：13 个文件在本地存在，但被 `.gitignore` 排除，公开仓库 main 无这些文件。
- 方案 A（推荐，与审计"正式规格书应纳入仓库"一致）：调整 `.gitignore`，纳入 README 引用的交付文档与 `docs/evidence/`（注意排除真正的敏感文件如 `docs/账号密码.txt` 已单独 ignore），提交规格书与验收报告；为验收报告补充测试命令、环境、真实结果、未覆盖范围。
- 方案 B（若产品坚持本地保留）：删除/改写 README 中 13 个失效链接为说明性文字，明确文档仅本地保留；但不满足审计"正式规格书进入仓库"要求，复审可能不通过。
- 无论哪种方案：新增文档链接检查脚本（扫描 README 相对链接并校验目标存在），纳入 `scripts/check.ps1` 或独立检查；修复后给出检查输出。

### P2-02：工作流交付状态说明统一

> **执行状态（2026-12-17）：已完成**。`README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/OPERATIONS_MANUAL.md` 统一为五态口径（API 业务逻辑已实现 / Worker 默认自动调度 WF-01~06 / 执行记录与人工补跑 / n8n JSON 仅模板 / 必须启用 n8n 的流程：无）。
- 在 `README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md` 用统一口径分象限写清五种状态；不把"JSON 文件存在"写成"自动化已运行"。与 P1-04 一起改。

### P2-03：canonical 变化风险提示

> **执行状态（2026-12-17）：已完成实现与自动化验证**。`apps/api/app/verification/service.py` 增加 `CANONICAL_MISMATCH_RISK_FLAG` / `is_canonical_mismatch` 与独立风险标记、站内通知 `link_canonical_mismatch`（去重且不影响外链 active 判定）；API/前端展示风险标记；新增跨域 canonical、canonical 指向不存在页面、canonical 指向内网地址不抓取等测试。负控（临时令判定恒 False）按预期变红后恢复。
- `apps/api/app/verification/service.py`、`apps/api/app/fetching/extract.py`：区分 HTTP 最终 URL 与页面 `<link rel=canonical>`；canonical 与来源 URL 不同（尤其跨域）时打独立风险标记/站内通知，不直接判失效；增加跨域 canonical、canonical 指向不存在页面、canonical 指向内网（配合 P1-01 阻断）测试。

### P2-04：搜索 API 预算原子预留与计费口径

> **执行状态（2026-12-17）：已完成实现与自动化验证**。`apps/api/app/discovery/service.py` 使用 PostgreSQL transaction advisory lock 原子完成预算检查与预留（先占用、取消/拒绝回补，提交后再调用供应商）；`finalize_search_usage` 按供应商规则记账（DeepSeek 成功才计费、失败不计；Brave 按外发请求计费、未发请求不计）；`DiscoveryRun` 记录 `attempts` / `external_request_count` / `success_request_count` / `billed_request_count` / `billing_rule` / `billing`；M3 复审整改新增超时预留回收（`SEARCH_RESERVATION_TIMEOUT_MINUTES` 默认 15 分钟，按供应商规则标记 `unknown`，工作流 tick 幂等回收）及测试；新增预算预留、两线程并发预算、失败计费规则、execute 成功/失败 429 等测试。默认预算 0、搜索 API 保持关闭。负控（临时去掉预留成本判断、临时令回收计费恒 False）按预期变红后恢复。
- `apps/api/app/discovery/service.py`、`config.py`、`discovery/providers/search.py`：用 DB 行锁/预算预留（先原子占用再调用，失败按供应商口径回补/记账）；区分尝试/成功/实际计费请求；记录每个 discovery run 的真实外部请求数；默认预算 0、搜索 API 保持关闭；增加并发预算测试（两个并发请求不能同时越界）。

---

## 六、验证与门禁（每项改完即执行，最终全量执行）

1. 后端：`cd apps/api && .\.venv\Scripts\python.exe -m pytest -q`（新测试 + 既有测试全绿）。
2. Worker：`cd workers/backlink_worker && .\.venv\Scripts\python.exe -m unittest discover -s tests -v`。
3. 前端：`cd apps/web && pnpm typecheck && pnpm test && pnpm build`。
4. 一键：`scripts/check.ps1` 全量通过。
5. 每个 P1 至少一组"负控"测试：故意还原旧实现时测试必须变红，证明断言有判别力。
6. 测试报告记录：命令原文、环境（本地 Windows / 版本）、通过/失败数、未覆盖范围；未实际运行的 Docker/生产环境端到端验证要明确标为未覆盖，不用文档自述数字替代。

## 七、交付物清单

- [x] `P1_FIX_PLAN.md`（本文件，随实际执行更新）
- [x] `P1_FIX_CHANGELOG.md`（按 P1-01/02/03/04 列改动文件、提交、行为变化、迁移说明）
- [x] `P1_FIX_TEST_REPORT.md`（命令 + 真实输出 + 负控证据 + 未覆盖范围）
- [x] 更新 `KNOWN_ISSUES.md`、`README.md`（及其他受影响的 `docs/`：`ARCHITECTURE.md`、`DATABASE.md`、`AUTO_POLICY_INFERENCE.md`、`SECURITY.md`、`N8N_WORKFLOW_GUIDE.md`、`OPERATIONS_MANUAL.md`）
- [ ] 提交后暂停，等待代码复审；不自行部署

## 八、需要人拍板的决策点

1. **P2-01 文档归档**：采纳方案 A（把规格书与交付文档纳入版本库）还是方案 B（本地保留并改 README）？默认按方案 A 执行。
2. **P1-03 存量数据**：迁移后所有既有机会默认"未人工核实"，需要运营重新逐项核实才能进入 ready（安全但需人工工作量），是否接受？
3. **P1-02 限速默认阈值**：建议默认单 IP 15 分钟内最多 20 次失败登录（可配置），账号级失败阈值维持 5 次但仅对非可信来源/跨 IP 聚合策略生效；如有运营偏好可调整。

---

## 九、下一步立即行动

1. 运行 `scripts/check.ps1` 记录基线（不改代码）。
2. 按顺序实施 P1-01 → P1-03 → P1-02 → P1-04，每项包含迁移（如涉及）、实现、自动化测试（含负控）与文档更新。
3. 全部 P1 完成后运行全量检查，填写三份 P1 交付文档，更新 KNOWN_ISSUES/README，停止并提交复审。
