# SPRINT_1_PLAN — BacklinkPilot V1.0 基础工程与安全底座

> 状态：**计划中，尚未获得执行确认**。需用户确认 D8 后才开始。
> 目标周期：约 1–2 个工作日（取决于本机 Docker Desktop 是否修复）。
> 范围依据：规格书 14 节 Sprint 1 与 `docs/ARCHITECTURE.md`。

---

## 1. Sprint 1 目标

搭建一个**可启动、可迁移、可登录、可审计、可测试**的最小工程底座：

1. 后端基础工程 `apps/api`（FastAPI + SQLAlchemy 2 + Alembic + Pydantic v2）。
2. 前端基础工程 `apps/web`（Next.js App Router + TypeScript + Tailwind），提供登录页与受保护的空壳后台。
3. Worker 骨架 `workers/backlink_worker`（只含启动、配置读取、健康心跳，**不实现发现/抓取/AI/验证业务**）。
4. Docker Compose（项目 `backlinkpilot`）本地一键启动：`postgres`、`api`、`worker`、`web`；全部健康检查；端口仅绑 `127.0.0.1`。
5. 数据库 schema（核心 9 表 + 认证/审计/支撑表）首版 Alembic 迁移，在空库上 `upgrade head` 成功，可 downgrade/再 upgrade。
6. 认证、会话、CSRF、RBAC（admin/operator/viewer）、登录失败锁定、审计日志。
7. `/api/v1/health` 与 `/api/v1/health/ready`。
8. 自动化测试 + 测试说明。
9. 文档：`docs/DATABASE.md`、`docs/SECURITY.md`、`docs/DEPENDENCIES.md`，更新 README 本地启动步骤。

**明确不做**：关键词/发现源/RSS/搜索、页面抓取、AI 评估、审核/提交/外链验证业务、n8n 工作流、任何生产服务器改动、任何真实外部 API 调用、任何付费 API 购买/启用。

---

## 2. 交付物清单

### 2.1 后端 `apps/api`

```text
apps/api/
├── pyproject.toml / requirements.txt / uv.lock
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/0001_initial_schema.py
├── app/
│   ├── main.py                 # FastAPI app、路由挂载、异常处理
│   ├── config.py               # pydantic-settings，fail-fast 校验占位密钥
│   ├── db.py                   # engine/session
│   ├── security.py             # Argon2id、会话 token 生成/哈希、CSRF
│   ├── deps.py                 # 当前用户、角色校验、CSRF 校验
│   ├── audit.py                # 审计写入 helper
│   ├── models/                 # SQLAlchemy 模型（按表分组）
│   ├── schemas/                # Pydantic 模型
│   ├── routers/
│   │   ├── health.py           # /health、/health/ready
│   │   ├── auth.py             # login/logout/me/change-password
│   │   └── users.py            # 用户 CRUD（admin）
│   └── cli.py                  # create-admin、reset-password、seed-demo（可选）
├── tests/
│   ├── unit/                   # 密码哈希、session token、RBAC、配置校验
│   ├── integration/            # 真实 PostgreSQL：迁移、登录、锁定、CSRF、RBAC、审计
│   └── conftest.py
└── Dockerfile
```

### 2.2 前端 `apps/web`

```text
apps/web/
├── package.json / pnpm-lock.yaml / tsconfig.json / next.config.ts
├── src/app/
│   ├── layout.tsx
│   ├── globals.css
│   ├── page.tsx                # 重定向登录/仪表盘占位
│   ├── login/page.tsx          # 登录表单
│   ├── (protected)/
│   │   ├── layout.tsx          # 会话校验（服务端），未登录跳登录
│   │   └── dashboard/page.tsx  # 空壳后台：显示当前用户、退出、修改密码
│   └── api/...                 # 仅 Next.js rewrite 配置，不写业务 API 路由
├── src/lib/                    # API 客户端、类型、Zod schema
├── src/components/             # 最小 UI 组件
├── tests/                      # Vitest 单元（若时间不足，至少类型检查 + 1 个工具函数测试）
└── Dockerfile（多阶段、standalone）
```

### 2.3 Worker `workers/backlink_worker`

