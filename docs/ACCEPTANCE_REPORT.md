# BacklinkPilot V1.0 Sprint 6 验收报告（ACCEPTANCE_REPORT）

- 项目：BacklinkPilot V1.0（服务对象：ShikakuCheck）
- 部署版本号：**1.0.0**（Compose 镜像标签 `1.0.0`；Git 提交：Sprint 6 本地交付提交（见 `git log -1`））
- 验收日期：2026-12-17（初版 2026-12-15；本日补充 P1 复审整改与 P2 整改的本地复跑结果）
- 当前状态：**Sprint 6 本地可交付部分已完成并验证；审计整改 P1-01~P1-04 与 P2-01~P2-04 已完成本地实现、自动化测试与全量检查（未提交、未部署）；生产服务器部署、DNS、Caddy 接入、重启与生产恢复演练尚未执行——等待用户对 RUNBOOK 中的 P1–P5 逐项确认。**
- 未触碰生产：本 Sprint 全程未登录服务器执行写操作、未修改 Caddy/ShikakuCheck/端口/DNS、未重启任何现有服务、未购买或启用付费 API、未启用 n8n。

## 1. 交付物清单

| 要求交付物 | 路径 | 状态 |
|---|---|---|
| 生产 Docker Compose | `docker-compose.yml` | ✅ 已具备（4 核心服务 + 可选 `n8n` profile；独立网络；PostgreSQL 仅内网；健康检查；资源限制；日志轮转；镜像标签参数化 `IMAGE_TAG`） |
| 反向代理配置建议 | `deploy/caddy/backlinkpilot.caddy.snippet`、`docs/RUNBOOK.md` 第 5 节 | ✅ 已提供（待生产确认后执行；实际为 Caddy 而非宝塔/Nginx） |
| 部署前检查 | `docs/SERVER_PREFLIGHT_REPORT.md`（Sprint 0） | ✅ 已有：8100–8105 空闲；Caddy 占 80/443；2 vCPU/1870MB/40GB 余 19GB 等 |
| 备份与恢复脚本 | `scripts/backup-db.ps1`、`scripts/restore-db.ps1`、`scripts/backup-db.sh`、`scripts/restore-db.sh` | ✅ 已写；本地 Python/PowerShell 版已实测备份 + 恢复到临时库；Linux 版语法检查通过 |
| 生产部署脚本（按规格 9 步） | `scripts/deploy-prod.sh` | ✅ 已写（需 `--confirm`；含环境变量校验、端口检查、迁移前备份、迁移、启动、健康检查、API/登录页探针、报告输出；**未在服务器执行**） |
| 回滚脚本 | `scripts/rollback.sh` | ✅ 已写（仅停/启 BacklinkPilot api/worker/web；使用 `rollback-last` 镜像；记录原因/时间；不删备份；**未在服务器执行**） |
| 镜像导出/导入 | `scripts/export-images.ps1`、`scripts/import-images.sh` | ✅ 已写（本地构建后导出，服务器导入，避免低内存服务器构建；导出脚本未全量执行构建导出，语法通过） |
| 运行保障手册（RUNBOOK） | `docs/RUNBOOK.md` | ✅ 已写（含逐项确认清单、部署步骤、Caddy/DNS、验收、回滚、重启恢复、n8n 可选、故障排查） |
| 运维手册（OPERATIONS） | `docs/OPERATIONS.md` | ✅ 已写（巡检、启停、日志监控、用户权限、密钥变更、升级、安全巡检、故障速查、变更记录） |
| 备份恢复手册（BACKUP_RESTORE） | `docs/BACKUP_RESTORE.md` | ✅ 已写（策略、本地/服务器命令、cron 安装、恢复演练、正式库恢复、.env 恢复、问题排查） |
| 已知问题（KNOWN_ISSUES） | `docs/KNOWN_ISSUES.md` | ✅ 已写（生产待办、基础设施限制、功能边界、验证边界） |
| 环境变量模板 | `.env.example` | ✅ 已更新（第 10 节备份保留策略；第 15 节 `IMAGE_TAG=1.0.0`） |
| README 更新 | `README.md` | ✅ 已更新（Sprint 6 状态、新文档导航、脚本/目录说明、路线图） |

## 2. 本地验证结果（2026-12-17 最新复跑；Sprint 6 其余项为 2026-12-15 实跑）

