# 安全设计说明（SECURITY.md）

> 适用版本：BacklinkPilot V1.0（Sprint 1 安全底座）
> 相关文档：[ARCHITECTURE.md](ARCHITECTURE.md)、[DATABASE.md](DATABASE.md)、[SPRINT_1_PLAN.md](SPRINT_1_PLAN.md)

## 1. 安全目标与硬性约束

- 外链质量优先于数量，合规优先于自动化，数据可追溯优先于开发速度。
- 只允许免费外链；不接受链接交换；不向垃圾/低质/诈骗/博彩/色情/外链出售站提交；不自动注册账号；不绕过验证码/反爬/访问限制；不自动群发邮件/评论；所有外部提交必须人工确认；不虚构 ShikakuCheck 信息。
- Sprint 1 在代码层把这些约束固化为启动校验：`AUTO_SUBMIT_ENABLED`、`AUTO_REGISTER_ENABLED`、`AUTO_EMAIL_ENABLED` 任意设为 true 时，API 与 Worker 都拒绝启动；付费搜索/AI 开关默认关闭，若启用但未配置正数预算，API 拒绝启动；`DATABASE_URL` 含占位符 `CHANGE_ME` 或密钥过短（<32 字符）时拒绝启动。
- `submissions` 表 CHECK 约束：状态为 `submitted` 时必须具备审批人/审批时间、提交人/提交时间，以及证据 URL 或执行说明，从数据库层防止「未审批即提交」。

## 2. 认证（Authentication）

- 登录接口：`POST /api/v1/auth/login`（JSON：`email`、`password`）。邮箱统一去空格并转小写。
- 密码哈希：Argon2id（`time_cost=3, memory_cost=65536 KiB, parallelism=4, hash_len=32, salt_len=16`），`argon2-cffi` 生成与校验；数据库不存明文密码。
- 密码策略：长度 12–128；必须同时包含大写字母、小写字母、数字、特殊字符四类；拒绝常见弱口令列表；拒绝与当前密码相同（`PASSWORD_REUSED`）；错误码 `WEAK_PASSWORD` 不泄露额外信息。初始管理员/重置密码通过 CLI 交互式隐藏输入设置，明文密码不写入 `.env`、不写入日志、不写进仓库。
- 用户枚举防护：未知邮箱登录时仍执行一次 Argon2id 校验（dummy hash），与密码错误返回相同的 `401 INVALID_CREDENTIALS`；同一 IP+账号失败达到阈值后与已存在账号返回相同的 `429 AUTH_LOCKED` 和文案；禁用账号登录失败返回 `401`。
- 登录失败锁定：同一 IP+账号连续失败达到 `LOGIN_MAX_FAILED_ATTEMPTS`（默认 5）次后，仅该 IP+账号组合在 `LOGIN_LOCK_MINUTES`（默认 15）分钟内被拦截（返回 `429 AUTH_LOCKED`），不写全局 `user.locked_until`，因此不会把管理员从其他 IP 锁死；同一账号跨 IP 的失败累计达到更保守的 `LOGIN_DISTRIBUTED_MAX_FAILED_ATTEMPTS`（默认 10，窗口 15 分钟）时才触发账号级全局锁定。成功登录清零 `failed_login_count` 并清理对应 IP/账号/IP+账号限速记录；管理员可通过 `python -m app.cli unlock-user --email ...` 解锁。
- IP 维度登录限速：`LOGIN_IP_WINDOW_MINUTES`（默认 15）分钟内单 IP 失败达到 `LOGIN_IP_MAX_FAILED_ATTEMPTS`（默认 20）次后锁定 `LOGIN_IP_LOCK_MINUTES`（默认 15）分钟，超限统一返回 `429 RATE_LIMITED`（对已存在与不存在账号一致，不泄露枚举）。限速状态存于 PostgreSQL `login_rate_limits` 表（无需 Redis）。
- 可信代理边界：`TRUSTED_PROXIES` 为逗号分隔 IP/CIDR（开发/测试默认可空，生产必填且禁止 `0.0.0.0/0`、`::/0`）。Uvicorn 启动不启用 `--proxy-headers`/`--forwarded-allow-ips`，不信任任何代理头，`request.client` 始终是真实 TCP 对端；客户端 IP 只在 FastAPI 应用层由 `resolve_client_ip` 解析：默认忽略 `X-Forwarded-For`，仅当 peer 在可信列表内时才从右向左跳过可信代理、取第一个不可信地址，客户端伪造的左侧首值不会污染审计来源；无法确认时回退 peer。登录限流与审计使用同一解析结果。
- 生产转发链路与 `TRUSTED_PROXIES` 填写：`公网 → Caddy → Next.js Web → API`。API 的直接 TCP 对端是 Web 容器（不是 Caddy），生产 `TRUSTED_PROXIES` 必须填写 Web 容器在 `backlinkpilot_net` 中的 IP 或最小网段。Caddy 作为公网入口不信任客户端自带的 `X-Forwarded-For`（默认以真实客户端地址覆盖）；Next.js 仅在该头缺失时补写 socket 对端地址、已存在时原样透传；Web 端口只绑定宿主机 `127.0.0.1`，不可被公网绕过 Caddy 直连。
- 首次创建的账号可设置 `must_change_password=true`，前端仪表盘会提示修改。