```text
workers/backlink_worker/
├── pyproject.toml / requirements.txt / uv.lock
├── backlink_worker/
│   ├── __init__.py
│   ├── main.py                 # 读配置、连接检查、主循环（Sprint 1 只循环心跳/空闲）
│   └── health.py               # 写入/更新心跳（可选 app_settings 或内存日志）
└── Dockerfile
```

### 2.4 根目录/运维

- `docker-compose.yml`（Sprint 1 起）：postgres、api、worker、web；可选 `n8n` 占位不启用（或 Sprint 5 再加）。
- `scripts/local-up.sh` / `scripts/local-down.sh`（Windows 用 PowerShell 说明 + 跨平台 compose 命令）。
- `scripts/check.sh`（或 Makefile）：lint/typecheck/test 汇总。
- `database/seed.sql` 或 CLI 说明；**不在仓库中放初始密码**。
- `.env.example` 已存在，Sprint 1 如新增变量同步更新。

### 2.5 文档

- `docs/DATABASE.md`：全表字段、枚举、索引、级联、迁移/回滚、备份恢复说明。
- `docs/SECURITY.md`：认证/会话/CSRF/RBAC/锁定/审计/密钥/依赖/安全头/数据保留。
- `docs/DEPENDENCIES.md`：镜像 digest、Python/Node 依赖 lock 说明、版本。
- `README.md`：更新本地启动、初始化管理员、测试运行步骤。

---

## 3. 数据库迁移内容（0001_initial_schema）

包含 `docs/ARCHITECTURE.md` 第 5 节全部表：

- 核心：`domains`、`opportunities`、`discovery_runs`、`submissions`、`backlinks`、`link_checks`、`blacklist_domains`、`whitelist_domains`、`audit_logs`、`jobs`。
- 支撑：`users`、`user_sessions`、`keywords`、`discovery_run_items`、`page_snapshots`、`ai_evaluations`、`submission_revisions`、`external_api_usage`、`notification_logs`、`app_settings`。
- 枚举用 `TEXT + CHECK`；UUID 主键 `gen_random_uuid()`（PostgreSQL 18 内置 `pgcrypto`/核心函数可用，迁移中显式 `CREATE EXTENSION IF NOT EXISTS pgcrypto`）；TIMESTAMPTZ；JSONB；外键与索引。
- 迁移测试：空库 `alembic upgrade head`；`alembic downgrade base`；再 `upgrade head`；用 `psql \d+`/information_schema 校验表与索引存在；检查 `opportunities.normalized_url` 唯一索引、`domains.domain` 唯一索引、`jobs(status, scheduled_at)` 索引。

---

## 4. 认证与会话（实现细节）

- `POST /api/v1/auth/login`：邮箱小写化 + 密码 → 校验 Argon2id；失败 5 次锁 15 分钟（`failed_login_count`/`locked_until`）；成功清零计数、写入 `last_login_at`、创建会话。
- 会话 token：`secrets.token_urlsafe(32)`；DB 存 SHA-256；Cookie 名 `bp_session`，`HttpOnly`、`SameSite=Lax`、`Secure`（生产）、`Path=/`、Max-Age 12h；服务端空闲 60min 过期。
- CSRF：会话创建时生成 `csrf_secret`；响应 `GET /auth/me` 返回 CSRF token（或独立 Cookie 非 HttpOnly + 请求头双提交，二选一并写进 SECURITY.md；推荐：登录响应下发 `bp_csrf` 非 HttpOnly Cookie，写请求要求 `X-CSRF-Token` 等于该值且等于 DB 中哈希对应值）。
- 写请求（POST/PUT/PATCH/DELETE）必须通过会话认证 + CSRF；内部路由（本 Sprint 不实现业务，仅保留路径约定）用 `X-Internal-Token`。
- 角色依赖 `require_role("admin"|"operator"|"viewer")`；`admin` 可创建/禁用用户、改角色；禁用用户或改密码吊销其所有会话。
- 所有登录成功/失败/锁定、登出、用户管理写 `audit_logs`。
- CLI `python -m app.cli create-admin --email ...`：交互式输入密码（隐藏）并校验强度（≥12 字符），首次登录 `must_change_password=true`；不使用 `.env` 初始密码。
- 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: same-origin`、基础 CSP（Next.js 侧与 API 侧分别设置，允许自身资源，不引入外部脚本）。

---

## 5. 本地运行（Sprint 1 完成后目标流程）

1. 安装/修复 Docker Desktop；确认 `docker info` 正常。
2. 复制 `.env.example` 为 `.env`，生成随机 `APP_SECRET_KEY`、`INTERNAL_API_TOKEN`、数据库密码（文档给出 PowerShell 生成命令）。
3. `docker compose up -d --build`。
4. 查看健康：`docker compose ps` 全部 healthy；`curl http://127.0.0.1:8101/api/v1/health`、`/health/ready`。
5. 创建管理员：`docker compose exec api python -m app.cli create-admin --email you@example.com`。
6. 浏览器打开 `http://127.0.0.1:8100`，登录、改密、退出。
7. `scripts/check.sh` 或 compose 内跑测试：后端 pytest；前端 typecheck + vitest。

