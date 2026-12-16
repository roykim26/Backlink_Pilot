# BacklinkPilot V1.0 第一版代码审计与规划偏差报告

- 审计日期：2026-12-16
- 仓库：<https://github.com/roykim26/Backlink_Pilot>
- 分支：`main`
- 范围：当前公开仓库 204 个文件；静态代码审查、目录/文档完整性检查、与此前确认的 V1.0 规格对照。
- 限制：本次未连接服务器、未部署、未执行真实外链提交，也未在审计环境实际运行测试。

## 一、总体结论

**第一版已形成较完整的产品骨架，但暂不建议生产部署，更不能开始真实外链提交。**

已实现的主要模块包括 FastAPI、Next.js、PostgreSQL、Python Worker、登录/CSRF/RBAC/审计、seed/CSV/RSS/Search API 发现适配器、抓取与 robots/限速、规则评分与风险推断、人工审核、申请草稿与人工提交登记、外链台账与验证、Docker 部署及备份/回滚脚本。

但发现 **4 项 P1 问题**：SSRF DNS 校验竞态、登录保护不足、外链政策推断与人工核实未充分分离、默认运行模式下必要工作流未全部自动调度。另有 README 中 13 个失效文件链接，正式规格书也没有进入仓库。

| 维度 | 判断 |
|---|---|
| 总体架构 | 基本符合，服务拆分合理 |
| 核心业务流程 | 大体实现 |
| 外链政策人工闸门 | 需要收紧 |
| 抓取安全 | 存在重要缺口 |
| 账号安全 | 需要加强 |
| 自动化调度 | 部分完成 |
| 数据库与历史追溯 | 基本完整 |
| 测试 | 有测试体系，但本次未运行 |
| 部署运维 | 脚本较完整，生产未验证 |
| 文档交付 | 不合格，存在 13 个失效链接 |

建议先完成 P1，再针对性复审，通过后才进入本地完整验收和生产部署评估。

## 二、P1：必须优先修复

### P1-01：SSRF 防护存在 DNS 解析竞态

**涉及文件：**
- `apps/api/app/discovery/http.py`
- `apps/api/app/discovery/urls.py`
- `apps/api/app/fetching/fetcher.py`
- `apps/api/app/fetching/robots.py`

`resolve_and_validate()` 会先解析域名并检查 DNS 返回 IP 是否公网；但随后 `fetch_public_url()` 将原始域名 URL 交给 HTTPX 自行连接。预检 DNS 和实际连接 DNS 不是同一次操作，也没有把已验证 IP 固定到连接。

**风险：**攻击者控制的域名可能在预检时返回公网 IP，在实际连接时返回内网或云元数据 IP，形成 DNS rebinding / TOCTOU 风险。系统会处理外部 RSS、CSV、seed 和搜索结果 URL，因此该问题属于实际安全边界。

**修复要求：**
1. 将 DNS 解析与实际 TCP 连接绑定，确保连接只能使用已验证的公网 IP。
2. 使用自定义 HTTPX transport/resolver 或其他可靠的 IP pinning 方案。
3. 保留原始域名作为 HTTP Host 和 TLS SNI，不能简单把 URL 主机名替换成 IP 后破坏 HTTPS 校验。
4. 每次重定向都重新解析、校验并固定下一跳 IP。
5. 增加公网→私网 DNS rebinding、混合 DNS 记录、重定向到 `127.0.0.1`、`169.254.169.254`、`100.100.100.200`、IPv4-mapped IPv6 等测试。

**验收：**DNS 预检通过但实际连接试图访问私网 IP 时必须阻断；不能只验证 resolver 返回值，必须证明实际连接 IP 就是已校验 IP。

### P1-02：登录只有账号锁定，没有 IP/来源维度限速

**涉及文件：**
- `apps/api/app/routers/auth.py`
- `apps/api/app/deps.py`
- `apps/api/app/config.py`

当前登录连续失败达到默认 5 次后锁定账号 15 分钟，但没有看到按来源 IP、IP 段或全局登录频率实施限速。`client_ip()` 直接取 `X-Forwarded-For` 第一个值，未体现可信代理边界。

**风险：**知道管理员邮箱的攻击者可以持续输错密码锁定管理员账号，造成拒绝服务；公开登录入口也容易遭遇密码喷洒。客户端伪造转发头还可能污染审计来源 IP。