## 3. 会话（Sessions）

- 会话令牌：`secrets.token_urlsafe(32)`（256 位随机）；数据库 `user_sessions.token_hash` 仅存 SHA-256 十六进制摘要，泄露数据库也无法直接重放会话。
- Cookie：`bp_session`（名称可配 `SESSION_COOKIE_NAME`），`HttpOnly`、`SameSite=Lax`（可配 strict）、`Path=/`、`Secure` 在生产环境强制为 true（配置校验：`APP_ENV=production` 且 `COOKIE_SECURE=false` 拒绝启动），`Max-Age=SESSION_TTL_HOURS*3600`（默认 12 小时）。
- 双重超时：绝对过期 `expires_at`（默认 12 小时）+ 空闲超时 `session_idle_timeout_minutes`（默认 60 分钟，每次认证请求更新 `last_seen_at`）；`revoked_at` 不为空的会话立即失效。
- 会话失效场景：登出（写 `revoked_at`）、修改密码（吊销该用户全部会话并轮换当前 Cookie）、管理员重置他人密码（吊销对方全部会话）。禁用用户（`is_active=false`）后其所有请求被拒绝。
- 前端 `apps/web` 的受保护布局在服务端通过内网 `API_INTERNAL_URL` 携带 Cookie 访问 `/api/v1/auth/me` 校验会话，未认证重定向 `/login`；浏览器不直接访问 API 容器，统一经 Next.js rewrite（`/api/* → api:8101`）同源代理。

## 4. CSRF 防护（双提交 Cookie）

- 登录成功时服务端生成随机 CSRF token（`secrets.token_urlsafe(32)`），数据库 `user_sessions.csrf_secret` 只保存 `SHA-256(token)`，同时下发非 HttpOnly Cookie `bp_csrf`（`SameSite=Lax`、`Path=/`，生产 `Secure`）。
- 所有写请求（POST/PUT/PATCH/DELETE）除会话 Cookie 外，必须满足：请求头 `X-CSRF-Token` 与 `bp_csrf` Cookie 的值一致（常量时间比较），且 `SHA-256(header)` 等于当前会话的 `csrf_secret`。
- 登录接口本身不要求 CSRF（尚无会话）；登录成功后返回的 Cookie 中带有新 token。登出、改密、用户管理写操作均要求 CSRF。
- 错误码：`CSRF_INVALID`（HTTP 403）；缺少/过期会话返回 `AUTH_REQUIRED` / `SESSION_EXPIRED`（HTTP 401）。

## 5. 权限模型（RBAC）