| 验证项 | 命令 | 结果 |
|---|---|---|
| 后端测试 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1` → pytest | **194 passed**（2026-12-17 P2 L1/L2 复审整改后；仅 Starlette/httpx 弃用警告，不影响） |
| Worker 单测 | 同上 → unittest | **16 tests OK**（2026-12-17） |
| 前端类型检查/单测/构建 | 同上 → `tsc --noEmit` / `vitest run` / `next build` | 通过；vitest **3 files / 16 tests passed**；Next build 成功生成 **15 条路由**（含 `/workflows`，2026-12-17） |
| 文档链接检查 | 同上 → `scripts/check_doc_links.py` | 通过：**34 个 Markdown 文件 / 41 个本地链接**（含根目录 Markdown） |
| 一键检查退出码 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1` | **退出码 0**，输出“全部检查通过。”（2026-12-17） |
| Compose 配置校验 | `docker compose config -q`；`docker compose --profile n8n config -q` | 均通过（退出码 0） |
| 本地容器状态 | `docker compose ps` | `backlinkpilot-postgres/api/worker/web` 全部 healthy |
| 本地备份 | `scripts/backup-db.ps1` | 成功，输出 `BACKUP_DONE`，文件 71,371 字节（20261215-213532） |
| 本地恢复演练 | `scripts/restore-db.ps1 -TargetDb backlinkpilot_restore` | 成功，输出 `RESTORE_OK`；回读 `users=4`、`audit_logs=64`、`alembic_version=5d7e9b1c3a20`；验证后已删除临时库 |
| Linux 脚本语法 | `bash -n scripts/backup-db.sh scripts/restore-db.sh scripts/deploy-prod.sh scripts/rollback.sh scripts/import-images.sh` | 全部通过（WSL Ubuntu bash 5.2.21） |
| PowerShell 脚本语法 | Parser 检查 `backup-db.ps1`/`restore-db.ps1`/`export-images.ps1` | 通过；其中 backup/restore 已实际执行验证 |
| 迁移版本（测试库迁移回环） | `pytest` 迁移测试（alembic upgrade 全链） | 升级至当前 head `b1c2d3e4f5a6`（2026-12-17；本地开发库 `docker compose exec -T api alembic current` 需部署/升级后核对） |
| 业务红线静态确认 | 检查 `.env.example` 与 `docker-compose.yml` | `AUTO_* = false`；`SEARCH_PROVIDER=none`；`AI_ENABLED=false`；`N8N_ENABLED=false`；`NOTIFY_ENABLED=false`；付费预算 0；n8n 默认不启动 |

> 说明：本次运行 `check.ps1` 时使用了本地开发库 `bp-pg-dev`（测试库 `backlinkpilot_test`），未触碰生产环境。

### 2.1 审计整改补充验证（2026-12-17）

- 环境：Windows 本地、Python `.venv`、Next.js/TypeScript、PostgreSQL 测试库 `backlinkpilot_test`；未触碰生产，未调用付费搜索/AI 外部 API。
- 覆盖：SSRF IP pinning 与真实 TLS/SNI 证书校验、政策人工核实门禁、登录 IP/账号联合限速与可信代理边界、工作流默认调度/幂等/补跑/失败审计、canonical 独立风险标记与通知、搜索预算原子预留与供应商计费口径（含预算阻断 attempts=0 与 Brave 本地连接失败保守计费口径）、崩溃遗留预留超时回收、文档链接检查（含根目录 Markdown）。
- 详细命令、真实输出、负控证据与未覆盖范围见 `P1_FIX_TEST_REPORT.md`；复审问题及整改记录见 `P1_CODE_REVIEW.md` 与 `P1_FIX_CHANGELOG.md`。
- 未覆盖：生产部署与公网 HTTPS 端到端、Docker 端到端、真实 n8n 导入联调、真实外网抓取/搜索 API 计费、浏览器手工全流程验收、真实运营存量数据逐项复核。

## 3. Sprint 6 规格验收标准对照

| 规格验收标准 | 当前状态 | 证据 / 待办 |
|---|---|---|
| 1. 不影响 ShikakuCheck 生产网站 | ⏳ 生产尚未部署（本地/脚本设计已保证隔离） | 生产部署时按 RUNBOOK 逐步执行；修改 Caddy 前备份并 diff、仅 reload；部署后核对主站与 Caddy 容器 Up 时间；实际结果待部署确认 |
| 2. 服务器重启后服务可正常恢复 | ⏳ 配置已具备，未实机验证 | Compose 全部 `restart: unless-stopped`；RUNBOOK 第 10 节给出整机重启前确认/重启后验证步骤；需用户确认维护窗口后执行 |
| 3. 备份可成功恢复 | ✅ 本地已实测；⏳ 生产待演练 | 本地 backup + restore 实跑输出 `RESTORE_OK` 与关键表计数；服务器部署后按 BACKUP_RESTORE 第 5 节演练 |
| 4. 管理后台权限有效 | ✅ Sprint 1 自动化测试覆盖；⏳ 生产部署后实测 | 认证/CSRF/RBAC/锁定/审计测试通过；部署后按 RUNBOOK 第 7 节人工验证 |
| 5. 端到端流程通过 | ✅ 自动化测试 + 本地 E2E（Sprint 1–5）；⏳ 生产 HTTPS 端到端待测 | 本地 E2E 脚本 `scripts/sprint5_e2e.py` 通过（Sprint 5）；生产部署后需验证公网 HTTPS、Caddy 反代与完整流程 |
| 6. 未完成项和风险明确记录 | ✅ 已记录 | `docs/KNOWN_ISSUES.md` 完整列出生产待办、资源/备份/网络/功能限制 |

