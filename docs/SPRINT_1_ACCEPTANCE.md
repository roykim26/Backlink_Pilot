# Sprint 1 验收说明（SPRINT_1_ACCEPTANCE.md）

> 版本：V1.0 · Sprint 1 · 2026-12-15
> 范围：基础工程、Docker Compose、PostgreSQL 全表首版迁移、认证/会话/CSRF/RBAC/锁定/审计、health/ready、自动化测试与文档。
> 环境：本机 Windows + Docker Desktop；**未触碰生产服务器、未重启任何现有服务、未开放公网端口、未购买或启用任何付费 API**。

## 1. 交付结论

Sprint 1 全部计划项已完成并在本机真实容器栈中验证通过：

- 4 个容器（`backlinkpilot-postgres`、`backlinkpilot-api`、`backlinkpilot-worker`、`backlinkpilot-web`）均已构建并运行，健康检查全部 `healthy`。
- 数据库 20 张表通过 Alembic 首版迁移创建；空库 `upgrade head → downgrade base → upgrade head` 验证通过。
- 认证、会话、CSRF、RBAC、登录失败锁定、会话吊销、审计日志（含不可篡改触发器）、用户管理、修改密码、CLI 管理命令均可用。
- 管理后台 `/login`、`/dashboard`（未登录重定向、登录后 SSR 展示）与 API 同源代理验证通过。
- 自动化测试全部通过（见第 2 节）。

## 2. 测试结果汇总（2026-12-15）

| 测试项 | 命令 | 结果 |
|---|---|---|
| 后端自动化测试 | 在 `apps/api`：`.venv\Scripts\python.exe -m pytest -q` | **39 passed**（1 条 Starlette/httpx 弃用警告，不影响功能） |
| Worker 单元测试 | 在 `workers/backlink_worker`：`.venv\Scripts\python.exe -m unittest discover -s tests -v` | **Ran 5 tests — OK** |
| 前端类型检查 | 在 `apps/web`：`pnpm typecheck`（`tsc --noEmit`） | **退出码 0** |
| 前端单元测试 | 在 `apps/web`：`pnpm test`（vitest） | **6 passed (6)** |
| 前端生产构建 | 在 `apps/web`：`pnpm build`（Next.js 16.5.1） | **退出码 0**，路由 `/`、`/dashboard`、`/login` 生成成功 |
| 一键检查脚本 | 项目根：`.\scripts\check.ps1` | **全部检查通过，退出码 0** |
| 容器镜像构建 | `docker compose build` | api / worker / web 镜像均构建成功（`1.0.0`） |
| 镜像与编排配置 | `docker compose config --quiet` | **退出码 0** |
| 数据库迁移 | 容器内 `alembic upgrade head`、`downgrade base`、`upgrade head` | **全部成功**，`current = afcdd1e4197b (head)` |
| 运行栈健康 | `docker compose ps` | 4 服务全部 **healthy** |
| API 存活/就绪 | `GET http://127.0.0.1:8101/api/v1/health`、`/api/v1/health/ready` | `{"status":"ok",...}`、`{"status":"ready","checks":{"database":"ok"}}` |
| Worker 心跳 | 查询 `app_settings` 中 `worker.heartbeat` | 存在记录：`status=ok`、`worker_version=1.0.0`、周期性更新 |
| HTTP 冒烟测试 | `scripts/smoke_test.py --base-url http://127.0.0.1:8101 --email ... --password ...` | **SMOKE OK**（15 项检查全部通过，详见第 3 节） |
| Web 页面与代理 | `curl http://127.0.0.1:8100/login`、`/dashboard`、`/api/v1/health` | `/login` 200；未登录 `/dashboard` 307→`/login`；代理健康检查 200；携带登录 Cookie 访问 `/dashboard` 200 |

### 2.1 后端测试覆盖（39 个用例）

- `test_config.py`：配置校验（密钥长度/占位符、生产 Cookie Secure、禁止自动提交/注册/邮件开关、付费预算约束等）。
- `test_security.py`：Argon2id 哈希/校验、密码强度规则（长度/字符种类/常见密码）、令牌生成、哈希与常量时间比较。
- `test_health.py`：`/api/v1/health`、`/health/ready` 正常与数据库异常路径、安全响应头。
- `test_auth.py`：登录成功/失败、未知邮箱统一错误、5 次失败锁定 15 分钟、锁定返回 429、Cookie 属性、`/auth/me`、会话过期/吊销、修改密码后会话失效与 Cookie 轮换、CSRF 缺失/错误、登出。
- `test_users.py`：管理员创建用户（含临时密码与 `must_change_password`）、更新用户、禁用用户、重置密码吊销会话、最后一个管理员保护、普通用户（operator/viewer）访问管理接口被拒、审计日志查询与过滤。
- `test_migrations.py`：表数量与关键列、唯一约束、索引、`submissions` 提交审批/证据 CHECK、外键删除策略、审计日志触发器防改防删与 `actor_id` SET NULL 例外。

