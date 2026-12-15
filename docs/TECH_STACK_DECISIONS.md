# TECH_STACK_DECISIONS — BacklinkPilot V1.0

> 记录技术选型、理由、被否决方案与版本固定策略。基于 Sprint 0 预检（2026-12-15）和 `BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md`。
>
> **版本说明**：本文档写明的版本是「Sprint 1 使用的目标主版本」；实际镜像 tag 与依赖 lockfile 在 Sprint 1 首次构建时固定并写入仓库（见第 9 节）。

---

## 1. 选型原则

1. 与规格书一致：Python 后端 + Next.js 前端 + PostgreSQL + n8n（可选）。
2. 适配 2GB 内存的阿里云服务器：默认不引入 Redis、不默认运行 Chromium、容器限额运行。
3. 可测试：业务逻辑放 FastAPI + Worker，n8n 只做编排；核心逻辑有单元/集成测试。
4. 少依赖、可审计：只引入必要的包；外部调用（搜索/AI/抓取）全部走可替换的适配器接口。
5. 不引入需要额外付费或许可风险的中介服务作为默认依赖。
6. 密钥管理：所有密钥只在 `.env`，不入库、不进镜像、不进日志。

---

## 2. 总体技术栈

| 层 | 选型 | 目标版本 | 备注 |
|---|---|---|---|
| 后端语言 | Python | **3.13** | 本机已安装 3.13.13；Docker 使用 `python:3.13-slim`（Sprint 1 pull 后锁定具体 patch tag/digest） |
| 后端框架 | FastAPI + Uvicorn | FastAPI 0.115.x / Uvicorn 0.32.x | OpenAPI 自动文档（生产关闭/受限） |
| 数据校验 | Pydantic v2 + pydantic-settings | 2.x | 请求/响应/AI JSON schema 校验 |
| ORM/迁移 | SQLAlchemy 2.x + Alembic | 2.0.x / 1.14.x | 迁移脚本入库，部署前显式执行 |
| PostgreSQL 驱动 | psycopg 3（psycopg[binary]） | 3.2.x | 同步驱动；Worker 与 API 共用 |
| HTTP 客户端 | httpx | 0.28.x | 抓取公开页面；SSRF 校验在调用前执行 |
| HTML 解析 | BeautifulSoup4 + lxml（备用 selectolax） | bs4 4.13.x / lxml 5.x | 保守选择，生态成熟 |
| 域名解析辅助 | tldextract | 5.x | 可注册域、IDN 处理（配合内置 IDNA） |
| 密码哈希 | argon2-cffi | 23.x/24.x | Argon2id |
| 前端框架 | Next.js（App Router）+ React + TypeScript | Next.js 15.x / React 19 / TS 5.x | 服务端 rewrites 反代 `/api/*`；锁定在 Sprint 1 |
| 前端样式/组件 | Tailwind CSS + shadcn/ui | Tailwind 4.x（或 3.4.x，以 Sprint 1 模板为准） | 不引入大型 UI 框架 |
| 前端数据/校验 | TanStack Query + Zod | Query 5.x / Zod 3.x/4.x | 服务端状态与表单校验 |
| 数据库 | PostgreSQL | **18**（`postgres:18-alpine`） | 与现有服务器一致，复用镜像经验 |
| 任务队列 | PostgreSQL `jobs` 表 + 行锁 | — | 不引入 Redis/Celery/RQ |
| 流程编排 | n8n 自托管（可选 profile） | Sprint 5 固定版本 | 默认关闭；内存不足时由 Worker 内置调度替代 |
| 反向代理 | 复用现有 Caddy 容器（`deploy-caddy-1`，镜像 `jpqm-caddy:2.11.9-br`） | 现有 | 不安装宝塔/Nginx；改动 Caddyfile 属 Sprint 6 需确认操作 |
| AI | DeepSeek API（模型默认 `deepseek-flash`） | 按 API 提供为准 | 默认关闭；仅在预算与配置确认后启用；结果只作建议 |
| 搜索数据源 | Provider 适配器：`rss` / `seed` / `csv`（默认开）、`deepseek`（首选付费候选）、`brave`（备选） | 见预检报告 | 付费搜索 API 默认关闭、预算上限 0 |
| 抓取 | httpx（静态页）；Playwright **生产默认不启用** | httpx 锁定 | 遵守 robots、限速、SSRF 防护 |
| Python 包管理 | uv + `uv.lock`（团队可用 pip fallback） | uv 最新稳定 | 构建可复现 |
| JS 包管理 | pnpm + `pnpm-lock.yaml` | pnpm 11.x（本机已装） | 构建可复现 |
| 后端测试 | pytest + pytest-asyncio + respx + httpx ASGI transport | 最新稳定锁定 | 单元/集成测试 |
| 前端测试 | Vitest + Testing Library + Playwright（仅本地 E2E，可选） | 最新稳定锁定 | 不做重型浏览器依赖到生产 |
| 容器 | Docker Engine 26.1.3 + Compose v2.27.0（服务器已有） | — | 不升级现有 Docker |

