# BacklinkPilot V1.0
## ShikakuCheck 自动化外链运营系统：正式开发规格与 DeepSeek Harness 执行任务

- 文档版本：V1.0.0
- 制定日期：2026-12-15
- 项目归属：ShikakuCheck（https://shikakucheck.com/）
- 部署方式：复用现有阿里云服务器，独立 Docker 部署
- 自动化模式：混合模式；自动发现、清洗、评估和验证，申请提交须人工确认
- 开发执行工具：DeepSeek Harness
- 文档用途：作为开发主规格、任务拆分、验收依据和部署交接依据

---

# 0. 执行摘要

BacklinkPilot 是一套独立于 ShikakuCheck 网站运行的外链机会管理系统。它不是群发软件，也不以外链数量为唯一目标。

V1.0 要形成以下闭环：

1. 按关键词和已批准的数据源发现候选网站及具体资源页面。
2. 清洗 URL、规范化域名、去重并保存来源证据。
3. 获取页面公开信息，识别主题相关性、网站质量、免费条件、互链要求和风险信号。
4. 根据硬性排除规则及评分模型，将机会分为拒绝、待审核、可申请。
5. 为人工批准的机会生成平台适配的申请资料或邮件草稿。
6. 由运营人员在目标平台规则允许的前提下人工确认并执行提交；V1.0 不进行无人值守的批量表单提交、账号注册、评论或私信。
7. 记录提交过程和对方反馈。
8. 定时验证已发布链接，记录 HTTP 状态、目标 URL、锚文本、rel 属性、robots 指令和页面变化。
9. 提供管理后台、日志、异常提醒和运营报表。

## 0.1 不可突破的业务约束

- 只接受无需付费即可获得的链接；任何投稿费、收录费、会员费、赞助费、付费升级均视为付费机会并排除。
- 不接受互链、交换链接、三方链接交换或以添加对方链接为条件的合作。
- 不向垃圾站、诈骗站、恶意软件站、博彩色情站、外链出售站或批量低质量目录提交。
- 不伪造身份、评价、机构关系、用户数量、产品功能或编辑推荐。
- 不绕过验证码、登录限制、访问控制、反爬机制或网站明确禁止的自动化限制。
- 不自动创建账号、不自动发布论坛评论、不自动群发邮件。
- 任何外部提交动作都必须由人工确认；即使未来增加 API 自动提交，也必须逐个平台记录授权依据并单独启用。
- 不把 DA/DR 等第三方指标当作网站质量的唯一依据，也不承诺任何链接可以提升排名。
- nofollow、ugc、sponsored、noindex 等属性必须准确记录，不得为了追求 dofollow 而操纵网站编辑决定。

## 0.2 V1.0 成功标准

V1.0 的成功标准是“数据可信、流程可追踪、风险可控”，不是短期获取某个数量的外链。

建议验收目标：
- 所有候选记录均可追溯发现来源和发现时间。
- 规范化 URL 和域名去重逻辑通过测试。
- 所有候选机会均经过硬性规则检查及评分；无法判断的项目进入人工审核。
- 未经人工批准的机会不能进入提交状态。
- 系统不会自动执行账号注册、表单最终提交、论坛发帖或邮件发送。
- 所有提交记录均可关联到机会、提交方式、执行人、时间和证据。
- 已发布链接可以重复验证并保留历史快照。
- 失败任务可重试，重试不会产生重复申请记录。
- 系统有备份、恢复、权限和日志方案。

---

# 1. 产品范围与边界

## 1.1 V1.0 包含

| 模块 | V1.0 能力 |
|---|---|
| 机会发现 | 关键词库、搜索 API 适配器、RSS/种子源导入、CSV 导入 |
| URL 清洗 | URL 规范化、域名提取、重复识别、来源归档 |
| 页面抓取 | 对公开页面进行低频、限速、合规抓取 |
| 网站评估 | 规则检查、AI 分类与摘要、质量评分、风险标记 |
| 审核队列 | 人工通过、拒绝、要求补充调查、黑白名单 |
| 申请准备 | 日文/英文介绍文案、表单字段建议、邮件草稿 |
| 提交管理 | 人工记录提交、提交证据、跟进日期和反馈 |
| 链接验证 | 页面可访问性、链接存在性、href、rel、robots、重定向 |
| 仪表盘 | 机会、审核、提交、已发布、失效、来源质量统计 |
| 系统管理 | 用户权限、任务日志、失败重试、备份与配置 |

## 1.2 V1.0 不包含

- 不自动注册第三方网站账号。
- 不自动绕过验证码或反机器人验证。
- 不自动批量填写并提交第三方表单。
- 不自动发论坛帖、评论、问答、社交媒体私信。
- 不自动发送冷邮件。
- 不购买外链数据包或付费目录服务。
- 不自动向第三方网站提出互链请求。
- 不承诺自动获取 Google/Bing 的完整外链数据库。
- 不把 Google Search Console 的链接报告当成可直接调用的 API 数据源。
- 不直接修改 ShikakuCheck 生产站点代码、页面或内容。

## 1.3 市场和语言优先级

- 第一优先级：日本（ja-JP）。
- 第二优先级：英语市场（en）。
- 其他国家和语言：V1.0 仅允许人工导入，不作为自动发现重点。

主题优先级：
1. 日本资格考试、国家资格、民间资格信息。
2. 职业发展、就业、职业选择。
3. 教育资源、学习资源、考试信息。
4. 日本个人博客和独立媒体。
5. 有实际受众的产品目录、开发者社区。
6. 大学、协会和公共机构资源页面。

必须忠实描述 ShikakuCheck 当前功能：资格考试信息整理、资格信息查询和相关信息展示。不得宣传题库、在线学习、模拟考试、培训课程等当前不存在的功能。

---

# 2. 总体技术架构

## 2.1 推荐架构

采用“一个应用后端 + 一个任务 Worker + PostgreSQL + n8n + 管理前端”的独立 Docker 应用。

```text
管理员浏览器
     |
     | HTTPS
     v
现有宝塔 Nginx / 反向代理
     |
     v
BacklinkPilot Web（Next.js）
     |
     v
BacklinkPilot API（FastAPI）
     |
     +--------------------+
     |                    |
     v                    v
PostgreSQL            n8n 工作流
     ^                    |
     |                    v
     +--------------- Worker（Python）
                          |
             +------------+-------------+
             |            |             |
          搜索 API      公开网页      AI API
             |            |             |
             +------------+-------------+
                          |
                     结果写入数据库
```