**修复要求：**
1. 增加 IP 维度短时登录限速。
2. 采用账号与 IP 联合保护，避免少量恶意请求轻易锁死管理员账号。
3. 不存在的账号也执行一致限速，避免账号枚举。
4. 仅信任来自 Caddy/可信代理的转发头。
5. 增加暴力尝试、账号锁定、代理头伪造测试。

**验收：**单 IP 高频尝试会被限制；伪造 `X-Forwarded-For` 不会污染可信审计来源；正常管理员不会因少量恶意请求而轻易持续锁定。

### P1-03：机器推断的免费/无需互链状态可能被当成已核实状态

**涉及文件：**
- `apps/api/app/risk_engine/inference.py`
- `apps/api/app/submissions/service.py`
- `apps/api/app/routers/submissions.py`
- `apps/web/src/app/(protected)/opportunities/[id]/page.tsx`
- `apps/web/src/app/(protected)/submissions/[id]/page.tsx`

`inference.py` 对部分资源页/目录/社区或公共机构域名，在未发现收费关键词时，会把 `free_status` 推断为 `free`，把 `exchange_status` 推断为 `no_exchange`，证据标记为 `inferred`、置信度 `medium`，并注明并非页面明示。

但 `evaluate_ready_gate()` 主要检查字段值是否为 `free` 和 `no_exchange`，没有检查证据来源是否明确，或是否经过人工逐项核实。ready 接口的 `rules_confirmed` 是笼统确认，没有单独绑定免费和互链政策证据。

**风险：**没有发现收费信号不等于明确免费；没有发现互链要求不等于站点确认不要求互链。仅凭中等置信度推断，可能进入 ready / approved / submitted 流程，触及项目最重要的合规红线。

**修复要求：**
1. 分离机器推断状态与人工核实状态。
2. ready 门禁必须检查核实状态，而不只是字段值。
3. `inferred`、`medium`、`low`、`unknown` 默认不得通过 ready 门禁。
4. 增加独立确认项：已核实免费、已核实无需互链、已核实允许当前人工提交方式。
5. 每项确认保存核实人、时间、证据 URL、证据摘录/说明；政策变化后允许重新核实并使旧确认失效。
6. 无法找到明确依据时保持 `needs_research`，不能默认按免费处理。

**验收：**只有推断 free/no_exchange 而无人工证据的机会不能进入 ready；硬性收费/互链规则不能被勾选确认绕过；后台清楚区分机器推断和人工核实。

### P1-04：默认关闭 n8n 时，Worker 只自动调度 WF-05

**涉及文件：**
- `docker-compose.yml`
- `.env.example`
- `workers/backlink_worker/backlink_worker/main.py`
- `apps/api/app/workflows/service.py`
- `n8n/workflows/wf-01` 至 `wf-06`

`.env.example` 中 `N8N_ENABLED=false`，Compose 将 n8n 设为可选 profile。Worker 的内置 scheduler 当前只调用 `wf05/enqueue-due-link-checks`，没有同时调度 WF-01、WF-02、WF-03、WF-04、WF-06。

**影响：**默认配置下，每日发现、候选评估入队、待审核提醒、申请跟进提醒和周报不会按计划自动执行。工作流 JSON 存在不等于工作流正在运行。

**修复要求：**
1. 考虑 2GB 服务器限制，建议把必要调度整合到 Worker，n8n 保持可选。
2. 明确每个 WF 的调度频率、时区、幂等键和失败重试。
3. 增加执行记录、最近/下次执行时间、失败告警和人工补跑入口。
4. 若仍依赖 n8n，必须在产品状态中明确哪些流程未启用时不会自动运行。

**验收：**`N8N_ENABLED=false` 默认配置下必要工作流仍自动执行；Worker 重启不永久错过调度；重复执行不产生重复任务/通知；后台可查看执行状态。

## 三、P2：建议一并处理

### P2-01：README 有 13 个指向仓库内不存在文件的链接

经当前 `main` 文件树与 README 相对链接比对，以下 13 个目标不存在：