### 2.2 真实容器冒烟测试（scripts/smoke_test.py）

在运行中的 compose 栈上以真实 HTTP 请求验证（不输出密码/令牌）：

1. `GET /api/v1/health` → 200 `ok`；`GET /api/v1/health/ready` → 200 `database ok`。
2. 管理员登录 → 200，下发 `bp_session` 与 `bp_csrf` Cookie，`Set-Cookie` 含 `HttpOnly`。
3. `GET /api/v1/auth/me` → 200。
4. 无 CSRF 头登出 → 403 `CSRF_INVALID`；错误 CSRF 头登出 → 403。
5. 管理员查询审计日志 → 200；创建临时 viewer 账号 → 201；禁用该账号 → 200；被禁用账号登录 → 401。
6. 审计日志按 `action=login_success` 过滤存在记录。
7. 携带正确 CSRF 登出成功；登出后 `/auth/me` → 401。

## 3. 文件变更清单

### 3.1 新增/修改文件（按目录）

| 路径 | 说明 |
|---|---|
| `apps/api/app/__init__.py` | 版本声明 |
| `apps/api/app/config.py` | `Settings`（环境变量、启动强校验） |
| `apps/api/app/db.py` | SQLAlchemy engine / session / `get_db` |
| `apps/api/app/errors.py` | 统一 `AppError` |
| `apps/api/app/security.py` | Argon2id、密码强度、令牌与哈希 |
| `apps/api/app/deps.py` | 会话认证、CSRF 校验、RBAC 依赖、客户端 IP |
| `apps/api/app/audit.py` | 审计写入 helper |
| `apps/api/app/schemas.py` | Pydantic 请求/响应模型 |
| `apps/api/app/models/__init__.py` | SQLAlchemy Base 与 20 张表模型 |
| `apps/api/app/routers/health.py` | `/api/v1/health`、`/api/v1/health/ready` 及根别名 |
| `apps/api/app/routers/auth.py` | 登录、登出、me、修改密码 |
| `apps/api/app/routers/users.py` | 管理员用户管理 |
| `apps/api/app/routers/audit_logs.py` | 管理员审计日志查询 |
| `apps/api/app/main.py` | `create_app()`、中间件/安全头、错误处理、请求 ID |
| `apps/api/app/cli.py` | `create-admin` / `reset-password` / `unlock-user` / `list-users` |
| `apps/api/alembic.ini` | Alembic 配置（指向 `database/migrations`） |
| `apps/api/pyproject.toml`、`apps/api/uv.lock`、`apps/api/requirements.txt` | 后端依赖与锁定 |
| `apps/api/Dockerfile`、`.dockerignore` | 后端镜像（非 root、python:3.13-slim） |
| `apps/api/tests/`（8 个文件） | 39 个自动化测试 |
| `apps/web/package.json`、`pnpm-lock.yaml`、`next.config.ts`、`tsconfig.json`、`postcss.config.mjs`、`vitest.config.ts`、`next-env.d.ts` | 前端工程配置 |
| `apps/web/src/`（布局、`/login`、受保护布局、`/dashboard`、组件与 API 客户端） | 管理后台首版界面（登录/仪表盘空壳/修改密码/退出） |
| `apps/web/tests/validation.test.ts` | 前端校验单元测试（6 个用例） |
| `apps/web/Dockerfile`、`.dockerignore`、`public/.gitkeep` | 前端多阶段镜像（standalone、非 root、`NPM_REGISTRY` 可配置） |
| `workers/backlink_worker/backlink_worker/`（`config.py`、`db.py`、`health.py`、`main.py` 等） | Worker 骨架（配置校验、连接检查、心跳、优雅退出） |
| `workers/backlink_worker/tests/test_worker_basics.py`、`pyproject.toml`、`uv.lock`、`requirements.txt`、`Dockerfile`、`.dockerignore` | Worker 测试与镜像 |
| `database/migrations/env.py`、`script.py.mako`、`versions/afcdd1e4197b_initial_schema.py` | 首版全表迁移、审计函数与触发器 |
| `docker-compose.yml` | 4 服务编排（独立项目 `backlinkpilot`、双网络、资源限额、健康检查、只读根文件系统） |
| `.dockerignore` | 构建设置 |
| `.env.example` | 新增第 14 节 `NPM_REGISTRY`（可选，默认官方 registry） |
| `scripts/local-up.ps1` | 本地一键构建/启动/等待健康/迁移/等待 Worker（UTF-8 BOM） |
| `scripts/local-down.ps1` | 停止 compose（保留卷） |
| `scripts/check.ps1` | 一键运行全部自动化检查 |
| `scripts/smoke_test.py` | 运行栈真实 HTTP 冒烟测试（标准库实现） |
| `docs/DATABASE.md` | 数据库设计/约束/触发器/迁移/备份恢复/保留 |
| `docs/SECURITY.md` | 安全设计、认证/会话/CSRF/RBAC/审计/加固/已知限制 |
| `docs/DEPENDENCIES.md` | 依赖版本、镜像 digest、升级策略 |
| `docs/SPRINT_1_ACCEPTANCE.md` | 本文件 |
| `README.md` | 更新当前状态、本地启动、测试、CLI、目录结构、路线图 |