---

## 3. 关键决策与理由

### D-T1 后端：FastAPI + Python 3.13
- 规格书推荐；Python 的网页解析与 AI 客户端生态成熟；本机已装 3.13.13；服务器 Docker 可直接拉 `python:3.13-slim`。
- 选择同步 SQLAlchemy + psycopg 3（简单、易测），FastAPI 路由用 `def`（线程池）或少量 `async` 依赖。

### D-T2 数据库：PostgreSQL 18，独立实例/库/用户
- 规格书要求，且服务器现有 `postgres:18-alpine` 镜像已存在，拉取无额外风险。
- 独立数据库 `backlinkpilot`、独立用户 `backlinkpilot`、独立卷 `backlinkpilot_pgdata`；不连接 ShikakuCheck 的 `qualification_media`。
- 不发布 5432 到宿主；仅 Docker 内部网络访问。

### D-T3 任务队列：用 `jobs` 表，不用 Redis/Celery
- 规格书已确定；2GB 内存服务器上 Redis + Celery worker 额外占用 60–150MB 且增加运维面。
- 表队列用 `FOR UPDATE SKIP LOCKED` + 锁超时回收 + 最大重试次数，足够 V1.0 的低频工作量（每天数十到数百任务）。
- 若未来吞吐不足再评估独立队列（需重新评审）。

### D-T4 n8n：可选 profile，默认不启动；核心调度由 Worker 内置实现
- 规格书包含 WF-01~06，但同时允许「业务逻辑主要在应用后端，n8n 做编排」。
- 服务器剩余可用内存约 1GB；n8n 典型 150–300MB。Sprint 0 评估：核心 4 服务上限 1024MB 可行；n8n 加上限 1408MB 超出可用内存。
- 因此 n8n 作为 Compose profile（`N8N_ENABLED=false` 默认），Sprint 5 按用户决定启用；所有 WF 的业务效果由 Worker 内置调度 + API 实现，不依赖 n8n。
- **待用户确认**（预检 D1/D9）。

### D-T5 前端：Next.js App Router + TypeScript，同源反代 API
- 规格书推荐；管理后台需要 SSR/路由与表单交互，Next.js 合适。
- 浏览器只访问 `web` 子域名；Next.js 服务端 rewrites `/api/:path*` → `http://api:8101/api/:path*`，所以 API 不需要暴露公网，Cookie 同源，无需额外 CORS/CSRF 复杂度。
- 不在前端存放业务密钥；`API_INTERNAL_BASE_URL` 仅服务端使用。
- 表单/表格轻量实现，引用 shadcn/ui 生成组件源码，避免重依赖。

### D-T6 反向代理：复用现有 Caddy，不装宝塔/Nginx
- Sprint 0 实测：服务器无宝塔、无宿主 nginx；80/443 由 Docker 容器 `deploy-caddy-1` 监听。
- 规格书写「宝塔 Nginx」与实际不符，已在预检报告偏差表说明。
- 方案：仅把 `web` 容器接入既有 `deploy_default` 网络并设网络别名 `backlinkpilot-web`，在现有 Caddyfile 添加一个 `backlink.shikakucheck.com` 站点块，`reverse_proxy backlinkpilot-web:8100`。
- **风险**：现有 Caddyfile 曾于 2026-12-08 被仓库副本覆盖丢失手写站点块；因此 Sprint 6 修改前必须备份、展示 diff、由用户确认，并核查 jpqm 部署流程是否会覆盖 Caddyfile。**Sprint 1–5 不动生产 Caddy。**

### D-T7 抓取：httpx 静态抓取，Playwright 生产默认禁用
- 规格书：浏览器渲染只用于必要页面；默认静态。
- Chromium 容器内存 300–500MB，2GB 服务器不适合常驻；且自动提交/登录类动作属于禁止行为。
- 如需渲染 JS 页面，可在 Sprint 3 后评估用按需单次启动并严格限额，默认关闭。