```text
docs/SERVER_PREFLIGHT_REPORT.md
docs/SPRINT_1_PLAN.md
docs/SPRINT_1_ACCEPTANCE.md
docs/SPRINT_2_ACCEPTANCE.md
docs/RISK_TEST_REPORT.md
docs/SPRINT_3_ACCEPTANCE.md
docs/SPRINT_4_ACCEPTANCE.md
docs/VERIFICATION_TEST_REPORT.md
docs/SPRINT_5_ACCEPTANCE.md
docs/ACCEPTANCE_REPORT.md
docs/LOCAL_DISCOVERY_AND_UI_TRIAL_REPORT.md
docs/evidence/server-preflight-2026-12-15.txt
BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md
```

**修复：**补齐真实文件或删除无效链接；正式规格书应纳入仓库或提供明确受控位置；验收报告必须包含测试命令、环境、真实结果和未覆盖范围；增加文档链接检查脚本。

### P2-02：n8n 工作流的交付状态描述不清

应在 README、ARCHITECTURE、KNOWN_ISSUES 中明确区分：
- API 业务逻辑已实现；
- n8n JSON 已生成但未导入/联调；
- 默认配置会自动执行的流程；
- 只能人工调用的流程；
- 必须启用 n8n 才能定时运行的流程。

不能将“JSON 文件存在”写成“自动化工作流已运行”。

### P2-03：canonical 变化需要更明确的复核提示

**涉及：**`apps/api/app/verification/service.py`、`apps/api/app/fetching/extract.py`

当前能提取并保存 canonical，但需要区分 HTTP 最终 URL 与页面 canonical URL。canonical 不同于来源 URL 时，应增加独立风险标记/通知；不能仅因 canonical 不同就判定链接失效。补充跨域 canonical、canonical 指向不存在页面等测试。

### P2-04：搜索 API 预算检查需要考虑并发和真实计费口径

**涉及：**`apps/api/app/discovery/service.py`、`apps/api/app/config.py`、`apps/api/app/discovery/providers/search.py`

当前调用前检查日/月预算，调用后写 usage；默认预算为 0 且搜索 API 关闭，这点正确。但“先检查、后调用、再记录”不是原子操作，未来并发任务可能同时通过检查。

**修复：**用数据库锁/预算预留实现原子控制；区分尝试、成功、实际计费请求；按供应商规则记录失败请求是否收费；明确每个 discovery run 的真实外部请求数；增加并发预算测试。

## 四、与原始 V1.0 规划的符合度

| 规划项 | 当前状态 | 判断 |
|---|---|---|
| 独立部署、不影响 ShikakuCheck | 独立 Compose、数据库、卷、网络，端口绑定回环 | 符合设计，生产未验证 |
| FastAPI + Next.js + Worker + PostgreSQL | 对应服务存在 | 符合 |
| n8n 工作流 | 6 个 JSON/API endpoint，n8n 默认关闭 | 部分符合，见 P1-04 |
| seed/CSV/RSS/Search API 发现 | Provider 已有 | 基本符合，付费源默认关闭正确 |
| 日本优先、英语次之 | 日英关键词和模板存在 | 基本符合 |
| URL 规范化与去重 | 有 parser/normalizer/去重 | 基本符合 |
| SSRF 防护 | 静态 IP/DNS/重定向检查 | 部分符合，见 P1-01 |
| robots、限速、验证码停止 | 对应模块存在 | 基本符合，仍需边界测试 |
| 六维评分 | `scoring/model.py` 实现权重 | 符合方向 |
| 硬性风险优先于 AI | 风险引擎有对应逻辑 | 基本符合 |
| AI 不自动批准 | AI 默认关闭，审核由人工执行 | 符合方向 |
| 免费外链、拒绝互链 | 规则与 ready gate 存在 | 部分符合，见 P1-03 |
| 人工审核与申请草稿 | API、后台、日英模板和修订历史存在 | 基本符合 |
| 人工批准后手动提交 | ready/approve/mark-submitted 分阶段 | 基本符合，需加强政策证据 |
| 不自动注册/提交/发邮件 | 配置校验与 API 门禁 | 符合 |
| 外链验证与历史 | 验证服务和只追加历史 | 基本符合 |
| 备份/恢复/部署/回滚 | 脚本和文档存在 | 本地交付为主，生产未验证 |
| 完整交付文档 | 13 个失效链接，规格书缺失 | 不符合 |

## 五、值得保留，不建议推倒重做