| 角色 | 定位 | Sprint 1 已实现权限 |
|---|---|---|
| `admin` | 管理员 | 用户列表/详情/创建/更新（角色、启用/禁用、重置密码）、查看审计日志；其余登录用户接口 |
| `operator` | 运营 | 登录、查看自己、修改自己密码；业务接口在 Sprint 4 起开放 |
| `viewer` | 只读 | 同上；业务只读接口在 Sprint 4 起开放 |

- 依赖注入 `require_role(*roles)` 执行角色校验；未认证返回 401，角色不足返回 `403 FORBIDDEN`。
- 保护规则：不能把最后一个活跃 `admin` 降级或禁用（`409 LAST_ADMIN`）；管理员不能通过修改接口直接删除用户。
- 登录用户列表/审计日志接口不返回 `password_hash`、会话 token、CSRF 明文等敏感字段。

## 6. 审计日志（Audit Logging）

- 写入 helper：`app/audit.py record_audit(...)`，记录 `actor_id`、`actor_label`（邮箱/系统标识快照）、action、entity_type/entity_id、before_data/after_data（脱敏后的 JSON，不含密码/令牌）、ip_address、request_id、created_at。
- Sprint 1 审计事件：`login_success`、`login_failed`、`account_locked`、`logout`、`password_changed`、`user_created`、`user_updated`、`admin_created_by_cli`、`password_reset_by_cli`、`unlock_user_by_cli`（CLI 与 Web 共用同一审计表）。
- 数据库层不可篡改：`audit_logs` 上的 BEFORE UPDATE OR DELETE 触发器拒绝一切 DELETE 与 UPDATE；唯一例外是删除用户外键 `ON DELETE SET NULL` 导致的 `actor_id` 非空→NULL 且其余列逐列不变（详情见 [DATABASE.md](DATABASE.md) 第 4 节）。
- 查看接口：`GET /api/v1/audit-logs` 仅 `admin` 可访问，支持 `action`、`entity_type`、`actor_id`、`page`、`page_size` 过滤；按时间倒序。
- 保留至少 1 年（Sprint 6 部署时配置备份保留策略）。

## 7. 密钥与配置管理

- 所有密钥/密码/令牌只放在 `.env`（已被 `.gitignore` 忽略，绝不提交）；仓库只提供 `.env.example` 占位模板。
- 启动 fail-fast：`SECRET_KEY` 少于 32 字符或为占位值、`INTERNAL_API_TOKEN` 少于 32 字符或为占位值、`DATABASE_URL` 含 `CHANGE_ME`、生产环境 `COOKIE_SECURE=false`，都会拒绝启动（测试环境可注入独立的测试密钥）。
- `.env` 中 `SECRET_KEY`、`INTERNAL_API_TOKEN`、数据库密码、n8n 密钥均须使用随机强值；生成方法见 README。
- 日志与错误：统一错误结构 `{"error": {"code", "message", "request_id", "details?"}}`，不向前端返回堆栈/SQL/密钥；响应头 `Cache-Control: no-store` 防止敏感响应被缓存；`X-Request-ID` 便于排障与审计关联。

## 8. HTTP 安全头与暴露面