### D-T8 AI：DeepSeek，可替换适配器，默认关闭
- 与规格书一致；Sprint 0 调研价（2026-12-15）：`deepseek-flash` 约 $0.15–0.30/M 输入（缓存未命中，非高峰/高峰）、$0.6–1.2/M 输出；按假设每天 200 候选、每候选约 2K 输入 + 400 输出，约 $7–15/月（估算，实际以账单为准）。
- 接口封装 `AIProvider`，输出必须经 Pydantic schema 校验；校验失败重试 1 次后降级为 `needs_review`，不自动批准/拒绝。
- 配置 `AI_ENABLED=false` 默认关闭，`AI_MONTHLY_BUDGET_USD=0`；预算统计来自 `ai_evaluations` 的 tokens/cost 字段。
- **待用户确认**预算（预检 D4）。

### D-T9 搜索/发现数据源：先免费来源，付费 API 默认关闭

Sprint 0 调研结论（2026-12-15，以官网为准）：

| 方案 | 额度/价格 | 结论 |
|---|---|---|
| RSS / 种子 URL / CSV 导入 | 免费、自建 | **Sprint 2 默认启用**，零成本零外部依赖 |
| DeepSeek Search API（`POST /v1/tools/search`） | $0.75/1000 次成功请求（¥5/1000），支持 `lang:`/`site:` 等操作符；同一 DeepSeek Key | **首选付费候选**：供应商统一、单价最低之一、支持日语 |
| Brave Search API | $5/1000 请求，每月 $5 免费额度（≈1000 次），需绑卡；允许存储需核官方条款 | 备选；启用前需确认条款允许保存搜索结果证据 |
| Google Custom Search JSON API | 新客户不可用，且服务 2027-01-01 停止 | **不采用** |
| Bing Web Search API | 2025-08-11 已退役 | **不采用** |
| SerpApi | 免费 250 次/月；$25/月 1000 次 | 付费门槛较高；非首选 |
| Serper | 注册 2500 次一次性免费；约 $0.30/1000 起 | 第三方 Google SERP 抓取数据，授权/合规风险，且免费额度到期即止；**不作首选** |
| Tavily | 免费 1000 credits/月；$30/月 4000 | AI 搜索向，非传统 SERP；非首选 |
| Mojeek | 免费/低价但独立小索引 | 可作补充源；非首个 |
| Exa | 按量付费 | 非首选 |
| Yahoo! JAPAN 网页搜索 API | 2013 年已停止 | 不可用 |

- 实现 `SearchProvider` 抽象：`none`（默认）/`deepseek`/`brave`；所有付费调用前检查 `SEARCH_DAILY_COST_LIMIT_USD` 与 `SEARCH_MONTHLY_BUDGET_USD`，超限停止并记录。
- 不启用任何付费 API 直到用户确认预算（预检 D3）。

### D-T10 部署：独立 Docker Compose 项目，端口仅回环，资源限额
- 项目名 `backlinkpilot`，目录 `/opt/backlinkpilot`（Sprint 6）；独立网络 `backlinkpilot_net`；数据卷 `backlinkpilot_pgdata`。
- 宿主端口：web `127.0.0.1:8100`、api `127.0.0.1:8101`、n8n `127.0.0.1:8102`（仅启用时）；PostgreSQL 不发布端口。8100–8102 在 Sprint 0 已确认空闲。
- 容器限额（初始）：postgres/api/worker/web 各 256m + 0.5 CPU；n8n 384m + 0.5 CPU；`memswap_limit` 同内存限额；json-file 日志 10m × 3。
- 不修改现有 ShikakuCheck 容器/端口/网络/Caddy 其他站点；不重启现有服务。

### D-T11 备份：独立 cron 脚本，复用现有 pg_dump 经验
- 服务器已有 `/var/backups/jpqm-*.dump`（每天 04:15，保留 14 天）。BacklinkPilot 备份独立存放到 `/var/backups/backlinkpilot/`，时间避开 04:15（建议 04:40 或 03:30），保留 14 天 + 每周 8 份；Sprint 6 实施并做恢复演练。

---

## 4. 被否决或被推迟的方案