建议服务：
- `web`：Next.js 管理后台。
- `api`：FastAPI，提供业务 API、认证、权限、审核和数据查询。
- `worker`：Python 后台任务，执行发现、抓取、评估、验证。
- `postgres`：主数据库。
- `n8n`：定时调度和工作流编排。
- `backup`：定时数据库备份任务，可先用宿主机 cron 或独立容器实现。

V1.0 不强制引入 Redis。任务队列先使用 PostgreSQL 中的 `jobs` 表，减少部署复杂度。只有在任务量和并发确实增加后，才评估 Redis/Celery/RQ。

## 2.2 为什么不把 n8n 当作全部后端

n8n 负责定时调度、流程编排、失败分支和通知；复杂业务逻辑、URL 规范化、评分、页面解析、链接验证、权限校验仍由 Python API/Worker 实现。

这样可避免把大量代码塞进 n8n Function 节点，也便于测试、版本控制和维护。

## 2.3 部署隔离原则

- BacklinkPilot 使用独立目录、独立 Docker Compose 项目、独立数据库和独立环境变量。
- 不与 ShikakuCheck 的生产数据库共用。
- 不修改现有 ShikakuCheck 容器、网站配置或部署流程。
- Docker 服务端口默认只绑定 `127.0.0.1`，由现有宝塔 Nginx 反向代理访问。
- PostgreSQL 不向公网暴露。
- n8n 管理入口必须经过 HTTPS 和身份认证；不允许裸露在公网。
- 生产密钥只存放在服务器 `.env` 或密钥管理设施，不提交 Git。
- Docker 容器使用非 root 用户运行（基础镜像和依赖允许时）。
- 配置 CPU、内存和并发上限，避免影响现有网站。

## 2.4 目录结构

```text
/opt/backlinkpilot/
├── docker-compose.yml
├── .env.example
├── .env                    # 服务器私有，不提交 Git
├── README.md
├── RUNBOOK.md
├── CHANGELOG.md
├── apps/
│   ├── web/                # Next.js 管理后台
│   └── api/                # FastAPI
├── workers/
│   └── backlink_worker/    # 采集、评分、验证任务
├── n8n/
│   ├── workflows/          # 工作流导出 JSON
│   └── README.md
├── database/
│   ├── migrations/
│   ├── seeds/
│   └── schema/
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   ├── SECURITY.md
│   ├── OPERATIONS.md
│   └── ACCEPTANCE.md
├── scripts/
│   ├── backup.sh
│   ├── restore.sh
│   ├── healthcheck.sh
│   └── deploy.sh
└── data/
    ├── exports/
    └── backups/
```

开发时可使用仓库根目录作为项目根路径；生产部署目录以实际服务器环境为准，不得假定现有服务器目录。

---

# 3. 技术栈与依赖选择

| 层 | 技术 | 说明 |
|---|---|---|
| 前端 | Next.js + TypeScript | 管理后台 |
| UI | 简洁组件库（由开发 Agent 选择并固定版本） | 表格、筛选、表单、状态标签 |
| 后端 | Python FastAPI | REST API、业务规则、认证 |
| Worker | Python | 异步任务、网页解析、验证 |
| 数据库 | PostgreSQL | 业务数据和任务队列 |
| ORM / Migration | SQLAlchemy + Alembic | 数据模型和迁移 |
| 工作流 | n8n 自托管 | 定时任务和流程调度 |
| 页面解析 | httpx + BeautifulSoup / selectolax | 优先静态 HTML |
| 浏览器渲染 | Playwright | 仅用于必要的公开页面渲染；不执行自动提交 |
| AI | DeepSeek API 适配器 | 分类、摘要、风险辅助判断、文案草稿 |
| 测试 | pytest、Playwright Test | API、业务逻辑、端到端测试 |
| 容器 | Docker Compose | 部署和服务隔离 |
| 反向代理 | 现有宝塔 Nginx | HTTPS 和路由转发 |

所有依赖必须固定版本或使用 lockfile。不得在生产环境使用浮动的 `latest` 镜像标签。

---

# 4. 数据库设计

## 4.1 设计原则

1. 机会（opportunity）、提交（submission）、已发布链接（backlink）是不同实体，必须分表。
2. 一个域名可以有多个候选页面；不能只按域名去重后丢弃页面级机会。
3. 所有 AI 评分必须保存模型、提示词版本、输入摘要、评分理由和时间，便于复核。
4. 人工审核必须保存审核人、审核动作、审核理由和时间。
5. 所有提交与验证结果必须保留历史记录，不允许只覆盖最新状态。
6. 黑名单优先于评分；命中硬性排除条件不得因总分高而放行。
7. 对不确定的信息使用 `unknown`，不得把未知当成免费、允许自动化或安全。
8. 所有时间统一存储为 UTC，前端按用户时区显示。
9. 数据库迁移必须可回滚或提供明确恢复方案。

## 4.2 核心表

### A. `domains` — 域名主表

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| domain | VARCHAR(253) UNIQUE | 标准化主机名 |
| registrable_domain | VARCHAR(253) | 可注册主域 |
| country_code | CHAR(2) NULL | 国家 |
| primary_language | VARCHAR(10) NULL | 主要语言 |
| domain_status | VARCHAR(30) | active / blocked / unknown |
| first_seen_at | TIMESTAMPTZ | 首次发现 |
| last_seen_at | TIMESTAMPTZ | 最近发现 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

### B. `opportunities` — 外链机会表

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| domain_id | UUID FK | 对应域名 |
| source_url | TEXT | 候选资源页面 URL |
| normalized_url | TEXT UNIQUE | 规范化 URL |
| page_title | TEXT NULL | 页面标题 |
| page_description | TEXT NULL | 页面描述 |
| language | VARCHAR(10) NULL | 页面语言 |
| category | VARCHAR(50) NULL | 教育、资格、职业等 |
| opportunity_type | VARCHAR(50) | directory / resource_page / editorial / community / product_listing / other |
| discovery_source | VARCHAR(50) | search_api / rss / seed / csv / competitor_research |
| discovery_query | TEXT NULL | 发现关键词 |
| source_evidence | JSONB | 来源、摘要、发现证据 |
| page_status | VARCHAR(30) | new / fetched / inaccessible / blocked |
| review_status | VARCHAR(30) | pending / approved / rejected / needs_review |
| hard_block_reason | TEXT NULL | 硬性拒绝原因 |
| quality_score | SMALLINT NULL | 0–100 |
| score_breakdown | JSONB NULL | 分项评分 |
| risk_flags | JSONB | 风险标签 |
| free_status | VARCHAR(20) | free / paid / unknown |
| exchange_status | VARCHAR(20) | no_exchange / exchange_required / unknown |
| automation_policy | VARCHAR(20) | allowed / prohibited / unknown / manual_only |
| submission_method | VARCHAR(30) NULL | api / form / email / editorial / manual |
| reviewer_id | UUID NULL | 审核用户 |
| reviewed_at | TIMESTAMPTZ NULL | 审核时间 |
| review_note | TEXT NULL | 审核意见 |
| discovered_at | TIMESTAMPTZ | 发现时间 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

