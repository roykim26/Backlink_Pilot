# ARCHITECTURE — BacklinkPilot V1.0

> 面向 ShikakuCheck（https://shikakucheck.com/）的独立自动化外链运营管理系统：自动发现、采集、评估、验证，人工审核与人工确认提交。
>
> 本文档以 `BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md` 为依据，并结合 Sprint 0 服务器只读预检结果（实际为 **Caddy 容器** 而非宝塔 Nginx；服务器 2GB 内存）做了落地适配。**业务约束不变。**

---

## 1. 目标、范围与硬性约束

### 1.1 V1.0 目标

1. 自动发现与采集潜在外链机会（关键词、RSS、种子源、CSV、搜索 API 适配器）。
2. 识别网站主题相关性和质量，计算 0–100 评分并保存证据。
3. 自动排除付费外链、链接交换、垃圾/诈骗/博彩/色情站和外链出售站（硬性规则优先级高于 AI 与总分）。
4. AI 辅助评估（分类、摘要、风险提示、证据和置信度），AI 只给建议，不直接批准/拒绝/提交。
5. 人工审核并确认是否提交（Approve / Reject / Needs Research / Block Domain / Whitelist）。
6. 跟踪申请状态和第三方反馈，保存提交执行人、时间和证据。
7. 定期验证已发布外链是否存在及其属性（href、锚文本、rel、noindex、canonical、HTTP 状态）。
8. 提供完整的运营统计、审计日志和管理后台。

### 1.2 硬性业务约束（不可协商、不可为自动化放宽）

- 只允许免费外链：不接受任何付费收录、赞助、会员收费或购买链接。
- 不接受任何形式的链接交换或互链要求。
- 不向垃圾站、低质量站、诈骗站、博彩色情站和外链出售站提交。
- 不自动注册第三方账号。
- 不绕过验证码、反爬机制或网站访问限制。
- 不自动群发邮件、评论或论坛帖子。
- 所有外部提交操作必须经过人工确认（默认配置：V1.0 不自动提交）。
- 不得虚构 ShikakuCheck 的产品功能、用户数据、评价或机构关系。ShikakuCheck 的准确描述：资格考试信息整理、资格信息查询和相关信息展示；**不得声称题库、在线学习、模拟考试、培训课程等不存在的能力**。

### 1.3 V1.0 明确不做

- 不自动注册第三方账号，不自动填写并提交第三方表单，不自动发帖/评论/私信，不自动发送冷邮件。
- 不购买外链数据包或付费目录服务。
- 不自动向第三方提出互链请求。
- 不承诺获取 Google/Bing 完整外链数据库，不把 Search Console 报告当作可调用 API。
- 不修改 ShikakuCheck 生产站点代码、页面、内容、数据库或配置。

### 1.4 市场和语言

- 第一优先级：日本（ja-JP）；第二优先级：英语（en）；其他国家/语言 V1.0 仅支持人工导入。
- 主题优先级：日本资格考试/国家资格/民间资格 → 职业发展与就业 → 教育资源/学习资源/考试信息 → 日本个人博客与独立媒体 → 有实际受众的产品目录/开发者社区 → 大学/协会/公共机构资源页。
- **待用户确认**：第一轮是否只做日本市场（建议是）；见预检报告 D6。

---

## 2. 架构总览

### 2.1 运行拓扑（生产，Sprint 6 才落地）

```text
                          Internet (HTTPS)
                                |
                   Cloudflare DNS (A 记录, 仅 DNS)
                                |
                                v
            +----------------------------------------+
            | 现有 Caddy 容器 (deploy-caddy-1)        |   <-- 共享基础设施；改动需用户确认
            |  shikakucheck.com / 其他站点保持不变    |
            |  backlink.shikakucheck.com -> web:8100 |
            +--------------------+-------------------+
                                 | deploy_default(仅 web 容器接入; 网络别名 backlinkpilot-web)
                                 v
   +-------------------------------------------------------------+
   | BacklinkPilot 独立 Compose 项目: backlinkpilot_net          |
   |                                                              |
   |   +----------------------+    服务端 /api 反向代理           |
   |   | web (Next.js :8100)  |---------------------------+      |
   |   +----------+-----------+                           v      |
   |              | 用户浏览器同源访问          +------------------+---+
   |              | (Cookie 会话, CSRF)         | api (FastAPI :8101)  |
   |              |                             | REST /api/v1, 认证,   |
   |              |                             | RBAC, 审计, 业务状态机 |
   |              |                             +----+-----------+-----+
   |              |                                  |           |
   |              |           +----------------------+           |
   |              |           v                                  v
   |              |   +------------------+   backlinkpilot_data  +------------------+
   |              |   | worker (Python)  |---------------------|  postgres (:5432) |
   |              |   | 抓取/评估/验证   |   (仅内部; 不发布端口) |  独立卷 pgdata    |
   |              |   +--------+---------+                      +------------------+
   |              |            |                                 ^
   |              |            | jobs 表队列 (FOR UPDATE SKIP LOCKED)
   |              |            v                                 |
   |              |   +------------------+  n8n profile(可选)      |
   |              |   | n8n (:5678)      |------------------------+
   |              |   | 仅编排/定时/通知 |  独立库 backlinkpilot_n8n
   |              |   +------------------+
   |              +-- 日志轮转 / 健康检查 / 资源限额 (每个容器)
   +------------------------------------------------------------------+
                 |                     |                    |
                 v                     v                    v
         搜索 API (可选,付费)      公开网页 (httpx)      DeepSeek AI API
          默认关闭/预算上限         遵守 robots/限速      默认关闭/预算上限
```

### 2.2 关键设计决策