---

## 6. WBS 与验收标准

| 编号 | 任务 | 产出 | 验收（可验证） | 预计 |
|---|---|---|---|---|
| S1-1 | 仓库初始化与目录/配置约定 | 本地 git 仓库、lockfile 策略、`.env` 清单 | `git status` 干净；`.env` 不入库；无密钥 | 0.25d |
| S1-2 | 后端骨架（config/db/health/异常/日志） | FastAPI 可启动，`/health` 200、`/health/ready` 在 DB 可用时 200/不可用时 503 | 单元 + 本地运行 | 0.5d |
| S1-3 | 数据库模型与 0001 迁移 | 全部表/索引/约束；Alembic upgrade/downgrade/upgrade | 真实 PostgreSQL 18 空库验证 | 0.75d |
| S1-4 | 认证/会话/CSRF/RBAC/锁定/审计 | auth/users 接口 + CLI create-admin | 集成测试覆盖正反例 | 1d |
| S1-5 | PostgreSQL 集成测试基础设施 | conftest（真实 DB、事务隔离/清库）、pytest 测试集 | `pytest` 通过并报告用例数 | 0.5d |
| S1-6 | 前端骨架（登录/受保护壳/反代） | Next.js 构建通过、登录/退出/受保护跳转 | 手动 + 测试 | 0.75d |
| S1-7 | Worker 骨架 | 容器启动、读配置、连接检查、心跳日志 | compose 中健康运行 | 0.25d |
| S1-8 | Docker Compose 与 Dockerfile | 4 服务可启动、healthy、限额、日志限制、端口仅 127.0.0.1 | compose 配置校验 + 实机/本地 smoke | 0.5d |
| S1-9 | 文档 | DATABASE.md、SECURITY.md、DEPENDENCIES.md、README 更新 | 对照实现逐项核验 | 0.5d |
| S1-10 | 收尾验收 | 测试报告、文件变更清单、验收说明 | 全部验收项通过 | 0.25d |

---

## 7. 测试矩阵

### 7.1 单元测试（不依赖数据库）

- 密码哈希：同密码不同盐、verify 正确/错误。
- 会话 token：生成唯一、存储只存哈希、过期判断。
- CSRF 校验逻辑：相等/不相等/缺失。
- RBAC 依赖：viewer 不能写、operator 不能管理用户、admin 可以。
- 配置加载：占位密钥/空值 fail-fast；布尔开关默认 false；资源限额/预算默认值正确。
- 健康响应结构。

### 7.2 集成测试（真实 PostgreSQL 18，独立测试库）

- 空库 `alembic upgrade head` 成功，所有表/关键索引存在；`downgrade base` 后 `upgrade head` 成功。
- 登录成功：写会话 + 审计；Cookie 属性（HttpOnly/SameSite/Path）。
- 登录失败 5 次锁定，正确密码在锁定期内仍拒绝；锁定写审计。
- 未登录访问受保护接口 → 401；缺 CSRF → 403。
- 角色越权 → 403（operator 调 admin 接口、viewer 调批准/写接口）。
- 管理员创建用户/禁用用户 → 禁用后旧会话立即失效。
- 审计日志只增（应用层无更新/删除接口）并记录 actor/action/entity/ip。
- `/health/ready` 数据库不可用时 503（可停连接/错误配置模拟）。