### C. `discovery_runs` — 发现任务记录

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| provider | VARCHAR(50) | 搜索 API / RSS / seed |
| query | TEXT NULL | 查询词 |
| language | VARCHAR(10) | 语言 |
| country_code | CHAR(2) NULL | 国家 |
| started_at | TIMESTAMPTZ | 开始时间 |
| finished_at | TIMESTAMPTZ NULL | 结束时间 |
| status | VARCHAR(20) | queued / running / success / failed |
| found_count | INTEGER | 发现数量 |
| new_count | INTEGER | 新增数量 |
| duplicate_count | INTEGER | 重复数量 |
| error_message | TEXT NULL | 错误信息 |
| metadata | JSONB | API 配额、分页等 |

### D. `submissions` — 申请记录

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| opportunity_id | UUID FK | 机会 |
| submission_status | VARCHAR(30) | draft / ready / submitted / pending / accepted / rejected / withdrawn / closed |
| submission_method | VARCHAR(30) | api / form_manual / email_manual / editorial_manual |
| target_submission_url | TEXT NULL | 官方提交入口 |
| contact_name | TEXT NULL | 联系人 |
| contact_email | TEXT NULL | 公开联系邮箱 |
| subject | TEXT NULL | 邮件主题 |
| message_body | TEXT NULL | 申请内容 |
| language | VARCHAR(10) | ja / en |
| approved_by | UUID NULL | 提交批准人 |
| approved_at | TIMESTAMPTZ NULL | 批准时间 |
| submitted_by | UUID NULL | 实际执行人 |
| submitted_at | TIMESTAMPTZ NULL | 提交时间 |
| follow_up_at | TIMESTAMPTZ NULL | 跟进时间 |
| response_status | VARCHAR(30) | none / replied / accepted / rejected / needs_info |
| response_note | TEXT NULL | 对方反馈 |
| evidence_urls | JSONB | 截图或证据位置 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

重要约束：`submitted` 状态必须具有 `submitted_by`、`submitted_at` 和提交证据或人工填写的执行说明。未经人工批准不得进入 `submitted`。

### E. `backlinks` — 已发布外链

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| opportunity_id | UUID FK | 来源机会 |
| submission_id | UUID FK NULL | 对应申请 |
| referring_page_url | TEXT | 外链所在页面 |
| target_url | TEXT | 指向 ShikakuCheck 的 URL |
| anchor_text | TEXT NULL | 锚文本 |
| rel_values | TEXT[] | nofollow / ugc / sponsored 等 |
| link_status | VARCHAR(30) | active / missing / redirected / inaccessible / uncertain |
| indexability | VARCHAR(30) | indexable / noindex / blocked / unknown |
| first_verified_at | TIMESTAMPTZ NULL | 首次验证成功 |
| last_checked_at | TIMESTAMPTZ NULL | 最近检查 |
| last_http_status | INTEGER NULL | HTTP 状态 |
| canonical_url | TEXT NULL | 页面 canonical |
| notes | TEXT NULL | 备注 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

### F. `link_checks` — 外链检查历史

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | 主键 |
| backlink_id | UUID FK | 外链 |
| checked_at | TIMESTAMPTZ | 检查时间 |
| fetch_status | VARCHAR(30) | success / timeout / blocked / error |
| http_status | INTEGER NULL | HTTP 状态码 |
| final_url | TEXT NULL | 最终 URL |
| link_found | BOOLEAN | 是否找到目标链接 |
| actual_href | TEXT NULL | 实际 href |
| anchor_text | TEXT NULL | 锚文本 |
| rel_values | TEXT[] | rel 属性 |
| page_noindex | BOOLEAN NULL | 页面是否 noindex |
| robots_allowed | BOOLEAN NULL | robots 是否允许抓取（仅记录可判断结果） |
| response_hash | VARCHAR(128) NULL | 页面摘要 hash |
| error_message | TEXT NULL | 错误信息 |

### G. `blacklist_domains` / `whitelist_domains`

字段：`id`、`domain`、`reason_code`、`reason_note`、`created_by`、`created_at`、`expires_at`。

黑名单原因示例：
- `PAID_LINK_REQUIRED`
- `LINK_EXCHANGE_REQUIRED`
- `SPAM_CONTENT`
- `MALWARE_OR_SCAM`
- `LINK_SELLING`
- `AUTOMATION_PROHIBITED`
- `IRRELEVANT_LOW_VALUE`
- `MANUAL_BLOCK`

白名单只是提高审核优先级，不得绕过付费、互链、恶意内容和自动化禁止等硬性规则。

### H. `audit_logs` — 审计日志

记录登录、审核、黑名单修改、批准、提交状态修改、配置变更和人工操作。字段至少包含：`id`、`actor_id`、`action`、`entity_type`、`entity_id`、`before_data`、`after_data`、`ip_address`、`created_at`。

### I. `jobs` — 任务队列表

字段至少包含：`id`、`job_type`、`payload`、`status`、`priority`、`attempts`、`max_attempts`、`scheduled_at`、`locked_at`、`locked_by`、`last_error`、`created_at`、`updated_at`。

通过数据库事务和行锁领取任务，避免多个 Worker 重复执行同一任务。

## 4.3 数据库索引与约束

必须建立：
- `domains.domain` 唯一索引。
- `opportunities.normalized_url` 唯一索引。
- `opportunities.domain_id`、`review_status`、`quality_score` 组合索引。
- `submissions.opportunity_id`、`submission_status` 索引。
- `backlinks.referring_page_url`、`link_status` 索引。
- `link_checks.backlink_id + checked_at` 索引。
- `jobs.status + scheduled_at` 索引。
- 黑名单域名唯一索引。

URL 唯一性冲突时，不得静默丢弃：应将新的发现来源写入关联证据或发现记录。