| 决策 | 内容 | 理由 |
|---|---|---|
| 独立部署 | 独立目录 `/opt/backlinkpilot`、独立 Compose 项目 `backlinkpilot`、独立网络、独立数据库与卷、独立 `.env` | 不与 ShikakuCheck 生产系统耦合；回滚/停止不影响现有站点 |
| 后端/编排分离 | 业务逻辑在 FastAPI + Python Worker；n8n 只做定时与流程编排 | 可测试、可版本控制，避免把业务塞进 n8n 节点 |
| 无 Redis（V1.0） | `jobs` 表 + 行锁队列，Worker 并发 1 | 降低部署复杂度与内存开销（2GB 服务器） |
| 浏览器渲染默认关闭 | 优先静态 HTTP 抓取（httpx）；Playwright 生产默认禁用 | Chromium 内存占用高；规格仅要求必要页面才渲染；安全（不执行自动提交） |
| 管理入口同源 | 浏览器只访问 web 子域名；Next.js 服务端将 `/api/*` 反向代理到 `api:8101` | 只暴露一个站点；Cookie 同源；API 不直接暴露公网；无需再改 Caddy 为 API 开路由 |
| 反向代理复用现有 Caddy | 不安装宝塔/Nginx；不新建占用 80/443 的代理 | 服务器实际使用 Caddy；避免端口冲突。Caddyfile 改动列为 Sprint 6 需确认操作（历史上有被覆盖事故） |
| 端口仅绑 127.0.0.1 | web/api/n8n 宿主端口 8100/8101/8102 都绑回环；PostgreSQL 不发布端口 | 防止端口直接暴露公网；Caddy 通过 Docker 网络访问 web |
| 付费能力默认关闭 | 搜索 API、AI 默认 `ENABLED=false`，成本上限默认 0 | 不在用户确认前产生费用；配额与成本可审计 |
| 人工闸门 | 任何机会必须人工批准；提交需满足 7 条安全闸门；V1.0 不自动提交/发邮件 | 硬性业务约束 |

### 2.3 与规格书的适配偏差（需用户知悉/确认）

1. 反向代理：规格写「现有宝塔 Nginx」，实际为 Caddy 容器 `deploy-caddy-1`（`/opt/jpqm/deploy/caddy/Caddyfile`）。建议复用 Caddy。
2. 资源：2GB 内存下建议核心 4 服务运行并严格限额；n8n 作为可选 profile 延后。
3. n8n 内存占用大：核心定时任务由 Worker 内置调度实现（P1-04 已落地，默认每 60 秒 tick，WF-01~06 全部可自动执行）；n8n 保持可选、默认关闭，WF-01~06 的 JSON 已提供但未导入联调，启用前需按指南验证。
4. 部署目录：生产使用 `/opt/backlinkpilot`；本地开发直接使用仓库根目录。

---

## 3. 组件职责

### 3.1 `web`（Next.js + TypeScript 管理后台）

- 页面：登录、Dashboard、机会列表/详情、审核操作、申请管理、外链台账、通知提醒、工作流调度（状态/失败原因/人工补跑）、风险与设置（黑名单/白名单、关键词、数据源开关）、审计日志、任务与失败重试、用户管理（管理员）。
- 只调用同源 `/api/v1/*`；Next.js 服务端 rewrites 转发到 `http://api:8101/api/v1/*`。
- 不直接连接数据库，不存放业务密钥（仅 `API_INTERNAL_BASE_URL`）。
- 不提供任何自动提交/自动注册按钮；邮件只生成草稿与复制按钮。

### 3.2 `api`（FastAPI）

- 提供 `/api/v1` REST API：认证、会话、CSRF、RBAC、审计、机会审核与政策人工核实、申请草稿/批准/记录已提交/反馈、外链台账、黑名单/白名单、关键词、任务、工作流状态查询与人工补跑、设置、dashboard 统计。
- 实现所有业务状态机与安全闸门（如 `ready` 7 条、`submitted` 必填执行人/时间/证据）。
- 对外部网页/AI 的直接调用尽量放在 Worker；API 只负责 HTML/JSON 解析与快速校验（如 URL 校验复用同一安全模块）。
- 提供 `GET /api/v1/health`（存活）与 `GET /api/v1/health/ready`（数据库可用）。
- 对 n8n/内部任务暴露 `/api/v1/internal/*`，要求 `X-Internal-Token`（仅 Docker 内网可达，不经公网）。
- 以非 root 用户运行（容器内 `app` 用户）。

### 3.3 `worker`（Python 后台任务）

- 轮询 `jobs` 表（`SELECT ... FOR UPDATE SKIP LOCKED`），一次领取一个任务（默认并发 1）。
- 任务类型（V1.0）：`discover_run`、`fetch_evaluate_opportunity`、`verify_backlink`、`generate_report`、`send_notification`（仅已配置渠道）、`scheduled_enqueue`（内置定时，向 jobs 写入到期的任务）。
- 内置调度器（P1-04）：默认每 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 秒对 WF-01~06 做一次槽位检查；兼容旧变量 `LINK_SCHEDULER_INTERVAL_SECONDS`（优先级低于新变量，0 表示禁用）。按 `APP_TIMEZONE` 计算日/周/10 分钟槽位，通过 internal API 调 `run-scheduled`，由数据库 `workflow_executions` 的唯一幂等键保证同一槽位只成功执行一次；单次 tick 只补最近一个遗漏周期（受限窗口，不无限补历史）；单个工作流失败隔离并写 `workflow_executions` + `workflow_failed` 站内通知，不拖垮其余工作流。
- 职责：低频抓取公开页面（httpx，遵循 SSRF/robots/限速规则）、解析页面、规则硬性拒绝、AI 评估（可选）、外链验证、统计汇总、通知投递（不群发邮件）。
- 失败重试：最多 `JOB_MAX_ATTEMPTS=3`，指数退避；写 `last_error`；失败任务在看板可见并可人工重试。
- Worker 运行在独立容器，非 root，资源限额。