| 方案 | 结论 | 理由 |
|---|---|---|
| Redis / Celery / RQ | 否决（V1.0） | 额外内存占用、运维面、无必要；jobs 表足够 |
| 把业务逻辑放进 n8n 节点/Code 节点 | 否决 | 难测试、难审计、版本管理差；n8n 只做编排 |
| Playwright 常驻生产抓取 | 否决（默认） | 内存不够；安全与合规风险（易误触提交/登录）；违背「只抓公开静态页」原则 |
| 安装宝塔 Nginx 占 80/443 | 否决 | 服务器已有 Caddy 占用 80/443；安装会冲突或需改现有站点 |
| 自动提交/自动注册/自动群发 | 硬性禁止 | 业务约束 |
| 用 Serper/SerpApi 作主要发现来源 | 否决 | 费用/授权合规风险；Google CSE 不可用、Bing API 退役 |
| 在既有 `qualification_media` 库建表 | 否决 | 必须独立数据库，不耦合生产 |
| 引入 Kubernetes/云托管数据库 | 否决（V1.0） | 个人开发者、单机成本与复杂度不匹配 |

---

## 5. 依赖与安全基线（Sprint 1 实施）

1. 所有 pip 依赖在 `apps/api/requirements.txt` 或 `pyproject.toml` 中声明并生成 lock；每周/每次发版前可用 `pip-audit`（可选工具，本地执行）扫描已知漏洞。
2. 前端依赖用 `pnpm-lock.yaml` 锁定；`pnpm audit` 定期检查（可选）。
3. 不在代码中写任何密钥；`.env` 由环境注入；`.env.example` 仅占位。
4. 容器基础镜像固定具体 tag/digest，禁止 `latest`；Sprint 1 执行 `docker pull` 后记录 digest 到 `docs/DEPENDENCIES.md` 或 `TECH_STACK_DECISIONS.md` 附表。
5. 生产不安装开发依赖（多阶段构建）；镜像不含 `.git`、测试数据与 `.env`。
6. Python 代码基础检查：ruff（lint/format，可选）与 pytest；TS 用 `tsc --noEmit` + 测试；Sprint 1 写入 `Makefile` 或 `scripts/check`。

---

## 6. 与规格书偏差汇总（同预检报告第 8 节）

1. 宝塔 Nginx 不存在 → 复用 Caddy（D-T6）。
2. 2GB 内存 → 核心 4 服务限额 + n8n 可选延后（D-T4）。
3. 部署目录 `/opt/backlinkpilot`（规格与预检一致）。
4. Google Custom Search / Bing 不可用 → 搜索 Provider 调整（D-T9）。
5. 新增搜索候选 DeepSeek Search（调研发现，非规格原列，作为可选 Provider）。
6. 管理入口通过 Next.js 反代 API（不改 Caddy 为 API 单开路由），API 不暴露公网。

---

## 7. 待用户确认（对应预检报告 D1–D9）

| 编号 | 事项 | 推荐 |
|---|---|---|
| D1/D9 | 内存方案与 n8n 是否延后 | 核心 4 服务 + n8n 可选 profile（默认关闭） |
| D2 | 子域名 `backlink.shikakucheck.com` + Cloudflare DNS only + Caddy 站点块 | 采纳 |
| D3 | 搜索 API 与预算 | Sprint 2 先零成本来源；DeepSeek Search 首选候选，不购买不启用 |
| D4 | AI 预算 | 默认关闭；启用时月度上限建议 ≤ ¥100（约 $14） |
| D5 | 通知邮箱/渠道 | 先站内提醒，邮件待确认 |
| D6 | 第一轮是否只做日本市场 | 是 |
| D7 | 私有远端仓库 | 待用户提供 |
| D8 | Sprint 1 启动 + 本地 Docker Desktop 修复 | 修复 Docker Desktop 后跑容器验收；之前先完成代码与单测 |

---

## 8. 版本固定策略（Sprint 1 执行清单）

1. `python:3.13-slim` 拉取后记录 `docker image inspect --format '{{index .RepoDigests 0}}'` 到 `docs/DEPENDENCIES.md`，Compose 中写 `python:3.13-slim@sha256:...`。
2. `node:24-alpine` 拉取后记录 digest（或使用 `node:24-slim`）；Next.js 版本在 `apps/web/package.json` 锁定。
3. `postgres:18-alpine` 记录 digest。
4. `n8n` 镜像 Sprint 5 再固定版本（如 `n8nio/n8n:<exact>` + digest）。
5. Python：`uv lock` 生成 `uv.lock` 入库；或 `pip-compile` 生成 `requirements.lock`。
6. 前端：`pnpm-lock.yaml` 入库。
7. CI/本地统一使用 lockfile；不执行无 lock 的安装。