## 4.4 URL 规范化规则

- 仅接受 `http` 和 `https`。
- 主机名转小写，移除默认端口。
- 移除 fragment。
- 对已知跟踪参数（如 `utm_*`、`gclid`、`fbclid`）可在规范化副本中移除，但原始 URL 必须保留。
- 不可随意删除可能影响页面内容的业务参数。
- 保留原始 URL、最终跳转 URL 和规范化 URL 三个字段或等价证据。
- 处理国际化域名（IDN）时使用标准化 ASCII 表示，同时保留展示形式。
- 必须防范 SSRF：禁止访问 localhost、私有 IP、链路本地地址、云 metadata 地址和非 HTTP(S) 协议；DNS 解析后再次检查目标 IP，防止 DNS rebinding。

---

# 5. 外链发现模块

## 5.1 数据源适配器

采用 Provider Adapter 模式，避免绑定单一搜索服务。

接口建议：

```python
class DiscoveryProvider:
    name: str

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        ...
```

V1.0 至少支持：
- Search API Adapter：接入经授权的搜索 API；供应商和 API Key 通过环境变量配置。
- RSS Adapter：读取公开 RSS/Atom。
- Seed URL Adapter：从人工维护的种子清单发现相关页面。
- CSV Import Adapter：导入人工研究或其他工具导出的候选 URL。
- Competitor Referring Domain Adapter：仅在合法授权且有可用数据源时启用，作为可选项。

不得直接大规模抓取 Google/Bing 搜索结果 HTML 页面来替代搜索 API。

## 5.2 初始关键词库

日语：
- 資格情報 サイト リンク集
- 資格試験 おすすめサイト
- 資格取得 役立つサイト
- 教育関連 リンク集
- 就職 資格情報 サイト
- 資格試験 情報サイト
- キャリア 資格 情報
- 資格 リソース
- 資格試験 参考サイト

英语：
- professional certification resources
- career qualification resources
- education resource directory
- certification exam information
- career development resources
- useful certification websites

排除/识别词（用于标记，不作为申请目标）：
- 相互リンク
- リンク交換
- 有料掲載
- 掲載料金
- sponsored listing
- paid submission
- reciprocal link
- link exchange
- buy backlinks

关键词应可在后台增删、启停、配置语言、国家、分类和运行频率。

## 5.3 采集频率和限速

初始建议：
- 每天 1 次关键词发现任务。
- 每个 Provider 并发数默认 1–2。
- 同一主机抓取间隔默认至少 5 秒，配置可更保守。
- 设置每域名每日请求上限。
- 设置总请求数、超时和响应体大小限制。
- 遵守 robots.txt、网站条款和明确的访问限制；robots.txt 不是访问授权，也不替代网站条款。
- 对 429、403、验证码、访问拒绝和明确禁止自动化的页面停止自动抓取或转人工，不尝试规避。
- 设置 User-Agent，清楚标识工具和可联系信息（如部署者提供了真实联系方式）。

---

# 6. 质量评分与硬性风控

## 6.1 评分模型（100 分）

| 维度 | 权重 | 判断依据 |
|---|---:|---|
| 主题相关性 | 25 | 资格、教育、职业、就业主题关联 |
| 内容质量 | 20 | 原创性、信息完整度、页面可读性 |
| 网站真实性 | 15 | 有实际编辑内容、组织信息或真实作者 |
| 页面/技术质量 | 15 | 正常访问、结构清楚、非薄内容 |
| 外链环境 | 15 | 外链密度、垃圾内容、明显出售链接迹象 |
| 提交价值 | 10 | 真实受众、资源页适配、免费且规则清晰 |

AI 只能给出建议评分和证据摘要；关键字段（是否收费、是否互链、是否允许自动化）必须记录证据与置信度，低置信度进入人工审核。

## 6.2 硬性拒绝规则

命中任意一项即 `review_status=rejected`，并写入 `hard_block_reason`：
- 明确要求付费、赞助或购买会员才能获得链接。
- 明确要求 reciprocal link、交换链接或其他形式的链接回报。
- 主要业务是出售链接、操纵排名或批量外链。
- 明显诈骗、恶意软件、博彩、色情垃圾内容或其他高风险内容。
- 页面纯粹由低质量自动生成链接列表构成，且无实际用户价值。
- 明确禁止自动化访问且该机会只能通过被禁止的自动化方式完成。
- 目标页面或域名在运营方黑名单中。

“不确定是否免费”“不确定是否互链”“不确定是否允许自动化”不能直接判为合格，必须 `needs_review`。

## 6.3 AI 评估输出结构

```json
{
  "relevance_score": 21,
  "content_quality_score": 16,
  "site_legitimacy_score": 12,
  "technical_quality_score": 11,
  "link_environment_score": 12,
  "submission_value_score": 8,
  "total_score": 80,
  "free_status": "unknown",
  "exchange_status": "unknown",
  "automation_policy": "unknown",
  "risk_flags": ["EDITORIAL_POLICY_NOT_FOUND"],
  "hard_block": false,
  "decision": "needs_review",
  "evidence": [
    {
      "claim": "页面主要介绍日本资格考试相关资源",
      "source_url": "https://example.jp/resources",
      "confidence": 0.91
    }
  ],
  "reasoning_summary": "主题相关性较高，但尚未找到明确的免费收录政策。"
}
```

必须校验 AI 返回 JSON 的 schema。模型输出不得直接触发提交、批准或删除操作。

## 6.4 评分决策

- 85–100：高优先级待人工批准。
- 70–84：普通待人工批准。
- 50–69：补充调查。
- 0–49：建议拒绝。
- 任意硬性风险：直接拒绝，不受总分影响。

---

# 7. 人工审核和提交管理

## 7.1 人工审核流程

后台审核页面必须展示：
- 候选页面和域名。
- 页面标题、摘要、语言、类别。
- 发现关键词及来源。
- 质量总分和分项分数。
- AI 评估证据及置信度。
- 免费状态、互链状态、自动化政策。
- 风险标签和历史记录。
- 建议的提交方式。
- 目标平台投稿/联系入口（若已验证）。

审核操作：
- `Approve`：批准进入申请准备。
- `Reject`：拒绝并填写原因。
- `Needs Research`：要求补充调查。
- `Block Domain`：将域名加入黑名单。
- `Whitelist Domain`：加入白名单，但仍受硬性规则约束。

## 7.2 提交安全闸门