### 3.4 `postgres`（PostgreSQL 18）

- 单实例保存 BacklinkPilot 业务数据、`jobs` 队列、审计日志。**不连接、不复用 ShikakuCheck 的 `qualification_media` 数据库。**
- 不发布宿主端口；仅 `api`/`worker`/`n8n` 通过内部 Docker 网络访问。
- 使用命名卷 `backlinkpilot_pgdata`；独立用户 `backlinkpilot`。
- n8n 使用同一实例下独立数据库 `backlinkpilot_n8n` 与独立用户 `n8n`（初始化脚本创建，或单独 schema/数据库）。

### 3.5 `n8n`（可选 profile：`workflows`）

- 可选增强，仅在显式启用 `N8N_ENABLED=true` + `workflows` profile 时启动；调用 API 的 `/api/v1/internal/workflows/*` 或入队 jobs，调用失败重试，汇总结果。
- 使用独立数据库 `backlinkpilot_n8n`；启用自己的用户认证；不裸露公网（宿主端口绑 127.0.0.1，或经 Caddy 子路径 + 认证，Sprint 6 决定）。
- 默认不启动（`N8N_ENABLED=false` + Compose profile）；Worker 内置调度已默认覆盖全部 WF-01~06，不启用 n8n 不影响自动化。n8n 与内置调度同时启用时建议只保留一种定时源（业务写入幂等，但会产生重复入口调用）。

### 3.6 `backup`（宿主机 cron，Sprint 6 实现）

- 独立脚本 `scripts/backup.sh`：用 `docker compose exec -T postgres pg_dump -Fc` 导出 `backlinkpilot`（及 n8n 配置如启用）到 `/var/backups/backlinkpilot/backlinkpilot-YYYY-MM-DD.dump`；校验非空、生成 sha256；保留 14 天 + 每周留 8 份。
- 时间避开现有 ShikakuCheck 备份（现有每天 04:15）；建议每日 04:40 或 03:30，Sprint 6 确定。
- 恢复脚本 `scripts/restore.sh` + 恢复演练记录（Sprint 6 验收）。
- 不改动现有 `/var/backups/jpqm-*.dump` 备份。

---

## 4. 核心业务流程

### 4.1 发现（Sprint 2）

```text
关键词库 / RSS / 种子 URL / CSV → 发现适配器 → 原始结果
   → URL 规范化与 SSRF 预检 → 域名 upsert / 机会 upsert
   → 重复记录写入 discovery_run_items 与来源证据（不静默丢弃）
   → 写入 jobs: fetch_evaluate_opportunity
```

- 数据源适配器统一接口：`discover(query/seed) -> Candidate[]`；`search_api`、`rss`、`seed`、`csv` 独立启停。
- 搜索 API 适配器：`deepseek`（首选候选）、`brave`（备选），默认关闭；任何付费调用前先检查每日/每月成本上限与当日配额，记录到 `external_api_usage`。
- URL 规范化规则：仅 http/https；主机小写、去默认端口、去 fragment；规范化副本去除 `utm_*`/`gclid`/`fbclid` 等跟踪参数但保留原始 URL；不删除业务参数；保留原始 URL、最终跳转 URL、规范化 URL 与展示形式（IDN 存 ASCII + 展示）；详细算法在 Sprint 2 实现并测试。

### 4.2 抓取与硬性风控（Sprint 3）

```text
jobs 领取 → URL 安全校验（协议/解析 IP/重定向每一跳/大小与超时限制）
  → robots.txt 与访问政策检查 → 低频抓取公开页
  → 解析 title/description/正文摘要/外链环境/语言/页面元信息
  → 硬性规则（付费、互链、垃圾/诈骗/博彩/色情、纯链接农场、禁止自动化、黑名单）
     ├─ 命中 → review_status=rejected + hard_block_reason（最终不可被 AI 翻案）
     └─ 未命中但信息不足（free/exchange/automation 不明）→ 不得判合格，标记/进入 needs_review
  → （可选，AI_ENABLED=true 且预算允许）AI 评估 → JSON schema 校验 → 失败重试/降级 needs_review
  → 写回评分、证据、风险标签、来源；低置信度 → Needs Review
```

- **SSRF 防护**：禁止 localhost、私有 IP（10/8、172.16/12、192.168/16）、链路本地 169.254/16、CGNAT 100.64/10、云 metadata 地址（`169.254.169.254`、阿里云 `100.100.100.200`）、组播/保留地址和非 HTTP(S) 协议；DNS 解析后校验目标 IP；重定向限制 3 次且每一跳重新校验；响应体上限 2MB；超时。
- **访问政策**：`robots.txt` 遵守（`FETCH_RESPECT_ROBOTS=true`）；`FETCH_PER_DOMAIN_MIN_INTERVAL_SECONDS=5`、单域每日上限、全局每小时上限；遇到 403/429/验证码立即停止该域名任务并记 `blocked`/`inaccessible`，**不绕过**；User-Agent 带真实项目标识和联系邮箱。
- **硬性拒绝优先级**：命中任意硬性规则即 `rejected`，`hard_block_reason` 记录原因；不因总分高、白名单或 AI 判断而改变。黑名单域名直接拒绝；白名单只提高审核优先级，不能绕过硬性规则。

### 4.3 评分与决策（Sprint 3）

| 维度 | 权重 |
|---|---:
| 主题相关性 | 25 |
| 内容质量 | 20 |
| 网站真实性 | 15 |
| 页面/技术质量 | 15 |
| 外链环境 | 15 |
| 提交价值 | 10 |

