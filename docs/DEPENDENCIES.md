# 依赖与版本说明（DEPENDENCIES.md）

> 适用版本：BacklinkPilot V1.0（2026-12-17 二轮审计同步；初版 2026-12-15）
> 原则：运行时依赖全部锁定版本；镜像使用 `版本标签@sha256:digest` 固定；升级需单独评审、更新本表与 `scripts/check_image_pins.py` 并回归测试。

## 1. 基础运行环境

| 组件 | 本地/开发 | 容器镜像（compose/Dockerfile 中固定引用） | 镜像 digest |
|---|---|---|---|
| PostgreSQL | 18（dev 容器 `bp-pg-dev`，`127.0.0.1:5432`） | `postgres:18-alpine@sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58` | `sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58` |
| Python（API/Worker） | 3.13.13 | `python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7` | `sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7` |
| Node.js（Web 构建/运行） | v24.14.0 | `node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4` | `sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4` |
| pnpm | 11.7.0 | 构建阶段 `corepack prepare pnpm@11.7.0` | — |
| uv | 本机 uv（管理 Python 锁文件与虚拟环境） | 不进入运行镜像 | — |
| Docker / Compose | Docker 29.9.2（Docker Desktop）/ Compose v5.6.1 | — | — |
| n8n（可选 profile，默认关闭） | — | `${N8N_IMAGE:-}`（无默认值；启用前必须设为已验证版本并固定 digest，禁止 `:latest`） | 启用前另行记录 |

> `docker-compose.yml` 与 `apps/api/Dockerfile`、`apps/web/Dockerfile` 已以 `标签@sha256:...` 形式固定上述三个基础镜像（P2-08）；`scripts/check_image_pins.py`（已接入 `scripts/check.ps1`）校验固定状态并拒绝 n8n 的未固定默认镜像。升级时必须同步更新本表、compose/Dockerfile 与校验脚本。

## 2. 后端 API（`apps/api`）

- 锁文件：`apps/api/uv.lock`（由 uv 生成）；容器安装用：`apps/api/requirements.txt`（由 `uv export` 生成的精确版本清单）。
- 主要运行时依赖（`apps/api/requirements.txt` 全量固定）：

| 包 | 版本 | 用途 |
|---|---|---|
| fastapi | 0.168.1 | Web API 框架 |
| starlette | 1.10.0 | ASGI 工具（FastAPI 依赖） |
| uvicorn | 0.57.0 | ASGI 服务器（含 uvloop/httptools/watchfiles/websockets） |
| sqlalchemy | 2.1.10 | ORM / 数据库访问 |
| alembic | 1.20.1 | 数据库迁移 |
| psycopg / psycopg-binary | 3.3.10 | PostgreSQL 驱动 |
| pydantic | 2.14.4 | 数据校验 |
| pydantic-settings | 2.16.4 | 环境变量配置加载 |
| argon2-cffi | 25.1.0 | Argon2id 密码哈希 |
| email-validator | 2.4.0 | 邮箱格式校验 |
| httpx | 0.29.0 | 发现源 HTTP 客户端（RSS/搜索 API，Sprint 2 起为运行时依赖）；传递依赖 httpcore 1.0.9、certifi 2026.11.20 |
| python-dotenv | 1.2.4 | `.env` 读取 |
| fastapi 传递依赖 | annotated-doc 0.0.7、annotated-types 0.8.0、anyio 4.16.0、cffi 2.1.1、click 8.5.1、dnspython 2.9.2、h11 0.16.0、httptools 0.9.0、idna 3.22、mako 1.4.3、markupsafe 3.0.4、opentelemetry-api 1.46.1、pycparser 3.12、pydantic-core 2.50.5、pyyaml 6.0.5、typing-extensions 4.16.0、typing-inspection 0.4.5、tzdata 2026.6 (win32)、uvloop 0.24.0 (非 win32)、watchfiles 1.3.0、websockets 17.4 | 间接依赖 |

- 开发/测试依赖（仅在 `apps/api/.venv`，不进容器）：pytest 9.2.0 等（以 `uv.lock` 为准；httpx 已同时作为运行时依赖）。
- 容器入口：`uvicorn app.main:app --host 0.0.0.0 --port 8101 --no-proxy-headers`。不启用 `--proxy-headers` / `--forwarded-allow-ips`；客户端来源 IP 仅在 FastAPI 应用层按 `TRUSTED_PROXIES` 与真实 TCP 对端解析（见 SECURITY.md）。

