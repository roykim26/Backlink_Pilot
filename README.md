# BacklinkPilot V1.0

> 为 [ShikakuCheck](https://shikakucheck.com/) 建设的独立自动化外链运营管理系统。

**核心原则：外链质量优先于数量，合规优先于自动化，数据可追溯优先于开发速度。**

## 当前状态（2026-12-17）

- 阶段：**Sprint 0–5 已完成；Sprint 6 本地可交付部分（生产 Compose、备份/恢复脚本、部署/回滚脚本、Caddy 反向代理建议、运维手册）已完成并通过本地验证；审计整改 P1-01~P1-06 与 P2-01~P2-09（含二轮审计）已完成本地实现与自动化验证；代码基于 `main` @ `69c0cae` 的未提交工作树，未部署、未做生产验证；生产服务器部署待用户确认 RUNBOOK 中的 P1–P5 后执行**。
- 生产服务器：**Sprint 0 仅做只读预检，Sprint 1–6 未触碰任何生产服务/配置/端口/数据库**；生产部署需按 `docs/RUNBOOK.md` 逐项确认后执行，当前未部署、DNS 未建、Caddy 未改、cron 未安装。
- 代码范围：FastAPI 后端、Next.js 管理后台、Worker（心跳 + jobs 队列消费：`discover_run` / `fetch_evaluate_opportunity` / `check_link`，并默认内置定时调度 WF-01~06：每 60 秒检查槽位、窗口内补跑、幂等执行记录与失败站内通知）、PostgreSQL 迁移（首版全表 + Sprint 2 关键词元数据/种子 + Sprint 4 申请模板元数据/表单字段 + Sprint 5 外链索引/验证记录只追加触发器 + P1 整改：政策人工核实记录、登录 IP/账号限速状态、工作流执行记录）、Docker Compose 四服务（`postgres`/`api`/`worker`/`web`）与可选 `n8n` profile、认证/会话/CSRF/RBAC/锁定/审计（含可信代理边界与 IP/账号联合登录限速）、health/ready 健康检查、关键词管理、发现运行（seed/CSV/RSS/搜索 API 适配层）、URL 规范化/SSRF 防护（DNS 预检 + 实际连接 IP pinning + 逐跳重校验）/去重与来源追溯、页面抓取（robots/限速/SSRF/验证码识别/不绕过）、页面快照、硬性风控与六维规则评分、AI 评估适配（默认关闭、跳过原因可追溯）、页面自动策略判定（免费/互链/自动化政策/申请方式 + 可追溯依据；机器推断与人工核实分离，硬性规则优先、永不自动批准，默认不调用付费 AI）、黑名单/白名单管理、管理后台（概览/发现任务/关键词/机会审核/外链申请/外链台账/通知提醒/工作流/域名规则/审计日志；机会列表/详情/筛选、自动判定结果与依据展示、人工审核动作与审计、免费/互链/自动化/申请方式逐项人工核实与失效重核、黑名单/白名单 UI）、申请管理（`submissions` 模块、日语/英语模板、邮件草稿与表单字段准备、草稿修订、待批准门禁、人工批准、人工提交确认与证据登记、第三方反馈记录）、外链台账与验证（状态判定、属性提取、只追加验证历史、站内通知）、工作流 WF-01~WF-06（API 业务逻辑 + Worker 内置默认调度 + 执行记录/人工补跑页面；n8n 为可选增强，JSON 已提供但未导入联调）、自动化测试。二轮审计整改（P1-05/P1-06/P2-05~P2-09）：Uvicorn 关闭代理头解析（客户端 IP 仅在应用层按 `TRUSTED_PROXIES` 与真实 TCP 对端解析）、`scripts/deploy-prod.sh` 生产预检 fail-closed（生产环境/Cookie Secure/监听 127.0.0.1/自动化与付费开关/可信代理/调度间隔 60/镜像固定）并有负控测试、搜索预算计入当天零请求预留且崩溃超时预留保留为 `unknown_reserved` 并支持人工对账、PostgreSQL/Python/Node 基础镜像固定 digest、`WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 强制并兼容旧变量告警。
- 工作流交付状态（统一口径，P2-02）：API 业务逻辑已实现；Worker 默认自动调度 WF-01~06；执行记录与人工补跑页面可用；n8n JSON 仅为模板（active=false，未导入联调）；**只能人工调用的流程：无**；**必须启用 n8n 才定时的流程：无**；不自动注册、不自动提交外链、不自动发邮件等业务硬约束不变。
- **尚未完成（需确认后执行）**：生产服务器部署到 `/opt/backlinkpilot`、子域名 `backlink.shikakucheck.com` DNS 与 Caddy 反向代理接入、生产定时备份 cron、整机重启恢复演练；n8n 容器默认关闭（配置与指南已备）；外部邮件/飞书通知按决策 V1.0 仅站内通知。详见 [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md)。
- 付费外部 API 默认全部关闭（搜索 `SEARCH_PROVIDER=none`、`AI_ENABLED=false`、外部预算限额为 0），运行时不发起任何付费调用；RSS/seed/CSV 为免费离线/主动订阅源。
- 审计整改 P2 已落地：README 引用文档纳入仓库与文档链接检查；工作流交付口径统一；canonical 变化仅打独立风险标记/通知而不判外链失效；搜索 API 预算采用数据库事务级原子预留，并按供应商口径记录实际计费；默认预算 0、搜索 API 保持关闭。二轮审计整改的完整证据见 `P1_2ND_FIX_PLAN.md`、`P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md` 与 `P1_2ND_DEPLOY_PRECHECK_PLAN.md`。

## 不可突破的业务约束

1. 只允许免费外链：不接受任何付费收录、赞助、会员收费或购买链接。
2. 不接受任何形式的链接交换或互链要求。
3. 不向垃圾站、低质量站、诈骗站、博彩与色情站和外链出售站提交。
4. 不自动注册第三方账号。
5. 不绕过验证码、反爬机制或网站访问限制。
6. 不自动群发邮件、评论或论坛帖子。
7. 所有外部提交操作必须经过人工确认。
8. 不虚构 ShikakuCheck 的产品功能、用户数据、评价或机构关系。

这些约束不会被自动化程度、进度或成本理由放宽。代码层已做硬保护：`AUTO_SUBMIT_ENABLED` / `AUTO_REGISTER_ENABLED` / `AUTO_EMAIL_ENABLED` 任意为 true 时 API 与 Worker 拒绝启动；`submissions` 表 CHECK 约束要求 `submitted` 状态必须同时具备审批人/时间、提交人/时间与证据或执行说明。

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/SERVER_PREFLIGHT_REPORT.md](docs/SERVER_PREFLIGHT_REPORT.md) | Sprint 0 服务器只读预检报告、搜索 API 调研、风险与待确认事项 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 系统架构、模块划分、数据模型、安全设计、部署拓扑 |
| [docs/TECH_STACK_DECISIONS.md](docs/TECH_STACK_DECISIONS.md) | 技术栈选型、版本固定策略、被否决方案与理由 |
| [docs/SPRINT_1_PLAN.md](docs/SPRINT_1_PLAN.md) | Sprint 1 开发计划、交付物与验收方式 |
| [P1_FIX_PLAN.md](P1_FIX_PLAN.md) | 审计整改行动方案（P1/P2 优先级、验收标准与执行状态） |
| [P1_FIX_CHANGELOG.md](P1_FIX_CHANGELOG.md) | P1-01~P2-04 改动文件、行为变化、迁移说明与负控记录 |
| [P1_FIX_TEST_REPORT.md](P1_FIX_TEST_REPORT.md) | P1/P2 整改测试命令、真实输出、负控证据与未覆盖范围 |
| [P1_2ND_FIX_PLAN.md](P1_2ND_FIX_PLAN.md) | 二轮审计整改任务清单与逐项验收标准（P1-05/P1-06/P2-05~P2-09） |
| [P1_2ND_DEPLOY_PRECHECK_PLAN.md](P1_2ND_DEPLOY_PRECHECK_PLAN.md) | 二轮审计部署预检方案（生产 fail-closed 门禁与负控验证） |
| [P1_2ND_FIX_CHANGELOG.md](P1_2ND_FIX_CHANGELOG.md) | 二轮审计整改改动文件、行为变化、迁移/对账说明与负控记录 |
| [P1_2ND_FIX_TEST_REPORT.md](P1_2ND_FIX_TEST_REPORT.md) | 二轮审计整改测试命令、真实输出、负控证据与未覆盖范围 |
| [docs/DATABASE.md](docs/DATABASE.md) | 22 张表结构、约束/索引、外键级联、审计触发器、迁移与备份恢复 |
| [docs/SECURITY.md](docs/SECURITY.md) | 认证/会话/CSRF/RBAC/锁定/审计/密钥/安全头/容器加固/已知限制 |
| [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) | 镜像 digest、Python/Node 依赖版本、锁文件与升级策略 |
| [docs/SPRINT_1_ACCEPTANCE.md](docs/SPRINT_1_ACCEPTANCE.md) | Sprint 1 测试结果、文件变更清单与验收说明 |
| [docs/DISCOVERY_PROVIDER_GUIDE.md](docs/DISCOVERY_PROVIDER_GUIDE.md) | Sprint 2 发现源（seed/CSV/RSS/搜索 API）配置、配额、错误码与 API 用法 |
| [docs/SPRINT_2_ACCEPTANCE.md](docs/SPRINT_2_ACCEPTANCE.md) | Sprint 2 测试结果、文件变更清单与验收说明 |
| [docs/SCORING_MODEL.md](docs/SCORING_MODEL.md) | Sprint 3 六维评分权重、档位、规则分与 AI 分关系、AI 跳过原因与风险标记 |
| [docs/AUTO_POLICY_INFERENCE.md](docs/AUTO_POLICY_INFERENCE.md) | 机会自动判定说明：免费/互链/自动化政策/申请方式的推断规则、状态含义、人工闸门、真实复评与限制 |
| [docs/RISK_TEST_REPORT.md](docs/RISK_TEST_REPORT.md) | Sprint 3 抓取安全、硬性风控规则、黑名单优先级与端到端验证报告 |
| [docs/SPRINT_3_ACCEPTANCE.md](docs/SPRINT_3_ACCEPTANCE.md) | Sprint 3 测试结果、文件变更清单与验收说明 |
| [docs/OPERATIONS_MANUAL.md](docs/OPERATIONS_MANUAL.md) | Sprint 4 人工操作手册（审核、申请草稿、人工确认与提交证据、域名规则、审计、合规红线） |
| [docs/SPRINT_4_ACCEPTANCE.md](docs/SPRINT_4_ACCEPTANCE.md) | Sprint 4 测试结果、文件变更清单与验收说明 |
| [docs/N8N_WORKFLOW_GUIDE.md](docs/N8N_WORKFLOW_GUIDE.md) | Sprint 5 n8n 工作流启用步骤、6 个工作流说明、验证清单与常见问题 |
| [docs/VERIFICATION_TEST_REPORT.md](docs/VERIFICATION_TEST_REPORT.md) | Sprint 5 外链验证与工作流测试报告 |
| [docs/SPRINT_5_ACCEPTANCE.md](docs/SPRINT_5_ACCEPTANCE.md) | Sprint 5 测试结果、文件变更清单与验收说明 |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Sprint 6 生产部署/回滚运行手册（含 P1–P5 确认项、Caddy/DNS、重启恢复、n8n 可选、故障排查） |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Sprint 6 生产运维手册（巡检、启停、日志、用户与密钥、升级、安全巡检） |
| [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md) | Sprint 6 备份策略、cron 配置、本地/生产恢复演练步骤 |
| [docs/ACCEPTANCE_REPORT.md](docs/ACCEPTANCE_REPORT.md) | Sprint 6 验收报告（交付物、本地验证证据、规格验收对照、待确认项） |
| [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) | Sprint 6 已知问题与限制（生产待办、基础设施/功能限制、验证边界） |
| [docs/LOCAL_DISCOVERY_AND_UI_TRIAL_REPORT.md](docs/LOCAL_DISCOVERY_AND_UI_TRIAL_REPORT.md) | 本地 CSV/RSS 发现源全链路走查与后台体验完善报告（关键词管理、发现任务页面） |
| [docs/evidence/server-preflight-2026-12-15.txt](docs/evidence/server-preflight-2026-12-15.txt) | 服务器只读预检的原始输出证据 |
| [BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md](BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md) | 正式开发规格（需求与验收的最终依据） |

## 目录结构

```text
Backlink Pilot/
├── README.md                      # 本文件
├── .env.example                   # 环境变量模板（复制为 .env 使用，.env 不入库）
├── .env                           # 本地密钥/配置（gitignored，绝不提交）
├── .gitignore
├── docker-compose.yml             # 项目名 backlinkpilot：postgres / api / worker / web（+可选 profiles: n8n）
├── BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md
├── apps/
│   ├── api/                       # FastAPI 后端（app/、tests/、alembic.ini、Dockerfile、requirements.txt）
│   └── web/                       # Next.js 管理后台（src/、tests/、Dockerfile、pnpm-lock.yaml）
├── workers/
│   └── backlink_worker/           # Python Worker（心跳/连接检查、jobs 队列消费：discover_run / fetch_evaluate_opportunity / check_link，内置定时调度 WF-01~06）
├── n8n/
│   └── workflows/                 # n8n 工作流导出 JSON（Sprint 5）
├── database/
│   ├── migrations/                # Alembic 迁移（afcdd1e4197b 首版全表；9c1f4a7b2e10 Sprint 2；c4f8a2d6e910 Sprint 4 申请模板元数据；5d7e9b1c3a20 Sprint 5 外链验证；7b2e4f6a8c10 政策人工核实；8d4e6f8a0b12 登录限速；b1c2d3e4f5a6 工作流执行记录）
│   ├── seeds/                     # 15 条初始关键词 SQL 与示例 seed/CSV/RSS 文件
│   └── schema/                    # 数据库设计（Sprint 2+）
├── deploy/
│   └── caddy/backlinkpilot.caddy.snippet  # Caddy 反向代理追加站点块（待确认后执行）
├── scripts/
│   ├── preflight/server-preflight.sh  # 只读服务器预检脚本
│   ├── local-up.ps1               # 本地一键构建/启动 + 迁移
│   ├── local-down.ps1             # 停止本地 compose（保留数据卷）
│   ├── init-n8n-db.ps1 / .sh      # 初始化 n8n 专用数据库与账号（仅启用 n8n 时执行）
│   ├── check.ps1 / check.sh       # 运行后端/worker/前端全部自动化检查（Windows / 跨平台，Git hooks 与 CI 共用 check.sh）
│   ├── install-git-hooks.ps1/.sh  # 启用仓库内版本化 Git hooks（.githooks）
│   ├── backup-db.ps1 / .sh        # 数据库备份（pg_dump -Fc，校验、保留策略、.env 受限副本）
│   ├── restore-db.ps1 / .sh       # 恢复备份（临时库演练 / 经确认覆盖正式库）
│   ├── deploy-prod.sh             # 生产 9 步部署脚本（需 --confirm，未在服务器执行）
│   ├── rollback.sh                # 应用回滚脚本（仅停/启 BacklinkPilot，记录原因与时间）
│   └── export-images.ps1 / import-images.sh  # 本地构建导出镜像 / 服务器导入镜像
├── data/
│   ├── exports/                   # 导出文件（不入库）
│   └── backups/                   # 备份文件（不入库）
└── docs/
    ├── SERVER_PREFLIGHT_REPORT.md
    ├── ARCHITECTURE.md
    ├── TECH_STACK_DECISIONS.md
    ├── SPRINT_1_PLAN.md
    ├── SPRINT_1_ACCEPTANCE.md
    ├── SPRINT_2_ACCEPTANCE.md
    ├── SPRINT_3_ACCEPTANCE.md
    ├── SPRINT_4_ACCEPTANCE.md
    ├── SPRINT_5_ACCEPTANCE.md
    ├── RUNBOOK.md
    ├── OPERATIONS.md
    ├── BACKUP_RESTORE.md
    ├── ACCEPTANCE_REPORT.md
    ├── KNOWN_ISSUES.md
    ├── DISCOVERY_PROVIDER_GUIDE.md
    ├── N8N_WORKFLOW_GUIDE.md
    ├── VERIFICATION_TEST_REPORT.md
    ├── SCORING_MODEL.md
    ├── RISK_TEST_REPORT.md
    ├── OPERATIONS_MANUAL.md
    ├── DATABASE.md
    ├── SECURITY.md
    ├── DEPENDENCIES.md
    └── evidence/
```

生产部署目录（Sprint 6，经确认后）为 `/opt/backlinkpilot/`，与现有 ShikakuCheck 部署完全独立。

## 本地启动步骤（Windows + Docker Desktop）

> 前置：本机已安装 Docker Desktop（含 `docker compose`），项目根为 `E:\Dev_Program\Backlink Pilot`。无需在本机安装 PostgreSQL，数据库跑在容器里。

### 1) 准备 `.env`（首次）

`.env` 已在本机生成并加入 `.gitignore`；如果丢失，重新从模板创建并替换所有 `CHANGE_ME_*` 占位值（数据库密码、`SECRET_KEY`、`INTERNAL_API_TOKEN`、n8n 密钥等，均使用 32 字符以上随机值；数据库密码避免 `@ : /`）。生成随机值示例：

```powershell
# 生成一个 48 字符随机串，可重复执行多次分别填入 .env
-join ((48..57)+(65..90)+(97..122) | Get-Random -Count 48 | ForEach-Object {[char]$_})
```

> 注意：本地 `.env` 中 `DATABASE_URL` 的主机名是 `postgres`（compose 内部服务名），不要改成 `127.0.0.1`，否则容器内 API/Worker 连不上数据库。

### 2) 启动并执行迁移（本地一键脚本）

```powershell
cd "E:\Dev_Program\Backlink Pilot"
.\scripts\local-up.ps1
```

脚本会：`docker compose up -d --build` → 等待 API `health/ready` → `docker compose exec -T api alembic upgrade head`。

等价的手动命令：

```powershell
docker compose up -d --build
docker compose ps
docker compose exec api alembic upgrade head
```

### 3) 创建首个管理员（密码在终端隐藏输入，不写入 `.env`）

```powershell
docker compose exec api python -m app.cli create-admin --email admin@example.com --display-name 管理员
```

密码要求：至少 12 位，同时包含大写字母、小写字母、数字和特殊字符。创建后首次登录会提示修改密码（`must_change_password=true`）。

其他管理命令：

```powershell
docker compose exec api python -m app.cli reset-password --email admin@example.com
docker compose exec api python -m app.cli unlock-user --email admin@example.com
docker compose exec api python -m app.cli list-users
```

### 4) 访问地址（仅绑定本机 127.0.0.1）

| 服务 | 地址 | 说明 |
|---|---|---|
| 管理后台登录 | http://127.0.0.1:8100/login | Next.js 前端；登录后进入 `/dashboard` |
| 后端 API 健康 | http://127.0.0.1:8101/api/v1/health | 存活探针 |
| 后端依赖健康 | http://127.0.0.1:8101/api/v1/health/ready | 数据库连接检查 |
| OpenAPI 文档 | http://127.0.0.1:8101/api/docs | 仅非生产环境开放 |
| 前端健康检查 | http://127.0.0.1:8100/login | compose healthcheck 使用 |

### 5) 查看状态与停止

```powershell
docker compose ps
docker compose logs -f api
docker compose logs -f worker
docker compose logs -f web
.\scripts\local-down.ps1            # 停止并保留数据库卷
# 危险：清空本地数据库卷（仅在确认不需要本地数据时执行）
# docker compose down -v
```

## 运行自动化测试（本机开发）

> 后端集成测试需要本机可访问的 PostgreSQL（本机开发用 `bp-pg-dev` 容器监听 `127.0.0.1:5432`，测试自动创建并使用 `backlinkpilot_test` 数据库，不会碰 `backlinkpilot` 库）。

```powershell
# 全部检查（后端 pytest + worker 单测 + 前端 typecheck/test/build）
.\scripts\check.ps1

# 或者分开运行
cd apps\api
$env:PYTHONUTF8="1"; $env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m pytest -q

cd ..\..\workers\backlink_worker
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

cd ..\..\apps\web
pnpm typecheck; pnpm test; pnpm build
```

### 本地提交门禁与 GitHub Actions CI

- 一次性启用仓库内版本化的 Git hooks（设置 `core.hooksPath=.githooks`）：

```powershell
.\scripts\install-git-hooks.ps1
# 或 Git Bash：bash scripts/install-git-hooks.sh
```

  - `pre-commit`：运行 `bash scripts/check.sh --fast`（镜像固定、文档链接、后端 pytest、Worker 单测、前端 typecheck/vitest、部署预检负控；跳过 Next.js 构建）。
  - `pre-push`：运行 `bash scripts/check.sh` 全量检查（含 `pnpm build`）。
  - 临时绕过：`git commit --no-verify` / `git push --no-verify`（或 `SKIP_LOCAL_CHECKS=1`）；不建议长期依赖绕过，CI 会再次执行全量检查。
- GitHub Actions（[.github/workflows/ci.yml](.github/workflows/ci.yml)）：在 push 到 `main`、Pull Request 与手动触发时，于 `ubuntu-latest` 运行同一套 `bash scripts/check.sh`。CI 自带固定 digest 的 `postgres:18-alpine` 服务容器、Python 3.13、Node 24 与 pnpm 11.7.0，不依赖本机 `.env`。
- 非 Windows 环境（Linux/macOS/CI）直接运行 `bash scripts/check.sh`；没有 `.venv` 时使用 `python3`（可用 `API_PYTHON` / `WORKER_PYTHON` 覆盖解释器路径）。

如果 `bp-pg-dev` 未运行、需要重新拉起本机开发数据库（不影响 compose 的 `backlinkpilot-postgres`）：

```powershell
docker start bp-pg-dev    # 已有容器直接启动
# 如容器不存在，按 .env 中的 POSTGRES_PASSWORD 重新创建（示例）
# docker run -d --name bp-pg-dev -e POSTGRES_USER=backlinkpilot -e POSTGRES_PASSWORD=<本地密码> -e POSTGRES_DB=backlinkpilot -p 127.0.0.1:5432:5432 postgres:18-alpine
```

## 本地完整端到端走查

本地全链路走查脚本与报告：

- 脚本：`scripts/local_e2e_walkthrough.py`（仅标准库，经 `http://127.0.0.1:8100` Web 代理走查）
- 报告：`docs/LOCAL_E2E_WALKTHROUGH_REPORT.md`

```powershell
# 先确保本地 4 个容器已启动，且 bp-pg-dev 运行（pytest 用）
docker start bp-pg-dev
$env:BP_E2E_PASSWORD='<本地走查管理员密码>'
apps\api\.venv\Scripts\python.exe -u scripts\local_e2e_walkthrough.py
```

脚本覆盖：登录/CSRF→关键词→seed 发现去重→抓取评分→人工核验审核→申请全流程→外链登记/验证→仪表盘/通知/审计→受保护页面与未登录跳转；可重复执行。

### 本地 CSV / RSS 发现源走查

- 脚本：`scripts/local_csv_rss_walkthrough.py`
- 报告：`docs/LOCAL_DISCOVERY_AND_UI_TRIAL_REPORT.md`

```powershell
# 先确保本地 4 个容器已启动
$env:BP_E2E_PASSWORD='<本地走查管理员密码>'
apps\api\.venv\Scripts\python.exe -u scripts\local_csv_rss_walkthrough.py
```

覆盖：空 CSV 负控、示例 CSV 导入/追加新 URL/重复导入幂等、URL 规范化与同轮去重、非法/内网地址跳过、来源证据追溯、RSS 无查询词负控、真实公开 RSS Feed 抓取与关键词过滤。

脚本默认使用 AWS Training and Certification 官方博客 RSS（与 ShikakuCheck 主题相关）；如需换源用 `--rss-feed <URL>`，离线或外部 Feed 临时故障时可加 `--skip-rss`。

### 后台常用操作入口（本地）

- 关键词管理：`http://127.0.0.1:8100/keywords`（新增/编辑/启停/删除关键词，配置语言、国家、分类、运行频率与优先级）
- 发现任务：`http://127.0.0.1:8100/discovery`（种子 URL / CSV 导入 / RSS 订阅；查看任务状态、统计、warnings 与 RSS Feed 明细）
- 工作流调度：`http://127.0.0.1:8100/workflows`（WF-01~06 下次/最近执行时间、成功/失败状态与失败原因；operator/admin 可人工补跑，写入审计）

## Docker 部署结构（本地与后续生产共用）

- Compose 项目名：`backlinkpilot`；容器：`backlinkpilot-postgres`、`backlinkpilot-api`、`backlinkpilot-worker`、`backlinkpilot-web`。
- 网络：`backlinkpilot_net`（应用网，可出网）+ `backlinkpilot_data`（`internal: true`，仅 postgres/api/worker）。
- 端口：仅 `127.0.0.1:8100`（web）、`127.0.0.1:8101`（api）映射到宿主机；数据库无宿主机端口。
- 资源限额：单服务默认 0.5 CPU / 256MB（`.env` 可调，生产前复核以适配 2GB 共享服务器）。
- 容器：非 root、`no-new-privileges`、api/worker/web 只读根文件系统 + 必要 tmpfs、JSON 日志 `10m × 3`。
- 数据库迁移不随容器启动自动执行，必须显式运行 `alembic upgrade head`。

## 重新运行服务器只读预检

脚本 `scripts/preflight/server-preflight.sh` 只读，不修改任何配置、不重启服务、不安装软件、不输出密钥。在项目根目录的 PowerShell 中执行（需要能 SSH 登录服务器；把 `<服务器IP>` 换成实际地址）：

```powershell
Get-Content .\scripts\preflight\server-preflight.sh -Raw -Encoding UTF8 | ssh root@<服务器IP> 'bash -s' > .\docs\evidence\server-preflight-$(Get-Date -Format yyyy-MM-dd).txt 2>&1
```

本次 Sprint 0 的原始证据已保存到 `docs/evidence/server-preflight-2026-12-15.txt`。

## Sprint 路线图

| Sprint | 内容 | 状态 |
|---|---|---|
| Sprint 0 | 仓库与服务器只读预检、架构与选型文档 | ✅ 已完成 |
| Sprint 1 | 基础工程、Docker Compose、PostgreSQL schema + Alembic、认证/角色/审计、health checks | ✅ 已完成（本地验证，待用户验收） |
| Sprint 2 | 机会发现与去重（seed/CSV/RSS 先行，搜索 API 适配层按预算闸门关闭） | ✅ 已完成（本地验证，待用户验收） |
| Sprint 3 | 抓取、硬性风控、规则/AI 评分 | ✅ 已完成（本地验证，待用户验收） |
| Sprint 4 | 人工审核后台与申请管理 | ✅ 已完成（本地验证，待用户验收） |
| Sprint 5 | 外链验证与 n8n 工作流 | ✅ 已完成（本地验证，待用户验收） |
| Sprint 6 | 生产 Compose、备份/恢复脚本、部署/回滚脚本、Caddy 建议、运维手册与验收报告 | 🟡 本地部分已完成；生产部署/DNS/Caddy/重启/生产恢复演练待用户确认 P1–P5 后执行 |

每个 Sprint 结束都会提供：测试结果、文件变更清单、验收说明。所有生产环境操作单独说明风险并等待用户确认。

## 说明

- 本地开发默认 `APP_ENV=development`、`COOKIE_SECURE=false`（HTTP）；生产必须 `APP_ENV=production`、`COOKIE_SECURE=true`、HTTPS 与子域名（按 `docs/RUNBOOK.md` 经确认后配置）。
- 镜像标签：`docker-compose.yml` 中 api/worker/web 使用 `backlinkpilot-*:${IMAGE_TAG:-1.0.0}`，发布版本号 **1.0.0**；`.env.example` 第 15 节已提供 `IMAGE_TAG=1.0.0`。
- 文档中涉及的 API 价格、条款、配额以官方最新信息为准，实施前再次核对。