- AI 输出必须通过 Pydantic/JSON schema 校验；字段包含 6 个分项分、`total_score`、`free_status`、`exchange_status`、`automation_policy`、`risk_flags`、`hard_block`、`decision`、`evidence[]`（claim/source_url/confidence）、`reasoning_summary`。
- 保存每次评估：provider、model、prompt_version、input hash、原始输出、解析后的建议、置信度、时间；写入 `ai_evaluations`。模型输出只作建议，不直接触发批准/拒绝/删除/提交。
- 阈值：85–100 高优先级待人工批准；70–84 普通待人工批准；50–69 补充调查；0–49 建议拒绝；硬性风险直接拒绝。低置信度/信息不足进入 Needs Review。

### 4.4 人工审核与提交（Sprint 4）

- 所有机会必须人工审核；审核页展示：候选页面/域名、标题/摘要/语言/类别、发现关键词与来源、总分与分项、AI 证据与置信度、free/exchange/automation 状态、风险标签、历史记录、建议提交方式、已核验的目标入口。
- 审核动作：Approve / Reject（填写原因）/ Needs Research / Block Domain / Whitelist Domain。全部写审计日志。
- 提交安全闸门：机会进入 `ready` 前必须满足：
  1. 人工审核已批准；
  2. 未命中黑名单和硬性拒绝规则；
  3. `free_status = free`（免费状态明确）；
  4. `exchange_status = no_exchange`（互链状态明确）；
  5. 申请方式和目标入口已核验；
  6. 申请内容已由运营人员审核；
  7. 操作人再次确认目标网站规则。
- 申请草稿（日文/英文）由运营人员编辑；保存模板版本、模型版本、最终人工修改稿与修订历史；文案只使用已核实信息，不虚构作者身份、资质、合作关系、评价或流量。
- `submitted` 状态必须具有 `submitted_by`、`submitted_at` 和提交证据或人工填写的执行说明；未经人工批准不得进入 `submitted`。V1.0 不执行自动提交、不自动发邮件（邮件仅生成草稿 + 复制按钮）。
- 跟进提醒只提醒人工，不自动发送催促邮件；记录 `follow_up_at` 与 `response_status`/`response_note`。

### 4.5 外链验证（Sprint 5）

- 默认每 7 天检查一次（高价值可配置更频繁）；到期的 backlinks 入队 `verify_backlink`。
- 检查：URL 安全与 robots → 低频抓取 → HTTP 状态/最终 URL → 解析链接是否包含指向 ShikakuCheck 的目标链接（支持 www/non-www、http/https、尾斜杠及已批准的 canonical 变体，避免误判）→ 记录 href、锚文本、全部 rel token → 页面 `meta robots`/`X-Robots-Tag`/`canonical` → 保存 `link_checks` 历史。
- 状态：`active`（可访问且链接存在）、`missing`（可访问且连续确认缺失）、`redirected`（原页面跳转，需人工确认）、`inaccessible`（长期不可访问/明确拒绝）、`uncertain`（403/429/超时/验证码/临时错误）。
- 403/429/超时/验证码/临时网络错误记 `uncertain`，不得直接判丢链；**连续 2 次或更多次确认不存在**才触发 `missing` 告警（可配置，默认 2）。不绕过访问限制。

### 4.6 仪表盘与报告（Sprint 4–5）

- Dashboard 数字全部来自真实数据库查询：新发现/去重数、各类别机会数、待审核/批准/拒绝、提交/反馈/已获链接、有效/失效/不确定链接、失败任务与待人工处理、API 配额与成本（来自 `external_api_usage`）。
- 每周报告：按规格 WF-06 字段生成，可导出 Markdown/CSV；不发送未经配置的邮件。

---

## 5. 数据模型

> 完整字段、约束与迁移见 Sprint 1 交付的 `docs/DATABASE.md` 与 `database/migrations/`；本节为架构概览。

### 5.1 核心表（规格书 4.2，保持一致）

| 表 | 用途 | 关键点 |
|---|---|---|
| `domains` | 域名主表 | `domain` 唯一；`registrable_domain`、`country_code`、`primary_language`、`domain_status`、首次/最近发现时间 |
| `opportunities` | 外链机会表 | `normalized_url` 唯一；`domain_id` FK；来源（`discovery_source`/`discovery_query`/`source_evidence`）；页面状态、审核状态；`hard_block_reason`；`quality_score` 0–100；`score_breakdown`、`risk_flags`；`free_status`、`exchange_status`、`automation_policy`；提交方式；审核人/时间/意见 |
| `discovery_runs` | 发现任务记录 | provider/query/language/country、起止时间、状态、found/new/duplicate 数、`error_message`、`metadata`（配额/分页） |
| `submissions` | 申请记录 | `opportunity_id`、状态（draft/ready/submitted/pending/accepted/rejected/withdrawn/closed）、方式、目标入口、联系人、主题/正文、语言、批准人/时间、执行人/时间、跟进时间、反馈状态/备注、证据 URL；强制规则：`submitted` 必有执行人+时间+证据/说明且已人工批准 |
| `backlinks` | 已发布外链 | 来源机会/申请、referring_page_url、target_url、anchor_text、`rel_values`、link_status、indexability、首次/最近验证、最近 HTTP 状态、canonical、notes |
| `link_checks` | 外链检查历史 | backlink_id、检查时间、fetch_status、HTTP 状态、final_url、link_found、实际 href/锚文本/rel、page_noindex、robots_allowed、response_hash、错误信息 |
| `blacklist_domains` / `whitelist_domains` | 黑白名单 | id、domain、reason_code、reason_note、created_by、created_at、expires_at；黑名单原因码如 PAID_LINK_REQUIRED、LINK_EXCHANGE_REQUIRED、SPAM_CONTENT、MALWARE_OR_SCAM、LINK_SELLING、AUTOMATION_PROHIBITED、IRRELEVANT_LOW_VALUE、MANUAL_BLOCK |
| `audit_logs` | 审计日志 | actor_id、action、entity_type、entity_id、`before_data`/`after_data`（脱敏）、ip_address、created_at；登录、审核、黑名单修改、批准、提交状态修改、配置变更、人工操作均记录 |
| `jobs` | 任务队列 | job_type、payload、status、priority、attempts、max_attempts、scheduled_at、locked_at、locked_by、last_error、created_at、updated_at；行锁领取避免重复执行 |