- API 中间件附加：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Permissions-Policy`、`Content-Security-Policy: default-src 'none'`、`Cache-Control: no-store`；生产环境增加 `Strict-Transport-Security`。
- 前端页面通过 `next.config.ts` 附加 CSP（`default-src 'self'`，仅允许内联样式/脚本），设置 `poweredByHeader: false`、`Referrer-Policy: no-referrer` 等安全头。
- OpenAPI 文档（`/api/docs`、`/api/redoc`、`/api/openapi.json`）仅在非生产环境（`APP_ENV != production`）开放；生产环境关闭。
- CORS 未开启（前后端同源经 Next rewrite 代理）；如后续需要跨源访问，必须先评审白名单。
- 出站请求（SSRF 防护）：抓取、外链验证与页面分析使用受控 HTTP 客户端，DNS 预检全部地址为公网后固定到已校验 IP 连接，Host 与 TLS SNI 保留原域名，重定向每跳重新校验；公共抓取/验证/分析客户端设置 `trust_env=False` 禁用环境与系统代理（httpcore 的代理路径不会消费 `sni_hostname`，会导致按 IP 校验证书失败）；可选搜索 API provider 客户端仍保留环境代理行为。
- 容器网络与端口：仅 `web` 与 `api` 映射到宿主机 `127.0.0.1`（`BIND_ADDRESS` 默认 `127.0.0.1`；部署预检要求生产必须为 `127.0.0.1`）；`postgres` 只在 `internal: true` 的数据网络 `backlinkpilot_data` 中，无宿主机端口；`api`/`worker` 同时接入 `backlinkpilot_net`（应用网）与数据网；`web` 只接入应用网。公网只能经 Caddy 访问 `backlinkpilot-web:3000`。
- 容器加固：全部服务非 root 用户运行；`api`/`worker`/`web` 根文件系统只读（`read_only: true`，仅 `/tmp` 等必要 tmpfs 可写）；`no-new-privileges:true`；JSON 日志轮转 `10m × 3`；CPU/内存限额来自 `.env`（默认单服务 0.5 CPU / 256MB，适配共享 2GB 服务器，生产部署前复核）。
- `INTERNAL_API_TOKEN` 仅作为后续 n8n/内部任务调用的共享密钥预留，Sprint 1 尚未开放内部路由；启用时使用常量时间比较并在 SECURITY.md 更新。

## 9. 依赖与供应链

- Python 依赖通过 `uv.lock` 锁定并由 `requirements.txt` 精确固定版本；前端依赖通过 `pnpm-lock.yaml` 锁定；Docker 镜像使用固定主版本标签并记录 digest（见 [DEPENDENCIES.md](DEPENDENCIES.md)）。
- 升级依赖须单独提交，运行全部测试，并在 `docs/DEPENDENCIES.md` 记录版本与 digest 变化。
- 本 Sprint 运行时不发起任何外部搜索 API / AI / 邮件调用；`SEARCH_PROVIDER=none`、`AI_ENABLED=false`、`EXTERNAL_API_DAILY/MONTHLY_COST_LIMIT_USD=0`。

## 10. 数据保留与备份

- 备份文件存于宿主机 `data/backups/`（不入 Git），由 Sprint 6 配置定时 `pg_dump` 与保留周期，并与现有服务备份错开。
- `.env`、备份文件、数据库卷不得打包进交付物或发送给第三方。

## 11. 已知限制与后续改进（Sprint 1 范围）

- 未实现多因素认证（MFA）；已实现登录接口的 IP/账号联合限速，但未实现全站通用速率限制。
- 过期/吊销会话与旧任务的自动清理尚未定时执行。
- 本地开发为 HTTP（`COOKIE_SECURE=false`）；生产必须 HTTPS 且 `COOKIE_SECURE=true`。
- `client_ip()` 仅信任 `TRUSTED_PROXIES` 中代理追加的转发链右端地址；生产经 Caddy 暴露时 `TRUSTED_PROXIES` 必须填写 API 的直接对端——Web 容器在 `backlinkpilot_net` 的地址/最小网段（不是 Caddy 地址），并确保 API/Web 端口不可被公网直连、公网只能经 Caddy 进入。
- 前端 CSP 允许 `'unsafe-inline'`（Next.js 内联样式/脚本需要）；后续可改为 nonce 方案收紧。
- `INTERNAL_API_TOKEN` 校验中间件与内部路由、`n8n` 服务尚未实现/未加入 compose（Sprint 5 评估）。
- 审计日志目前无自动归档/导出台账；Sprint 6 纳入备份与验收。
- 生产子域名 `backlink.shikakucheck.com`、DNS（Cloudflare DNS only）与 Caddy 配置在 Sprint 6 单独执行并需用户确认；本轮未触碰生产服务器。