任何机会必须满足以下条件才能进入 `ready`：
1. 人工审核已批准。
2. 未命中黑名单和硬性拒绝规则。
3. 免费状态明确为 `free`。
4. 互链状态明确为 `no_exchange`。
5. 申请方式和目标入口已核验。
6. 申请内容由运营人员审核。
7. 操作人再次确认目标网站规则。

V1.0 中，即使有 API，也默认采用人工确认后执行。只有在管理员针对具体 Provider 显式启用 API 自动提交、记录授权依据并通过单独验收后，才可自动调用。默认配置必须关闭。

## 7.3 申请资料模板

网站名称：ShikakuCheck
网站地址：https://shikakucheck.com/
语言：Japanese
类别：Qualification / Education Information
功能描述必须准确反映当前产品。

日文简介建议：

> ShikakuCheckは、日本の資格試験に関する情報を分かりやすく整理した情報サイトです。資格の概要、受験資格、試験日程、受験料など、資格取得を検討する際に役立つ情報を確認できます。自分に合った資格を探すための情報収集にご活用ください。

要求：
- 文案长度按目标平台限制自动调整。
- 只允许使用已核实的网站信息。
- 不自动填入未经确认的联系信息。
- 不虚构作者身份、组织资质、合作关系、用户评价或流量数据。
- 每次生成保存模板版本、模型版本和最终人工修改稿。

## 7.4 邮件申请

V1.0 只生成邮件草稿，不自动发送。后台提供复制按钮和状态记录。后续如接入邮箱服务，也必须采用逐封人工确认，不允许批量群发。

---

# 8. 外链验证模块

## 8.1 检查流程

```text
定时选取待检查 backlinks
       |
       v
检查 URL 安全性与 robots 规则
       |
       v
请求公开页面（低频、限速）
       |
       v
判断 HTTP 状态和最终 URL
       |
       v
解析 HTML 中的链接
       |
       +--> 找到目标链接？
       |       |
       |       +--> 是：记录 href、anchor、rel
       |       |
       |       +--> 否：标记 missing 或 uncertain
       |
       v
检查 meta robots / X-Robots-Tag / canonical
       |
       v
保存 link_checks 历史记录
       |
       v
更新 backlinks 当前状态并触发异常通知
```

## 8.2 检查规则

- 默认每周检查一次；高价值链接可配置更频繁。
- 目标链接匹配应支持 www/non-www、http/https、尾斜杠及已批准的 canonical 变体，但不得把无关 URL 误判为匹配。
- 记录 `rel` 的所有 token：nofollow、ugc、sponsored 等。
- 记录页面级 `noindex` 和响应头 `X-Robots-Tag`。
- 检查 canonical，但不能仅凭 canonical 就断言搜索引擎已索引。
- 403、429、超时、验证码和临时网络错误标记为 `uncertain`，不得直接认定链接已删除。
- 连续两次或更多次确认链接不存在，才触发 `missing` 告警（次数可配置）。
- 不绕过访问限制来完成验证。

## 8.3 状态定义

- `active`：页面可访问，目标链接存在。
- `missing`：页面可访问且经过重复确认，目标链接不存在。
- `redirected`：原页面发生跳转，需要人工确认最终页面是否仍然相关。
- `inaccessible`：页面长期不可访问或明确拒绝访问。
- `uncertain`：证据不足、临时错误或访问限制。

---

# 9. 管理后台页面规格

## 9.1 Dashboard

显示：
- 新发现机会数。
- 待审核机会数。
- 已批准待准备数。
- 已提交待反馈数。
- 已验证有效链接数。
- 失效/不确定链接数。
- 本周新增机会趋势。
- 各渠道审核通过率和申请成功率。

所有数字必须从数据库实时或按明确的缓存策略计算，不能使用演示数据冒充真实数据。

## 9.2 Opportunities（机会列表）

筛选项：
- 国家、语言、类别。
- 评分范围。
- 免费状态。
- 互链状态。
- 自动化政策。
- 审核状态。
- 发现日期。
- 黑名单/白名单状态。

列表字段：
- 域名、页面标题、类别、语言、评分、免费状态、风险、审核状态、发现时间。

## 9.3 Opportunity Detail（机会详情）

展示页面证据、评分拆分、AI 理由、历史发现、提交入口、人工审核操作和相关域名记录。

## 9.4 Submissions（申请管理）

展示草稿、待批准、已提交、待反馈、已接受、已拒绝。支持申请内容编辑、人工确认、提交日期、执行人、证据和跟进日期。

## 9.5 Backlinks（外链台账）

展示来源页面、目标 URL、锚文本、rel、页面状态、最近验证时间、历史检查记录。

## 9.6 Risk & Settings（风险和设置）

管理黑白名单、关键词、Provider 配置、评分权重、访问频率、AI 配置、通知配置和用户权限。

---

# 10. API 设计建议

统一前缀 `/api/v1`。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 健康检查 |
| GET | `/dashboard/summary` | 仪表盘摘要 |
| GET | `/opportunities` | 机会列表 |
| GET | `/opportunities/{id}` | 机会详情 |
| POST | `/opportunities/{id}/approve` | 人工批准 |
| POST | `/opportunities/{id}/reject` | 人工拒绝 |
| POST | `/opportunities/{id}/needs-research` | 要求补充调查 |
| POST | `/discovery-runs` | 创建发现任务 |
| GET | `/discovery-runs` | 发现任务列表 |
| GET | `/submissions` | 申请列表 |
| POST | `/submissions` | 创建申请草稿 |
| POST | `/submissions/{id}/approve` | 人工批准提交 |
| POST | `/submissions/{id}/mark-submitted` | 人工记录已提交 |
| POST | `/submissions/{id}/record-response` | 记录对方反馈 |
| GET | `/backlinks` | 外链列表 |
| POST | `/backlinks` | 人工新增已发布链接 |
| POST | `/backlinks/{id}/check` | 触发验证 |
| GET | `/backlinks/{id}/checks` | 验证历史 |
| GET/POST/DELETE | `/blacklist` | 黑名单管理 |
| GET/POST/DELETE | `/whitelist` | 白名单管理 |
| GET | `/audit-logs` | 审计日志 |

要求：
- 所有写操作需要认证和权限检查。
- 审核、批准、提交状态变化必须写入审计日志。
- 使用分页、排序和筛选，限制最大 page size。
- 对重复请求使用幂等设计。
- API 错误返回统一结构，不暴露堆栈和密钥。

---

# 11. n8n 工作流规格