1. 独立 Compose 部署、独立数据库/卷/网络，不与 ShikakuCheck 数据库耦合。
2. PostgreSQL `jobs` + `FOR UPDATE SKIP LOCKED`，适合低资源服务器，无需为了技术栈完整引入 Redis。
3. `audit_logs` 只追加设计。
4. 草稿、ready、人工批准、人工提交登记分阶段的状态机。
5. `link_checks` 只追加历史。
6. 付费 API 和 AI 默认关闭、预算为 0。
7. n8n 可选化是合理资源适配，但必要工作流应由 Worker 补齐。
8. 当前未擅自执行生产部署，必须继续保持这一边界。

## 六、建议修复顺序

| 顺序 | 编号 | 任务 | 级别 |
|---:|---|---|---|
| 1 | P1-01 | 修复 SSRF DNS 校验与实际连接不一致 | P1 |
| 2 | P1-03 | 收紧免费/互链人工核实门禁 | P1 |
| 3 | P1-02 | 增加登录 IP 限速与可信代理处理 | P1 |
| 4 | P1-04 | 补齐默认运行模式下的 WF 调度 | P1 |
| 5 | P2-01 | 修复 README 失效链接、补齐规格书 | P2 |
| 6 | P2-02 | 统一工作流交付状态说明 | P2 |
| 7 | P2-03 | 完善 canonical 变化提示 | P2 |
| 8 | P2-04 | 预算并发预留和计费口径 | P2 |

## 七、给 DeepSeek Harness 的执行边界

本报告是审计结果，不是生产部署授权。

1. 先阅读本报告和仓库代码，再制定修复计划。
2. 先完成 P1，不要扩大重构范围。
3. 每个 P1 必须有自动化测试，不能只改代码和 README。
4. 不得开启 DeepSeek Search、Brave Search 或 AI 付费调用。
5. 不得自动注册网站、自动提交外链、自动发送邮件或评论。
6. 不得修改 ShikakuCheck 生产代码、数据库、Caddy、DNS、防火墙或服务器配置。
7. 不得运行生产部署脚本，不得 SSH 修改生产服务器。
8. 不得把“测试文件存在”写成“测试通过”；必须提供真实命令和输出。
9. 交付 `P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`，并更新 `KNOWN_ISSUES.md`、`README.md`。
10. 完成后暂停，等待代码复审，不得自行部署。

## 八、审计边界

- 审计基于 `main` 分支，不代表生产环境已运行同版本。
- 未连接阿里云服务器，未做生产网络探测。
- 未实际运行 pytest、Worker unittest、Vitest、typecheck 或 Docker build。
- README / KNOWN_ISSUES 中的测试通过数字属于仓库文档自述，本次未独立复现。
- 未对外部搜索 API 的实际可用性、价格和条款进行供应商认证。
- 所有运行时行为仍需在本地 Docker 环境做端到端复测。

**最终建议：当前版本可作为本地开发和修复基线，但暂不具备生产上线验收条件。优先处理 P1-01 与 P1-03，分别关系服务器安全边界和项目最重要的外链合规红线。**


## 附录：关键问题代码定位（当前 main 分支）

以下行号用于帮助 DSH 快速定位；修改前应以当前最新提交重新核对行号。

| 编号 | 文件 | 重点位置 |
|---|---|---|
| P1-01 | `apps/api/app/discovery/http.py` | `resolve_and_validate()` 约第 42–68 行；`fetch_public_url()` 中预检后调用 `client.stream()` 约第 112–130 行 |
| P1-02 | `apps/api/app/routers/auth.py` | 登录失败计数与账号锁定约第 87–122 行 |
| P1-02 | `apps/api/app/deps.py` | `client_ip()` 直接读取 `X-Forwarded-For` 约第 25–34 行 |
| P1-03 | `apps/api/app/risk_engine/inference.py` | 免费状态推断约第 169–195 行；互链状态推断紧随其后 |
| P1-03 | `apps/api/app/submissions/service.py` | `evaluate_ready_gate()` 对 `free_status` / `exchange_status` 的检查约第 84–95 行 |
| P1-03 | `apps/api/app/routers/submissions.py` | ready 操作通用确认项约第 356–400 行 |
| P1-04 | `workers/backlink_worker/backlink_worker/main.py` | scheduler 只调用 WF-05 约第 33–56 行 |
| P2-01 | `README.md` | 文档导航与失效链接约第 20–55 行 |
