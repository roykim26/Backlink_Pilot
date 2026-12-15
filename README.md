# BacklinkPilot V1.0

> 为 [ShikakuCheck](https://shikakucheck.com/) 建设的独立自动化外链运营管理系统。

**核心原则：外链质量优先于数量，合规优先于自动化，数据可追溯优先于开发速度。**

## 当前状态（2026-12-15）

- 阶段：**Sprint 0 已完成（只读预检 + 架构设计 + 文档）**，等待用户确认后进入 Sprint 1。
- 服务器：仅做了只读检查，**未修改任何现有服务、配置、端口或数据库**。
- 代码：仅建立目录骨架、预检脚本与文档；**尚未开始业务编码**。
- 生产部署：**未进行**，计划在 Sprint 6 并在用户逐项确认后执行。
- 已知本地环境问题：本机 Docker Desktop 当前无法启动（Sprint 1 前需解决，详见 `docs/SPRINT_1_PLAN.md`）。

## 不可突破的业务约束

1. 只允许免费外链：不接受任何付费收录、赞助、会员收费或购买链接。
2. 不接受任何形式的链接交换或互链要求。
3. 不向垃圾站、低质量站、诈骗站、博彩色情站和外链出售站提交。
4. 不自动注册第三方账号。
5. 不绕过验证码、反爬机制或网站访问限制。
6. 不自动群发邮件、评论或论坛帖子。
7. 所有外部提交操作必须经过人工确认。
8. 不虚构 ShikakuCheck 的产品功能、用户数据、评价或机构关系。

这些约束不会被自动化程度、进度或成本理由放宽。技术方案中的任何改动都不得触碰上述约束。

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/SERVER_PREFLIGHT_REPORT.md](docs/SERVER_PREFLIGHT_REPORT.md) | Sprint 0 服务器只读预检报告、搜索 API 调研、风险与待确认事项 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 系统架构、模块划分、数据模型、安全设计、部署拓扑 |
| [docs/TECH_STACK_DECISIONS.md](docs/TECH_STACK_DECISIONS.md) | 技术栈选型、版本固定策略、被否决方案与理由 |
| [docs/SPRINT_1_PLAN.md](docs/SPRINT_1_PLAN.md) | Sprint 1 具体开发计划、交付物与验收方式 |
| [docs/evidence/server-preflight-2026-12-15.txt](docs/evidence/server-preflight-2026-12-15.txt) | 服务器只读预检的原始输出证据 |
| [BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md](BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md) | 正式开发规格（需求与验收的最终依据） |

## 目录结构

```text
Backlink Pilot/
├── README.md                      # 本文件
├── .env.example                   # 环境变量模板（复制为 .env 使用，.env 不入库）
├── .gitignore
├── BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md
├── apps/
│   ├── web/                       # Next.js 管理后台（Sprint 1 初始化）
│   └── api/                       # FastAPI 后端（Sprint 1 初始化）
├── workers/
│   └── backlink_worker/           # Python 后台任务（Sprint 1 初始化）
├── n8n/
│   └── workflows/                 # n8n 工作流导出 JSON（Sprint 5）
├── database/
│   ├── migrations/                # Alembic 迁移（Sprint 1）
│   ├── seeds/                     # 种子数据（Sprint 1）
│   └── schema/                    # 数据库设计/文档（Sprint 1）
├── scripts/
│   └── preflight/server-preflight.sh  # 只读服务器预检脚本
├── data/
│   ├── exports/                   # 导出文件（不入库）
│   └── backups/                   # 备份文件（不入库）
└── docs/
    ├── SERVER_PREFLIGHT_REPORT.md
    ├── ARCHITECTURE.md
    ├── TECH_STACK_DECISIONS.md
    ├── SPRINT_1_PLAN.md
    ├── DATABASE.md                # Sprint 1 交付
    ├── SECURITY.md                # Sprint 1 交付
    └── evidence/
```

生产部署目录（Sprint 6，经确认后）为 `/opt/backlinkpilot/`，与现有 ShikakuCheck 部署完全独立。

## 重新运行服务器只读预检

脚本 `scripts/preflight/server-preflight.sh` 只读，不修改任何配置、不重启服务、不安装软件、不输出密钥。

在项目根目录的 PowerShell 中执行（需要能 SSH 登录服务器；把 `<服务器IP>` 换成实际地址）：

```powershell
# 方式一：本地读取脚本并远程执行（不向服务器写文件）
Get-Content .\scripts\preflight\server-preflight.sh -Raw -Encoding UTF8 | ssh root@<服务器IP> 'bash -s' > .\docs\evidence\server-preflight-$(Get-Date -Format yyyy-MM-dd).txt 2>&1
```