### 5.2 Sprint 1 必要的支撑表（实现认证/审计/可追溯）

| 表 | 用途 |
|---|---|
| `users` | 管理员/运营/只读用户：email 唯一（小写）、password_hash（Argon2id）、display_name、role（`admin`/`operator`/`viewer`）、is_active、failed_login_count、locked_until、last_login_at、must_change_password、created_at、updated_at |
| `user_sessions` | 服务端会话：id、user_id、token_hash（SHA-256）、csrf_secret、ip_address、user_agent、created_at、last_seen_at、expires_at、revoked_at |
| `keywords` | 关键词库：keyword、language、country_code、priority、enabled、notes、created_at、updated_at（Sprint 2 使用） |
| `discovery_run_items` | 发现明细/重复证据：run_id、opportunity_id、raw_url、normalized_url、position、is_new、raw_item JSONB（同 URL 重复发现仍保存来源证据） |
| `page_snapshots` | 页面抓取快照元数据：opportunity_id、url、final_url、http_status、fetch_status、content_hash、title、description、language、extracted JSONB（正文摘要等）、fetched_at（Sprint 3） |
| `ai_evaluations` | AI 评估记录：opportunity_id、provider、model、prompt_version、input_hash、request/response JSONB、suggestions JSONB、confidence、status、tokens/cost、created_at（Sprint 3） |
| `submission_revisions` | 申请内容版本：submission_id、version、subject、message_body、edited_by、created_at、change_note（Sprint 4） |
| `external_api_usage` | 外部 API 用量/成本：provider、operation、success、units、cost_usd、occurred_at、metadata（配额与周报） |
| `notification_logs` | 通知记录：channel、target（脱敏）、event_type、payload_summary、status、error、created_at |
| `app_settings` | 运行时可配置项（如调度开关、阈值），修改写审计日志 |

### 5.3 约束与索引（规格书 4.3）

- `domains.domain` 唯一索引；`opportunities.normalized_url` 唯一索引；黑名单域名唯一索引。
- `opportunities(domain_id, review_status, quality_score)` 组合索引。
- `submissions(opportunity_id, submission_status)` 索引；`backlinks(referring_page_url, link_status)` 索引；`link_checks(backlink_id, checked_at)` 索引；`jobs(status, scheduled_at)` 索引。
- 所有表使用 UUID 主键（`gen_random_uuid()`）、`created_at`/`updated_at`（TIMESTAMPTZ）；枚举型字段用 `TEXT + CHECK` 约束（便于 Alembic 演进），JSON 数据用 JSONB。
- 外键级联策略默认 `RESTRICT`（避免误删证据）；审计日志不随业务记录删除。

---

## 6. API 设计

统一前缀 `/api/v1`；浏览器只访问同源（Next.js 反代到 API）。

### 6.1 对外/管理 API（规格书第 10 节 + 必要的认证/管理接口）

| 方法 | 路径 | 用途 | 权限（最低） |
|---|---|---|---|
| GET | `/health` | 健康检查（存活） | 公开（仅内网/本地） |
| GET | `/health/ready` | 就绪检查（数据库可连接） | 公开（仅内网/本地） |
| POST | `/auth/login` | 登录（邮箱+密码）→ 设置 HttpOnly 会话 Cookie | 公开 |
| POST | `/auth/logout` | 退出并吊销会话 | 登录用户 |
| GET | `/auth/me` | 当前用户、角色、CSRF 令牌状态 | 登录用户 |
| POST | `/auth/change-password` | 修改密码 | 登录用户 |
| GET | `/users`、POST `/users`、PATCH `/users/{id}` | 用户管理（admin） | admin |
| GET | `/dashboard/summary` | 仪表盘摘要（真实数据库统计） | viewer |
| GET | `/opportunities`、`/opportunities/{id}` | 机会列表/详情（分页、筛选、排序） | viewer |
| POST | `/opportunities/{id}/approve` | 人工批准 | operator |
| POST | `/opportunities/{id}/reject` | 人工拒绝（原因必填） | operator |
| POST | `/opportunities/{id}/needs-research` | 要求补充调查 | operator |
| POST | `/discovery-runs`、GET `/discovery-runs` | 创建/查看发现任务 | operator/viewer |
| GET | `/submissions`、POST `/submissions` | 申请列表/创建草稿 | viewer/operator |
| PATCH | `/submissions/{id}` | 编辑草稿（保留版本） | operator |
| POST | `/submissions/{id}/approve` | 人工批准提交（校验安全闸门） | operator |
| POST | `/submissions/{id}/mark-submitted` | 人工记录已提交（执行人/时间/证据） | operator |
| POST | `/submissions/{id}/record-response` | 记录对方反馈 | operator |
| GET | `/backlinks`、POST `/backlinks` | 外链列表/人工新增 | viewer/operator |
| POST | `/backlinks/{id}/check` | 触发验证 | operator |
| GET | `/backlinks/{id}/checks` | 验证历史 | viewer |
| GET/POST/DELETE | `/blacklist`、`/whitelist` | 黑白名单管理 | operator（删除仅 admin/operator 按策略） |
| GET | `/audit-logs` | 审计日志查询 | admin（或 operator 查看受限视图） |
| GET | `/jobs`、POST `/jobs/{id}/retry` | 任务与失败重试 | admin/operator |
| GET/PUT | `/settings` | 风险/系统设置（写审计） | admin |
| GET | `/reports/weekly`、`/reports/weekly.csv` | 每周报告 | viewer |