## 3. Worker（`workers/backlink_worker`）

- 锁文件：`workers/backlink_worker/uv.lock`；容器安装用：`workers/backlink_worker/requirements.txt`。
- 运行时依赖：`psycopg==3.3.10`、`psycopg-binary==3.3.10`、`tzdata==2026.6`（仅 win32 条件标记）。
- Worker 当前能力（2026-12-17）：配置校验、数据库连接检查、心跳写入（`app_settings` 的 `worker.heartbeat`）；通过 `jobs` 表 `FOR UPDATE SKIP LOCKED` 领取 `discover_run`、`fetch_evaluate_opportunity`、`check_link` 任务，使用标准库 `urllib` 调用 API 内部端点（`X-Internal-Token`），支持指数退避重试与失败记录；内置调度器默认每 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 秒检查并执行 WF-01~06（槽位幂等、窗口内补跑、失败通知），旧变量 `LINK_SCHEDULER_INTERVAL_SECONDS` 仅兼容回退并打印弃用告警（生产要求新变量显式为 60）。业务实现仍集中在 API：Worker 仍**不直接**抓取页面、调用 AI、执行外链验证或外部提交。
- 单测：Python 标准库 `unittest`，22 个用例（配置与调度变量、心跳、任务重试退避、内部调用返回码与可重试判定、工作流调度/补跑/失败隔离），不依赖额外测试包。

## 4. 前端（`apps/web`）

- 锁文件：`apps/web/pnpm-lock.yaml`。

| 包 | 版本 | 用途 |
|---|---|---|
| next | 16.5.1 | App Router / standalone 输出 / rewrite 代理 |
| react / react-dom | 19.3.1 | UI 运行时 |
| tailwindcss / @tailwindcss/postcss | ^4.3.5（锁定见 pnpm-lock.yaml） | 样式 |
| typescript | ~5.9.x（锁定见 pnpm-lock.yaml） | 类型检查 |
| vitest | ^5.1.2（锁定见 pnpm-lock.yaml） | 前端单元测试 |
| @types/node / @types/react / @types/react-dom | ^24 / ^19.3 / ^19.3（锁定见 pnpm-lock.yaml） | 类型声明 |

- 构建输出：`.next/standalone`，运行阶段仅复制 standalone、`.next/static`、`public`，以非 root 用户 `nextjs(1001)` 启动 `node server.js`。
- 构建参数 `NPM_REGISTRY`（compose 中读取同名环境变量）默认 `https://registry.npmjs.org/`；国内网络可在 `.env` 设为 `https://registry.npmmirror.com` 加速镜像构建（不改变锁文件与依赖版本）。
- 注意：`next.config.ts` 的 rewrite 目标由构建时 `API_INTERNAL_URL` 决定（默认 `http://api:8101`）；若更换地址需重新构建镜像。

## 5. 常见维护命令

```powershell
# 后端：重新锁定并导出容器依赖清单（在仓库根执行）
cd apps\api
uv lock
uv export --project . --frozen --no-dev --no-emit-project --no-hashes --format requirements-txt -o requirements.txt

# Worker：重新锁定并导出
cd workers\backlink_worker
uv lock
uv export --project . --frozen --no-dev --no-emit-project --no-hashes --format requirements-txt -o requirements.txt

# 前端：更新锁文件并回归
cd apps\web
pnpm install
pnpm typecheck; pnpm test; pnpm build
```

## 6. 升级与安全策略

- 补丁/次版本升级前先读 release notes，确认无破坏性变更。
- 升级后必须重跑：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`（或跨平台的 `bash scripts/check.sh`，GitHub Actions CI 与本地 Git hooks 也运行它；含镜像固定检查、文档链接、后端 pytest、Worker 22 项单测、前端类型检查/16 项单测/Next 构建）、`docker compose --env-file .env.example config -q`，以及 Docker 可用环境下的 `docker compose up --build` 全栈冒烟。
- 涉及安全公告的依赖（FastAPI/Starlette/SQLAlchemy/Argon2/Next.js/Postgres 镜像）优先评估并单独提交，不同 Sprint 功能混在一起。
- 不引入付费/闭源运行依赖；不引入浏览器渲染（`ALLOW_PLAYWRIGHT=false`）。