### 3.2 未纳入 Git 的文件（已在 `.gitignore`）

`.env`（本地密钥）、`apps/web/node_modules/`、`apps/web/.next/`、`apps/api/.venv/`、`workers/backlink_worker/.venv/`、`*.log`（构建/安装日志）、`data/backups/`、`data/exports/`。

## 4. 用户验收步骤（本机）

> 当前本机容器栈已在运行。可直接按以下步骤验收。

1. 打开 `http://127.0.0.1:8100/login`，应看到登录页。
2. 在项目根执行以下命令，为本地管理员设置一个**你自己的**强密码（至少 12 位且含大写/小写/数字/特殊字符，终端隐藏输入）：

   ```powershell
   docker compose exec api python -m app.cli reset-password --email admin@example.com
   ```

3. 用 `admin@example.com` 和新密码登录，应进入 `/dashboard`：显示当前用户、角色、`必须修改密码` 提示、说明本页为 Sprint 1 空壳，并提供「修改密码」与「退出登录」。
4. 修改密码后应自动退出/重新登录（会话全部吊销）；旧密码登录失败，新密码登录成功。
5. 访问 `http://127.0.0.1:8101/api/docs` 可见 API 文档（仅开发环境）；`http://127.0.0.1:8101/api/v1/health/ready` 返回 ready。
6. 运行一键检查：`.\scripts\check.ps1`，应输出「全部检查通过。」。
7. （可选）运行冒烟测试：

   ```powershell
   & apps\api\.venv\Scripts\python.exe scripts\smoke_test.py --base-url http://127.0.0.1:8101 --email admin@example.com --password "<管理员密码>"
   ```

8. 查看 `docker compose ps`，四个服务均应 `healthy`。

> 说明：开发过程中曾用临时测试密码在本机创建 `admin@example.com` 并通过冒烟测试（密码未写入任何文件）；请在验收第 2 步重置为你的密码。

## 5. 安全与合规确认

- 本地默认 `APP_ENV=development`、`COOKIE_SECURE=false`（HTTP localhost）；生产必须 HTTPS 且 `COOKIE_SECURE=true`。
- `.env.example` 中所有付费/自动化开关均为关闭状态；`AUTO_SUBMIT_ENABLED` / `AUTO_REGISTER_ENABLED` / `AUTO_EMAIL_ENABLED` 设为 true 时启动失败。
- 未实现自动注册、自动提交、自动发邮件；`submissions` 表以 CHECK 约束强制提交必须有审批与证据。
- 审计日志由数据库触发器禁止修改/删除；用户只禁用不硬删除。
- 本 Sprint 未连接任何外部付费 API，未产生任何费用。

## 6. 已知限制（Sprint 1 范围外，后续处理）

- 尚无外链机会发现、抓取、风控、AI 评分、审核/提交、外链验证等业务功能（Sprint 2–5）。
- n8n 未加入 compose（默认延后，Sprint 5 评估）；`INTERNAL_API_TOKEN` 仅预留。
- 无 MFA、无 IP 维度通用限流、无过期会话自动清理任务；备份定时任务与生产子域名/Caddy 配置在 Sprint 6 执行。
- 前端 CSP 暂允许 `unsafe-inline`；`client_ip()` 依赖可信代理，生产仅经 Caddy 暴露。

## 7. 建议的 Sprint 2 验收前提

- 用户确认本 Sprint 交付并完成一次本地登录/改密验收。
- Sprint 2 按推荐计划从 RSS / 种子 / CSV 发现源开始（不购买搜索 API；搜索 API 适配层预留、默认关闭），不触碰生产服务器。