n8n 只负责编排，实际业务由 API/Worker 执行。

## WF-01 每日机会发现

触发：每天定时。
1. 读取启用的关键词。
2. 按 Provider 调用发现 API。
3. 将结果交给后端清洗、去重。
4. 创建评估任务。
5. 汇总新增数、重复数、错误数。
6. 写入运行日志。

## WF-02 候选页面抓取与评分

触发：有待处理候选任务。
1. 检查 URL 安全性和访问策略。
2. 抓取公开页面。
3. 提取 title、description、正文摘要、链接环境、语言。
4. 运行硬性规则。
5. 对未命中硬性规则的页面调用 AI 评估。
6. 校验 AI JSON。
7. 写回评分和审核建议。
8. 低置信度或信息不足进入 Needs Review。

## WF-03 待审核通知

触发：出现高分待审核机会或每日汇总。
1. 统计待审核机会。
2. 发送通知到配置的渠道（V1.0 可先使用邮件或后台通知）。
3. 通知只提供后台详情链接，不自动批准。

## WF-04 提交跟进提醒

触发：每天。
1. 查找超过配置等待时间的申请。
2. 检查是否已有回复。
3. 生成跟进提醒。
4. 不自动发送催促邮件。

## WF-05 外链验证

触发：每周。
1. 选取到期链接。
2. 创建验证任务。
3. Worker 低频抓取并检查。
4. 保存历史结果。
5. 对连续失效、重定向或异常属性变化发出提醒。

## WF-06 每周运营报告

触发：每周固定时间。
报告包括：
- 新发现数、去重数。
- 各类别机会数。
- 待审核数、批准数、拒绝数。
- 提交数、反馈数、已获得链接数。
- 有效、失效、不确定链接数。
- 失败任务和需要人工处理事项。
- API 配额与运行成本（如 Provider 可提供）。

---

# 12. 安全、合规和可靠性要求

## 12.1 网络安全

- 所有第三方 URL 抓取都必须防 SSRF。
- 禁止访问内网、localhost、私有网段、云 metadata 地址和非 HTTP(S) 协议。
- 对 DNS 解析结果和重定向后的每一跳重新执行 IP 安全校验。
- 限制响应体大小、连接超时、读取超时和最大重定向次数。
- 不执行抓取页面中的任意 JavaScript；确需 Playwright 渲染时使用隔离容器、禁用下载、限制网络出口。
- 不保存第三方网站密码、Cookie 或会话凭据。
- API Key 仅通过环境变量注入，不写入数据库明文或日志。

## 12.2 应用安全

- 管理后台必须登录。
- 初始管理员密码首次登录后必须修改。
- 密码使用可靠的哈希算法存储。
- 实施 CSRF 防护（如使用 Cookie Session）、XSS 输出转义和 SQL 参数化。
- 限制登录尝试次数。
- 使用最小权限数据库账号。
- 审计日志不可由普通用户修改。
- n8n 需单独设置强认证，不与普通管理后台共用弱密码。
- 对外不暴露 PostgreSQL、Worker 调试端口和内部 API。

## 12.3 备份

- PostgreSQL 每日备份。
- 至少保留最近 7 份每日备份和 4 份每周备份。
- 备份文件不得仅保存在同一容器可写层。
- 至少每月进行一次恢复演练。
- `.env` 和 API 密钥单独安全备份，不进入普通代码仓库。
- 备份失败必须产生告警。

## 12.4 合规

- 遵守目标网站条款、robots 指令和适用法律。
- robots.txt 不是访问许可；即使 robots 允许，也仍须遵守网站条款和访问限制。
- 不规避 CAPTCHA、登录墙、速率限制和反机器人控制。
- 不向无关网站提交。
- 不批量发布评论、论坛帖或用户生成内容。
- 不使用虚假身份或虚假推荐。
- 不以链接交换作为获链条件。
- 对目标平台不明确的场景，默认人工处理或放弃。

---

# 13. 部署方案（阿里云现有服务器）

## 13.1 部署前检查

DeepSeek Harness 必须先检查现有服务器环境，不能直接假设：
- 操作系统和版本。
- CPU、内存、磁盘空间。
- Docker / Docker Compose 是否已安装。
- 当前端口占用。
- 宝塔 Nginx 配置和现有站点。
- 当前 ShikakuCheck 生产服务运行方式。
- 防火墙和安全组规则。
- 是否存在可用的备份目录。

输出 `SERVER_PREFLIGHT_REPORT.md`，并等待人工确认后再执行部署。

## 13.2 部署原则

- 不修改现有 ShikakuCheck 站点的 Docker、进程、数据库和 Nginx 主配置。
- 不重启现有网站服务，除非经过用户单独批准。
- 先在独立 Compose 项目启动。
- 容器端口绑定 `127.0.0.1`，端口号必须经过检查后确定。
- 宝塔新增反向代理配置前，先备份现有配置并展示差异。
- TLS 证书沿用现有宝塔证书管理方式或按用户确认方式配置。
- 部署前先完成数据库备份策略和健康检查。

## 13.3 Docker Compose 服务

Compose 至少包含：
- `web`
- `api`
- `worker`
- `postgres`
- `n8n`

要求：
- 使用独立网络。
- PostgreSQL 只在 Docker 内网可访问。
- 服务配置 healthcheck。
- 设置 restart policy。
- 使用 named volumes 或明确的数据目录。
- 设置日志轮转。
- 设置资源限制（在服务器能力允许的前提下）。
- 容器镜像固定版本。
- 不把密钥写入 Compose 文件。

## 13.4 部署和回滚

部署脚本必须：
1. 检查环境变量完整性。
2. 检查端口可用。
3. 执行数据库迁移。
4. 启动服务。
5. 检查容器健康状态。
6. 检查 API health endpoint。
7. 检查管理后台登录页。
8. 检查 n8n 可访问性和认证。
9. 输出部署报告。

回滚必须：
- 停止 BacklinkPilot 自身服务，不影响 ShikakuCheck。
- 使用上一个已验证镜像版本。
- 如涉及数据库迁移，执行已测试的回滚脚本或从备份恢复。
- 不删除原始备份。
- 记录回滚原因和时间。

---

# 14. 开发阶段拆分与交付物

采用 7 个 Sprint。每个 Sprint 必须先提交代码和测试，再由人工审阅验收，不能未经验收直接进入生产。

## Sprint 0：仓库与服务器预检