### 7.3 容器/端到端 smoke（依赖本机 Docker 修复）

- `docker compose config` 静态校验通过（现在即可做）。
- `docker compose up -d --build` 后 4 服务 healthy。
- 浏览器（或 curl）走登录 → 受保护页面 → 退出流程；验证 API 不直接暴露公网（宿主只绑 127.0.0.1）。

---

## 8. 已知阻塞与处理方式

**阻塞：本机 Docker Desktop 无法启动**（`docker info` 报 `Docker Desktop is unable to start`）。这影响 Sprint 1 的「容器构建与 compose 实跑」验收。

处理方案（按推荐顺序）：

1. **先修复 Docker Desktop（推荐）**：用户按 README 附录步骤（重启 Docker Desktop/WSL、检查虚拟化、必要时重装）+ 我远程协助排查；修复后按完整验收执行。
2. 若短期无法修复：先完成所有代码、单元测试、`docker compose config` 静态校验；集成测试需要可用 PostgreSQL（可选临时方案：本机安装 PostgreSQL 服务或用现有服务器新建独立测试库——**需要用户明确同意，且不碰生产库**）。容器验收在 Docker 恢复后补做，并在交付说明中明确标注「容器层验收待补」。
3. 不接受在未真实执行的情况下声称「compose 已通过」。

---

## 9. 规格书 Sprint 1 验收项映射

| 规格书 Sprint 1 验收项 | 本次验证方式 |
|---|---|
| 项目工程可正常启动 | 后端 pytest + uvicorn 启动；前端 `pnpm build`/start；Docker Desktop 修复后 compose 全服务 healthy |
| PostgreSQL 迁移可执行 | 真实 PostgreSQL 18 空库 upgrade/downgrade/upgrade 日志 |
| 登录认证和权限控制可用 | 集成测试：登录/失败锁定/CSRF/401/403/RBAC |
| 审计日志正常写入 | 集成测试检查 `audit_logs` 记录 + 只增约束 |

---

## 10. 风险与控制

| 风险 | 控制 |
|---|---|
| 本地 Docker 不可用 | 优先修复；否则先做代码/单测/静态校验，容器验收延后并标注 |
| 首次拉取镜像慢/超时 | 使用可用镜像 tag；记录 digest；不在生产拉未验证镜像 |
| Next.js 版本/依赖 API 变化 | 锁定版本；Sprint 1 以实际安装版本为准并更新 `DEPENDENCIES.md` |
| 迁移写错难以回滚 | 只建新库测试；保留 downgrade；不碰任何生产库 |
| 密钥误入库 | `.gitignore` 已排除 `.env`；提交前检查；`.env.example` 仅占位 |
| 范围膨胀（提前做发现/抓取/AI） | 严格按本计划「不做」清单；不调用任何外部 API |
| Cookie 在本地 HTTP 下 Secure 导致无法登录 | `COOKIE_SECURE` 配置：本地默认按环境（生产必须 true，开发可 false），写进 `SECURITY.md` |

---

## 11. 回滚

- 代码未部署生产，回滚=丢弃分支/提交；不影响任何现有服务。
- 本地数据：`docker compose down`（**不加 `-v`**，保留数据卷）；需要重置时单独说明命令并确认。

---

## 12. 预计工期与需要用户确认的事项

- 预计：1–2 个工作日（其中 Docker Desktop 修复时间另计）。
- **进入 Sprint 1 前需要确认（预检 D8）**：授权开始 Sprint 1；同意在本机修复/使用 Docker Desktop；若 Docker 短期不可用，是否接受「代码+单测+静态校验先行，容器验收后补」以及是否需要本机临时 PostgreSQL 方案。
- 其他不影响 Sprint 1 启动的待确认项：D1/D9（内存/n8n）、D3（搜索预算）、D4（AI 预算）、D5（通知）、D2（子域名，Sprint 6 前确认即可）、D7（私有远端仓库）。