内部接口（仅 Docker 内网 + `X-Internal-Token`）：`POST /internal/workflows/{wf-01..wf-06}/trigger`、`POST /internal/jobs`。

### 6.2 API 约定

- 所有写操作需要认证 + CSRF 校验（Cookie 会话）或内部令牌（仅 internal 路由）。
- 分页参数 `page`/`page_size`（最大 100），排序白名单；筛选参数显式定义。
- 审核、批准、驳回、提交状态变化、黑白名单、配置、用户操作必须写 `audit_logs`（含操作者、前后值摘要、IP）。
- 幂等：关键写接口支持 `Idempotency-Key` 或状态机校验（重复 approve/mark-submitted 不产生重复副作用）。
- 统一错误结构：`{ "error": { "code": "...", "message": "...", "request_id": "..." } }`；不返回堆栈、SQL 或密钥；4xx 校验失败/权限不足；5xx 记录 request_id 便于查日志。
- 所有响应不包含密码哈希、会话 token、API key。
- OpenAPI 文档仅在开发/内网环境开启（`/api/docs`），生产默认关闭或需 admin 认证。

---

## 7. 管理后台页面（Sprint 4 实现）

| 页面 | 核心内容 |
|---|---|
| 登录 | 邮箱/密码、锁定提示、修改密码 |
| Dashboard | 统计卡片、待处理事项、最近任务、成本/配额概览 |
| Opportunities | 搜索、域名/来源/语言/类别/审核状态/分数/风险筛选、排序、分页、批量查看 |
| Opportunity Detail | 证据、分项评分、AI 证据与置信度、风险标签、来源记录、审核操作按钮、关联提交/外链 |
| Submissions | 草稿/待批准/已提交/跟进中/已结束；提交安全闸门提示；记录反馈；标记已提交需填执行人/证据 |
| Backlinks | 台账、当前状态、rel/indexability、最近检查、验证历史、手动触发检查 |
| Risk & Settings | 黑名单/白名单、关键词、数据源开关（含付费开关与预算显示）、通知设置、用户管理（admin）、审计日志入口 |

---

## 8. 调度与工作流

### 8.1 调度策略