任务：
- 确认代码仓库和项目根目录。
- 检查现有服务器环境（只读检查）。
- 检查端口、资源和反向代理现状。
- 确认可用搜索 API 和预算。
- 建立开发环境和文档目录。
- 输出架构风险清单。

交付：
- `SERVER_PREFLIGHT_REPORT.md`
- `ARCHITECTURE.md`
- `TECH_STACK_DECISIONS.md`
- `.env.example`
- `README.md`

验收：
- 未修改生产服务。
- 未开放公网端口。
- 所有未确认事项列出，不得自行猜测。

## Sprint 1：基础工程与数据库

任务：
- 初始化 Next.js、FastAPI、Worker。
- 配置 Docker Compose。
- 建立 PostgreSQL schema 和 Alembic migrations。
- 建立用户认证、角色权限和审计日志。
- 实现 health checks。
- 配置本地开发启动说明。

交付：
- 可本地启动的基础工程。
- 数据库 migration。
- `DATABASE.md`
- `SECURITY.md`
- 自动化测试。

验收：
- 空环境可按 README 启动。
- migration 可从空库执行。
- 认证和权限测试通过。
- 密钥未提交 Git。

## Sprint 2：机会发现与去重

任务：
- 建立关键词管理。
- 实现 Search API Adapter（具体 Provider 需用户确认 API 和费用后接入）。
- 实现 RSS、种子 URL、CSV 导入。
- 实现 URL 规范化和域名解析。
- 实现候选页面和域名去重。
- 实现发现任务记录、失败重试和配额日志。

交付：
- `discovery` 模块。
- Provider 配置说明。
- 初始日文/英文关键词种子。
- 测试数据和测试报告。

验收：
- 相同 URL 不重复创建机会。
- 同域名不同资源页面可以分别保存。
- 每条机会可追溯关键词、Provider 和时间。
- 不通过抓取搜索引擎 SERP HTML 实现搜索。

## Sprint 3：抓取、规则风控与 AI 评分

任务：
- 实现安全 URL Fetcher 和 SSRF 防护。
- 实现 HTML 页面信息提取。
- 实现 robots/访问限制处理。
- 实现付费、互链、垃圾内容等硬性规则。
- 实现评分模型和证据保存。
- 接入 DeepSeek API 适配器。
- 实现 JSON Schema 校验和低置信度人工复核。

交付：
- `fetcher`、`risk_engine`、`scoring` 模块。
- 评分说明和 Prompt 版本。
- 风险测试报告。

验收：
- SSRF 测试用例通过。
- 硬性排除规则优先于总分。
- AI 不能直接批准或提交。
- 不确定的免费/互链/自动化政策必须进入人工审核。

## Sprint 4：审核后台与申请管理

任务：
- 实现机会列表、详情和筛选。
- 实现审核动作和审计日志。
- 实现黑名单、白名单。
- 实现申请资料模板。
- 实现邮件草稿和表单字段准备。
- 实现人工确认和提交证据记录。

交付：
- 管理后台审核页面。
- `submissions` 模块。
- 日文和英文申请模板。
- 人工操作手册。

验收：
- 未批准机会不能进入 ready。
- 未人工确认不能标记 submitted。
- 系统不能自动发送邮件或最终提交网页表单。
- 所有状态变化均有审计记录。

## Sprint 5：链接验证与 n8n 工作流

任务：
- 实现 backlink 台账。
- 实现定时链接验证和历史记录。
- 实现 rel、noindex、canonical、HTTP 状态检查。
- 实现 n8n WF-01 至 WF-06。
- 实现失败重试、重复任务保护和通知。

交付：
- `verification` 模块。
- n8n workflow JSON 导出文件。
- 工作流导入和配置说明。
- 验证测试报告。

验收：
- 能区分 active、missing、redirected、inaccessible、uncertain。
- 临时 403/429/timeout 不直接判定链接丢失。
- 检查历史不可被覆盖。
- 工作流重跑不会重复提交或重复创建记录。

## Sprint 6：部署、备份、验收和交接

任务：
- 完成生产 Docker Compose。
- 完成宝塔反向代理配置建议和部署。
- 完成备份与恢复脚本。
- 完成资源限制、日志轮转和健康检查。
- 完成安全检查和端到端测试。
- 完成操作手册和故障排查文档。

交付：
- `docker-compose.yml`
- `RUNBOOK.md`
- `OPERATIONS.md`
- `BACKUP_RESTORE.md`
- `ACCEPTANCE_REPORT.md`
- `KNOWN_ISSUES.md`
- 最终代码和部署版本号

验收：
- 不影响 ShikakuCheck 生产网站。
- 服务器重启后服务可正常恢复。
- 备份可成功恢复。
- 管理后台权限有效。
- 端到端流程通过。
- 所有未完成项和风险明确记录。

---

# 15. DeepSeek Harness 总执行指令

以下内容可以作为 DeepSeek Harness 的项目总任务说明。建议先让 Harness 读取完整文档，再按 Sprint 顺序执行，不要一次性并行开发全部模块。

## 15.1 Agent 角色

你是 BacklinkPilot V1.0 的技术负责人和实施工程师。你需要在现有代码仓库中完成设计、编码、测试、文档和部署准备。

用户是个人开发者，没有专业运维背景。所有交付必须：
- 使用中文说明。
- 提供完整、可执行的步骤。
- 避免要求用户自行拼接大量代码。
- 涉及服务器操作时说明影响范围、风险、备份和回滚方法。
- 不擅自修改生产网站。
- 不擅自购买服务或产生费用。
- 不擅自启用付费 API。
- 不把演示数据描述为真实数据。

## 15.2 开始前必须执行

1. 阅读本文件全部内容。
2. 检查仓库现状、已有代码和文档。
3. 识别当前服务器与部署方式；没有服务器访问权限时，只输出预检脚本和用户执行步骤，不得假装已检查。
4. 列出技术选型冲突、依赖风险、预算影响和需要用户决定的事项。
5. 先输出 Sprint 0 计划和文件变更清单。
6. 未经用户确认，不执行生产部署、端口开放、宝塔配置变更、服务重启或外部 API 付费开通。

## 15.3 开发纪律