这份输出只包含只读信息；本次 Sprint 0 的原始证据已保存到 `docs/evidence/server-preflight-2026-12-15.txt`。

## 本地开发启动（Sprint 1 完成后生效）

> 以下为计划中的标准流程，**Sprint 1 完成后才会兑现并可执行**；目前尚无应用代码可启动。

```powershell
# 1) 复制环境变量模板并修改占位值（至少 SECRET_KEY / 两个密码 / INTERNAL_API_TOKEN）
Copy-Item .env.example .env
# 2) 启动基础服务（Sprint 1 交付 docker-compose.yml 后）
docker compose up -d --build
# 3) 执行数据库迁移（Sprint 1 交付后）
docker compose exec api alembic upgrade head
# 4) 创建首个管理员（密码在终端输入，不写进 .env）
docker compose exec api python -m app.cli create-admin --email admin@example.com
# 5) 访问健康检查
#    http://127.0.0.1:8100/login
#    http://127.0.0.1:8101/api/v1/health
```

当前可用的帮助脚本（仅文档与预检，不启动服务）：

```powershell
# 查看项目文件
Get-ChildItem -Recurse -File | Select-Object FullName
```

## Sprint 路线图

| Sprint | 内容 | 状态 |
|---|---|---|
| Sprint 0 | 仓库与服务器只读预检、架构与选型文档 | ✅ 已完成，等待确认 |
| Sprint 1 | 基础工程、Docker Compose、PostgreSQL schema + Alembic、认证/角色/审计、health checks | ⏳ 待授权 |
| Sprint 2 | 机会发现与去重（RSS/种子/CSV 先行，搜索 API 适配层） | 未开始 |
| Sprint 3 | 抓取、硬性风控、AI 评分 | 未开始 |
| Sprint 4 | 人工审核后台与申请管理 | 未开始 |
| Sprint 5 | 外链验证与 n8n 工作流 | 未开始 |
| Sprint 6 | 生产部署（需逐项确认）、备份恢复、验收与交接 | 未开始 |

每个 Sprint 结束都会提供：测试结果、文件变更清单、验收说明。所有生产环境操作单独说明风险并等待用户确认。

## 需要用户先确认的事项（摘要）

完整说明见 [docs/SERVER_PREFLIGHT_REPORT.md](docs/SERVER_PREFLIGHT_REPORT.md) 第 10 节。最重要的四项：

1. **服务器内存方案**：现服务器可用内存约 1.1GB；建议先在 2GB 机器上以严格资源上限运行 4 个核心服务，n8n 延后/可选；或升级到 4GB 内存（需用户决定，可能产生费用）。
2. **后台入口子域名**：建议使用 `backlink.shikakucheck.com` 或 `admin.shikakucheck.com` 的 Cloudflare DNS A 记录（仅 DNS、不代理），由现有 Caddy 自动签发 HTTPS 证书；Sprint 6 部署前操作并留存备份。
3. **搜索 API 与预算**：Sprint 2 先用零成本的 RSS/种子/CSV；付费搜索 API 首选 DeepSeek Search（$0.75/1000 次成功请求），Brave 作备选（需核对数据存储条款）；**在用户确认预算前不购买、不启用**。
4. **Sprint 1 授权**：仅本地开发，不改动服务器与 ShikakuCheck 生产环境；另需解决本机 Docker Desktop 无法启动的问题。

## 安全与合规规则（开发期）

- `.env` 与任何密钥不提交 Git；仓库内只保留 `.env.example` 占位符。
- 不虚构 ShikakuCheck 的功能、数据、评价或机构关系。
- 抓取遵守 robots.txt 与访问政策；遇到 403/429/验证码立即停止，不绕过。
- 所有外链机会必须人工审核；任何自动流程不得直接 `submitted` 或自动发送邮件。
- 不修改 `shikakucheck.com` 的现有 Docker、数据库、Caddy 配置或重启现有服务，除非用户逐项确认。
- 生产数据库、备份、日志目录与 ShikakuCheck 完全分离。

## 开发与文档约定

- 面向用户的说明与文档统一使用中文。
- 依赖版本固定并使用 lockfile；Docker 镜像锁定具体版本，禁止 `latest`（现有服务器上的 `waystone:latest` 属既有服务，不由本项目修改）。
- 每个 Sprint 结束提供测试结果、变更文件清单、验收说明。
- 文档中涉及的 API 价格、条款、配额以官方最新信息为准，实施前再次核对。