- **默认自动调度由 Worker 内置定时逻辑 + PostgreSQL 实现**（不引入 Redis）：`N8N_ENABLED=false` 时，Worker 按 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS`（默认 60 秒）检查 WF-01~06 的当前/最近槽位，并调用 `/api/v1/internal/workflows/{wf}/run-scheduled`；同一 `idempotency_key` 已有 `success/running` 记录时返回 `ALREADY_EXECUTED`。执行记录表 `workflow_executions` 保存计划时间、时区、状态、起止时间、结果摘要、错误、触发方式（scheduled/manual）与触发人。
- **默认槽位**：WF-01 每日 06:00；WF-02 每 10 分钟；WF-03 每日 09:00；WF-04 每日 09:30；WF-05 每小时整点；WF-06 每周一 08:00（均按 `APP_TIMEZONE`）。WF-05 在无 n8n 时每小时检查一次到期外链（与旧 Worker 行为一致）；n8n JSON 的 WF-05 触发时间为每周一 03:00。
- **失败与补跑**：失败写入 `workflow_executions`（`status=failed` + `error`）并生成 `workflow_failed` 站内通知；后台 `/workflows` 可查看状态/最近执行/失败原因，operator/admin 可带 CSRF 人工补跑（写审计 `workflow.manual_run`）。人工补跑使用唯一 manual 幂等键，不受定时槽位去重限制。
- n8n（启用时）通过 internal API 调起同一批业务逻辑，不重复实现；所有定时/编排接口保持业务幂等。

**工作流交付状态统一口径（P2-02）**

1. **API 业务逻辑已实现**：WF-01~06 六个内部端点（`/api/v1/internal/workflows/wf01..wf06/...`）均已实现并经 API 测试覆盖。
2. **默认自动执行**：Worker 内置调度在默认配置下自动调度 WF-01~06，不依赖 n8n。
3. **执行记录与人工补跑可用**：`workflow_executions` 落库，`/api/v1/workflows` 查询，`/workflows` 页面展示与补跑。
4. **n8n JSON 已提供但未导入/未联调**：`n8n/workflows/*.json` 仅为可导入模板，`active=false`，未在生产或本地导入验证；属于可选增强。
5. **必须启用 n8n 才定时的功能：无**；**只能人工调用的流程：无**；所有 WF-01~06 在默认配置下都有内置调度。仅人工调用/人工执行的约束保持不变：不自动注册、不自动提交外链、不自动发邮件。

### 8.2 WF-01~06 对应关系（规格书第 11 节）

| 工作流 | 触发 | 后端实际动作 |
|---|---|---|
| WF-01 每日机会发现 | 内置每日 06:00（n8n JSON 同为 06:00） | 读取启用关键词 → 调用启用数据源（RSS/种子/CSV/搜索）→ 清洗去重 → 入队评估 → 写 discovery_runs 汇总 |
| WF-02 候选页面抓取与评分 | 内置每 10 分钟（n8n JSON 同为每 10 分钟） | 入队/执行 `fetch_evaluate_opportunity`：安全校验→抓取→解析→硬性规则→（可选）AI→写回 |
| WF-03 待审核通知 | 内置每日 09:00（n8n JSON 同为 09:00） | 统计待审核 → 写站内通知（只给详情链接，不自动批准） |
| WF-04 提交跟进提醒 | 内置每日 09:30（n8n JSON 同为 09:30） | 查找超期未回复申请 → 生成站内提醒 → 不自动发送催促邮件 |
| WF-05 外链验证 | 内置每小时整点；n8n JSON 为周一 03:00 | 选取到期链接 → 入队 `verify_backlink`/check_link → 保存历史 → 连续失效/重定向/属性异常提醒 |
| WF-06 每周运营报告 | 内置周一 08:00（n8n JSON 同为周一 08:00） | 汇总发现/去重/审核/提交/反馈/链接状态/失败任务/成本，生成可读报告与站内周报通知 |

---

## 9. 安全、合规与可靠性设计

### 9.1 认证与权限

- 密码哈希：Argon2id（`argon2-cffi`），不存储明文/可逆加密。
- 会话：登录成功后生成 32 字节随机不透明 token，DB 存 SHA-256 哈希；Cookie `HttpOnly`、`SameSite=Lax`、生产 `Secure`；有效期 12 小时、空闲 60 分钟过期；退出吊销；修改密码/禁用用户吊销全部会话。
- 登录防爆破：连续失败 5 次锁定 15 分钟（可配置），失败/锁定写审计；响应不泄露邮箱是否存在。
- 角色：`admin`（用户/设置/全部）、`operator`（审核、提交记录、黑白名单、触发任务、编辑申请）、`viewer`（只读）。RBAC 在 API 依赖层强制执行，前端隐藏按钮仅作辅助。
- CSRF：所有 Cookie 认证的写请求要求 `X-CSRF-Token` 与 Cookie/会话绑定值一致；`SameSite=Lax` 作为额外层。
- 初始管理员通过 CLI 创建（密码交互输入并哈希存储），不把初始密码写进 `.env` 或日志；首次登录强制改密。
- 公开注册关闭；仅 admin 可创建/禁用用户。

### 9.2 外部访问安全（抓取/SSRF）

- 统一 URL 安全模块（API 与 Worker 共用）：只允许 `http`/`https`；解析后检查全部 IP（IPv4/IPv6）拒绝 loopback/private/link-local/CGNAT/metadata/组播/保留；禁止带用户信息的 URL；预检后将连接固定到已校验 IP 并保留 Host/SNI；重定向逐跳校验并重新固定（≤3 跳）；限制响应体（2MB）与超时；禁止 file/gopher 等协议；公共抓取/验证/分析客户端禁用环境/系统代理（`trust_env=False`），避免代理路径丢弃 `sni_hostname` 导致证书按 IP 校验失败。
- 抓取只读取公开页面；不提交表单、不登录、不执行第三方账号操作；不下载/执行附件；不存储不必要的个人数据。
- 遵守 robots.txt 与站点条款；遇 403/429/验证码停止，不绕过；限速（单域 5 秒、日内上限、全局小时上限）。
- 浏览器渲染默认禁用；如未来启用，只用于读取公开页面，不执行自动提交。

### 9.3 密钥与配置

- 所有密钥只在服务器 `.env`（权限 600）或本机 `.env`；不进 Git、不进镜像、不进日志、不进 API 响应。
- `.env.example` 只有占位符；启动时若检测到占位值/空密钥直接失败（fail-fast）并提示。
- 访问外部 API 的 Key 按用途分离（DeepSeek AI、搜索）；日志对 Authorization 头脱敏。
- 错误上报/审计不记录密码、Cookie、CSRF、API Key、完整 Authorization。

### 9.4 审计与可追溯

- 登录（成功/失败/锁定）、登出；用户创建/修改/禁用；机会审核动作；申请草稿版本；提交批准/记录已提交/反馈；黑白名单增删；设置变更；任务重试；导出/报告生成；均写 `audit_logs`。
- 记录 `actor_id`、`action`、`entity_type`、`entity_id`、前后数据摘要（脱敏）、`ip_address`、`created_at`；审计日志只增不改（应用层禁止更新/删除）。
- 数据保留与清理策略在 Sprint 1 `SECURITY.md` 中明确（审计日志保留 ≥1 年；运行日志轮转）。

### 9.5 合规设计

- 不自动注册、不自动提交、不自动群发邮件/评论；所有对外联系/提交由人工执行并留证。
- 申请文案只使用已验证的 ShikakuCheck 信息；AI 生成内容必须人工审核后才可使用。
- 尊重第三方站点规则；数据来源留痕（发现来源、抓取时间、页面快照 hash、AI 输出与证据链接）。
- 不收集/存储与业务无关的个人敏感信息；联系人字段仅存公开渠道获取的业务联系信息。

### 9.6 可靠性

- 所有容器配置 `restart: unless-stopped` 与 healthcheck；`api`/`worker` 启动时等待数据库可用（依赖 healthcheck + 重试）；数据库迁移在部署脚本中显式执行，不在容器启动时隐式自动迁移（避免多副本/反复迁移风险；Sprint 1 文档明确流程）。
- `jobs` 表使用事务 + 行锁领取；Worker 崩溃后锁超时（`locked_at` 阈值）可被重新领取；任务幂等。
- 外部调用失败分类处理：网络超时/5xx 可重试；403/429/验证码/robots 拒绝不重试并标记；错误保存摘要，不保存密钥。
- 备份与恢复演练（Sprint 6）；部署与回滚脚本（Sprint 6）先停自身服务、保留数据卷、不使用 `docker compose down -v`。

---

## 10. 部署架构（Sprint 6 执行，需用户逐项确认）

### 10.1 服务器目录（生产）

```text
/opt/backlinkpilot/
├── docker-compose.yml
├── .env                      # 600 权限、不入库
├── .env.example
├── apps/web/  apps/api/  workers/backlink_worker/  n8n/workflows/
├── database/
├── scripts/{backup.sh,restore.sh,healthcheck.sh,deploy.sh}
├── data/{exports,backups}
└── docs/
```

### 10.2 网络与端口

- Compose 项目：`backlinkpilot`；独立网络：`backlinkpilot_net`（应用互通，可出网）与 `backlinkpilot_data`（仅数据库相关服务；`internal: true` 可选，需确认 `api`/`worker` 同时接入两网）。
- 宿主端口映射（全部绑 `127.0.0.1`；均已在 Sprint 0 验证空闲）：
  - `127.0.0.1:8100 → web:8100`（Caddy 也可通过 Docker 网络访问，宿主端口仅用于本机排障）；
  - `127.0.0.1:8101 → api:8101`（仅本机调试/健康检查；生产可仅网络内访问）；
  - `127.0.0.1:8102 → n8n:5678`（仅启用 n8n 时；默认关闭）；
  - `postgres:5432` 不发布宿主端口。
- Caddy 集成（Sprint 6，需用户确认）：仅 `web` 容器加入既有 `deploy_default` 网络并设置唯一别名 `backlinkpilot-web`（避免与现有 `web` 服务重名）；在 `/opt/jpqm/deploy/caddy/Caddyfile` 增加 `backlink.shikakucheck.com { reverse_proxy backlinkpilot-web:8100 }`（先备份原文件、展示 diff、经确认后仅 reload Caddy）。现有站点块不动。
- 如 Caddyfile 会被 jpqm 部署覆盖，则需将站点块加到其维护来源，或在 Sprint 6 与用户确认更稳妥的方案；不擅自修改现有项目仓库。

### 10.3 资源限额与健康检查（初始建议，Sprint 6 前复核）

| 服务 | 内存限额 | CPU 限额 | healthcheck | 日志 |
|---|---|---|---|---|
| postgres | 256m | 0.5 | `pg_isready -U backlinkpilot -d backlinkpilot` | json-file 10m×3 |
| api | 256m | 0.5 | HTTP GET `/api/v1/health` | 同上 |
| worker | 256m | 0.5 | 进程/心跳检查（jobs 心跳/健康标记） | 同上 |
| web | 256m | 0.5 | HTTP GET `/login` 或 `/api/health` | 同上 |
| n8n（可选） | 384m | 0.5 | HTTP `/healthz` | 同上 |

- 容器非 root 运行（基础镜像支持时；postgres/n8n 按官方镜像约定）；`security_opt: no-new-privileges:true`；不挂载宿主 docker socket。
- `memswap_limit` 与内存限额一致，避免容器依赖 swap 导致宿主异常（Sprint 6 验证）。
- 不修改现有生产容器的资源参数、日志配置或启动方式。

### 10.4 部署与回滚

部署（`scripts/deploy.sh`，Sprint 6）：检查 `.env` 完整性 → 检查端口 → 备份配置与数据库（如已有数据）→ 拉取/构建固定版本镜像 → 执行 Alembic 迁移 → 启动/更新本 Compose 项目 → 等待 healthcheck → 验证 API health、登录页、n8n（若启用）→ 输出部署报告。

回滚：仅停止/回退 BacklinkPilot 自身服务与镜像；数据库迁移回滚使用 Alembic downgrade（已测试）或从部署前备份恢复；不删除备份；不触碰 ShikakuCheck 的容器、卷、数据库或 Caddy 其他站点；记录原因与时间。

---

## 11. 仓库结构（目标，Sprint 1 逐步填充）

```text
apps/
  api/                 FastAPI 应用、Alembic、测试
  web/                 Next.js 管理后台、测试
workers/
  backlink_worker/     Worker（任务循环、抓取、评估、验证；Sprint 1 仅骨架与健康）
n8n/workflows/         WF-01~06 导出 JSON（Sprint 5）
database/
  migrations/          Alembic 迁移
  seeds/               种子（管理员不在种子中；关键词/初始配置在 Sprint 2）
  schema/              schema 说明/导出
scripts/
  preflight/           只读预检脚本
  （Sprint 6 增加 backup/restore/healthcheck/deploy）
docs/                  ARCHITECTURE/DATABASE/SECURITY/OPERATIONS/ACCEPTANCE 等
data/{exports,backups} 运行数据（Git 忽略）
```

---

## 12. 非目标与延后事项

- 不引入 Redis/Celery/RQ（V1.0）；表队列足够，后续按量评估。
- 生产默认不启用 Playwright；按需评估。
- n8n 默认关闭，按内存与用户决定启用。
- 不实现邮件自动发送、不实现任何自动提交/注册；将来若要启用 API 自动提交，必须管理员针对具体 Provider 显式启用、记录授权依据并通过单独验收，默认关闭。
- 不做多租户、不做对外 SaaS 服务。

---

## 13. 待确认架构事项（与预检报告 D1–D9 对应）

1. 核心 4 服务 + 严格限额；n8n 延后/可选（D1、D9）；
2. 子域名 `backlink.shikakucheck.com` + Cloudflare DNS only + 现有 Caddy（D2）；
3. 搜索 API 选择与预算上限（D3）；AI 模型与预算（D4）；
4. 通知邮箱/渠道（D5）；
5. 第一轮是否只做日本市场（D6）；
6. 私有远端仓库（D7）；
7. Sprint 1 本地开发授权与本地 Docker Desktop 修复（D8）。