- 先读后改，不覆盖或删除未知文件。
- 重要文件修改前保留 Git diff。
- 每个 Sprint 单独提交代码变更摘要。
- 每个功能必须有测试。
- 不允许以 mock 或 hardcoded 数据冒充已接入的真实 Provider。
- 外部 API 未配置时，系统应显示“未配置”，不能伪造发现结果。
- AI 评估必须保留输入摘要、模型、Prompt 版本、输出和证据。
- AI 输出是建议，不是执行授权。
- 对不明确的规则默认拒绝自动操作，转人工。
- 所有外部提交动作都必须有人工确认。
- 所有任务具备幂等性、超时、重试上限和错误日志。
- 不在日志中输出 API Key、密码、Cookie 或个人敏感信息。
- 不执行规避验证码、反爬、访问控制或平台限制的实现。
- 不引入不必要的复杂基础设施。

## 15.4 每个 Sprint 的固定交付格式

每个 Sprint 完成后输出：
1. 本 Sprint 完成内容。
2. 修改/新增文件清单。
3. 架构或数据库变化。
4. 测试命令及真实测试结果。
5. 未完成事项。
6. 风险和需要用户确认的事项。
7. 本地运行/验证步骤。
8. 是否允许进入下一 Sprint 的建议。

未通过验收时先修复，不得跳到下一 Sprint。

## 15.5 首次启动任务

**现在只执行 Sprint 0，不要直接开始全量编码。**

请先：
- 检查当前仓库结构和现有文档。
- 检查运行环境（有权限时）。
- 提交 `SERVER_PREFLIGHT_REPORT.md`、`ARCHITECTURE.md`、`TECH_STACK_DECISIONS.md` 和 `.env.example`。
- 说明搜索 API 候选、预计费用、免费额度和数据许可限制；未经用户批准不购买、不启用付费服务。
- 给出 Sprint 1 的具体开发计划。
- 等待用户确认后再进入 Sprint 1。

---

# 16. 第一轮人工决策清单

正式进入 Sprint 2 前，用户需要确认：
- 选择哪一家搜索 API Provider，以及预算上限。
- 是否已有可用于系统通知的邮箱。
- 服务器是否有足够资源运行新增容器。
- 是否使用现有域名的子域名作为后台入口（例如单独的管理子域名），以及对应 DNS/证书安排。
- 是否需要把英文市场发现功能纳入 V1.0 第一轮，还是先只做日本市场。

不需要在 Sprint 0 前一次性决定所有事项；Agent 应先完成只读预检和架构准备，再把真正阻塞开发的选择集中反馈。

---

# 17. 风险清单

| 风险 | 影响 | 缓解方式 |
|---|---|---|
| 搜索 API 费用或配额不透明 | 预算超支、任务中断 | Provider 抽象、配额日志、每日限额、默认关闭付费 |
| 抓取触发网站限制 | IP 被封、违反条款 | 低频、限速、遵守访问政策、遇拒绝停止 |
| AI 误判免费或互链要求 | 不合规申请 | 证据字段、低置信度人工审核、硬性规则 |
| AI 幻觉网站信息 | 错误提交 | 只使用页面证据，禁止无证据事实 |
| SSRF | 服务器内网暴露 | URL/IP/重定向多层校验、网络隔离 |
| 自动化提交误操作 | 账号或域名声誉风险 | V1.0 人工提交闸门 |
| 服务器资源不足 | 影响 ShikakuCheck | 预检、资源限制、低并发、独立容器 |
| 数据库损坏 | 运营数据丢失 | 自动备份、恢复演练 |
| 第三方页面结构变化 | 抓取和验证失败 | 失败标记、人工复核、适配器隔离 |
| 把链接数量当成 SEO 成效 | 错误运营决策 | 关注相关性、引荐流量和实际转化 |

---

# 18. 最终验收清单

## 基础设施
- [ ] Docker Compose 独立运行。
- [ ] PostgreSQL 不对公网开放。
- [ ] n8n 有认证且不裸露。
- [ ] Web/API 仅经 HTTPS 反向代理访问。
- [ ] 服务有健康检查和日志轮转。
- [ ] 容器有合理资源限制。

## 发现与评估
- [ ] 关键词可配置。
- [ ] 搜索 API、RSS、种子、CSV 数据源可独立启停。
- [ ] URL 规范化和去重有效。
- [ ] 同域名不同页面可分别管理。
- [ ] 抓取有速率限制和 SSRF 防护。
- [ ] 评分有证据和版本记录。
- [ ] 付费、互链、垃圾站硬性排除规则有效。

## 审核与提交
- [ ] 所有机会必须人工审核。
- [ ] 免费条件不明确不能批准提交。
- [ ] 互链条件不明确不能批准提交。
- [ ] 申请内容可编辑并留存版本。
- [ ] 邮件仅生成草稿，不自动发送。
- [ ] 网页表单不自动最终提交。
- [ ] 提交记录有执行人、时间和证据。

## 验证与报告
- [ ] 链接检查保存历史。
- [ ] 能识别 href、锚文本和 rel 属性。
- [ ] 能识别 noindex、canonical 和 HTTP 状态。
- [ ] 临时错误不会误判为丢链。
- [ ] 失效链接有通知。
- [ ] Dashboard 数字来自真实数据库。
- [ ] 每周报告可生成。

## 运维
- [ ] 数据库自动备份。
- [ ] 恢复流程已测试。
- [ ] 服务器重启后服务可恢复。
- [ ] 部署和回滚步骤完整。
- [ ] 不影响 ShikakuCheck 生产服务。
- [ ] 所有 API 密钥未进入 Git。

---

# 19. 参考资料与实现时核对的官方文档

开发过程中应以官方最新文档为准，尤其核对 API 使用条款、价格、速率限制和产品变更：

- Google Search Essentials / Spam Policies：<https://developers.google.com/search/docs/essentials/spam-policies>
- Google Search Console Links report：<https://support.google.com/webmasters/answer/9049606>
- Google Search Console API：<https://developers.google.com/webmaster-tools>
- n8n Documentation：<https://docs.n8n.io/>
- Docker Compose Documentation：<https://docs.docker.com/compose/>
- FastAPI Documentation：<https://fastapi.tiangolo.com/>
- PostgreSQL Documentation：<https://www.postgresql.org/docs/>
- Playwright Documentation：<https://playwright.dev/docs/intro>

注意：Google Search Console 的 Links 报告可用于人工观察 Google 报告的链接数据，但不能假定存在可通过 Search Console API 直接读取完整 Links 报告的官方接口。V1.0 的外链验证应以 BacklinkPilot 自己保存的来源页面和检查记录为准。

---

**文档结束**

执行原则：先 Sprint 0、再逐阶段验收；先建立可信的数据闭环，再增加自动化。任何时候，免费、非交换、非垃圾站和人工提交确认四项约束优先于自动化效率。