## 4. 本 Sprint 文件变更清单

新增：

- `scripts/backup-db.ps1`、`scripts/restore-db.ps1`、`scripts/backup-db.sh`、`scripts/restore-db.sh`
- `scripts/deploy-prod.sh`、`scripts/rollback.sh`
- `scripts/export-images.ps1`、`scripts/import-images.sh`
- `deploy/caddy/backlinkpilot.caddy.snippet`
- `docs/RUNBOOK.md`、`docs/OPERATIONS.md`、`docs/BACKUP_RESTORE.md`、`docs/ACCEPTANCE_REPORT.md`（本文件）、`docs/KNOWN_ISSUES.md`

修改：

- `docker-compose.yml`：api/worker/web 镜像名使用 `IMAGE_TAG`（默认 `1.0.0`）以支持回滚标记；其余服务/网络/限额/健康检查保持不变
- `.env.example`：备份保留项改为 `BACKUP_DAILY_KEEP=7` / `BACKUP_WEEKLY_KEEP=4`；新增第 15 节 `IMAGE_TAG=1.0.0`
- `README.md`：Sprint 6 状态、文档导航、脚本/目录结构、路线图
- 审计整改相关交付文档：`P1_FIX_PLAN.md`、`P1_FIX_CHANGELOG.md`、`P1_FIX_TEST_REPORT.md`、`P1_CODE_REVIEW.md`、`scripts/check_doc_links.py`（详见 `P1_FIX_CHANGELOG.md`）

（Sprint 1–5 既有文件见各 Sprint 验收文档；本次未改动业务代码与数据库迁移。）

交付后复核加固（同一 Sprint 6 范围内）：

- `scripts/deploy-prod.sh` 的镜像检查/回滚标记改为读取 .env 的 `IMAGE_TAG`（默认 1.0.0），端口占用判断改为逐个确认端口由对应 BacklinkPilot 容器发布，避免误判。
- `scripts/import-images.sh` 支持可选 tag 参数（默认 1.0.0）。
- `scripts/backup-db.sh` 修复 Linux 服务端目录选择：服务端正确使用 .env 的 `BACKUP_DIR`（`/var/backups/backlinkpilot`）；Windows Git Bash 本地开发才回退到 `data/backups`。修改后已重新通过 `bash -n` 语法检查。

## 5. 尚未完成 / 等待用户确认（进入生产前必须拍板）

| 编号 | 确认事项 | 默认推荐 | 风险/回滚 |
|---|---|---|---|
| P1 | 上传源码/镜像并部署 BacklinkPilot 到 `/opt/backlinkpilot` | 批准 | 新增 4 容器；占内存≤约 1GB 上限（实际更低）；不碰 ShikakuCheck |
| P2 | Cloudflare 新增 `backlink.shikakucheck.com` A 记录（灰云）→ `47.79.87.163` | 批准 | 仅新增子域名记录；可删除记录回滚 |
| P3 | `docker network connect backlinkpilot_net deploy-caddy-1` + 追加 Caddyfile 站点块 + validate + reload | 批准 | 触碰现有 Caddy 配置；操作前备份 Caddyfile，validate 失败不 reload，可按 RUNBOOK 5.6 还原并 `network disconnect` |
| P4 | 是否现在启用 n8n | **暂不启用** | 额外内存 384MB 上限；启用前需固定 n8n 镜像版本、初始化独立库、通过 SSH 隧道创建管理员 |
| P5 | 是否安排维护窗口做整机重启恢复验收 | 先做容器级重启；整机重启另行约定 | 整机重启会短暂影响 ShikakuCheck；需单独确认时间 |

确认后我将按本报告与 RUNBOOK 逐项执行，并实时更新 `docs/KNOWN_ISSUES.md` / `docs/ACCEPTANCE_REPORT.md`，补充生产实测证据（容器健康、Caddy diff/validate/reload、HTTPS、备份恢复、重启恢复）。

## 6. 下一步建议

1. **（推荐）回复确认 P1–P5**：建议 P1/P2/P3 批准、P4 暂不启用 n8n、P5 先做容器级重启验证；收到确认后我会先只读复核服务器现状（容器/端口/Caddyfile 备份），再按 RUNBOOK 执行部署，不一次性跳过备份与 diff 展示。
2. 部署前在本地复核一次 `.\scripts\check.ps1` 与 `scripts\export-images.ps1`（如尚未导出镜像），把源码包与镜像包准备好，减少生产窗口占用时间。
3. 部署完成后立即手动执行一次备份 + 恢复到临时库演练，并配置每日 cron；保存 `BACKUP_DONE` 与 `RESTORE_OK` 输出作为生产验收证据。
4. 部署后按 RUNBOOK 第 5.5/7 节验证主站 ShikakuCheck 未受影响、HTTPS 登录页 200、后台权限与改密/退出流程；如任何异常，按 `scripts/rollback.sh --confirm --reason "..."` 或 RUNBOOK 5.6 回滚并记录。
