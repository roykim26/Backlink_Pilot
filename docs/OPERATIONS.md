# BacklinkPilot V1.0 生产运维手册（OPERATIONS）

> 本手册是**部署后的运行维护**说明；业务侧人工审核/提交操作见 `docs/OPERATIONS_MANUAL.md`，部署步骤见 `docs/RUNBOOK.md`，备份恢复见 `docs/BACKUP_RESTORE.md`。截至 Sprint 6 本地交付，生产尚未部署，以下服务器操作需在用户确认后执行。

## 1. 运维原则

- **只操作 BacklinkPilot**：所有 compose 命令必须在 `/opt/backlinkpilot` 目录执行；不要执行 `/opt/jpqm` 下的 compose 命令，不重启 `deploy-caddy-1`，不重启服务器（需维护窗口确认）。
- **不删除数据卷**：`docker compose down -v`、`docker volume rm backlinkpilot_postgres_data`、`docker system prune --volumes` 会删除数据，永久禁止在未获明确确认时执行。
- **不改业务红线**：`AUTO_SUBMIT_ENABLED`/`AUTO_REGISTER_ENABLED`/`AUTO_EMAIL_ENABLED` 永远 false；搜索/AI 付费开关与预算未获批准不得开启；外链提交必须人工确认。
- **先备份再变更**：升级、迁移、配置大改前先执行一次备份（`bash scripts/backup-db.sh`）。
- **服务器资源有限**：2 vCPU / 约 1.9GB 内存 / 40GB 磁盘。核心 4 容器限额合计约 1024MB 上限；n8n 额外 384MB 上限，默认关闭。

## 2. 首次部署后的必做事项（按顺序）

1. 完成 `docs/RUNBOOK.md` 第 4–7 节并验收通过。
2. 在项目根手动运行一次备份：`cd /opt/backlinkpilot && bash scripts/backup-db.sh`，看到 `BACKUP_DONE`。
3. 经你确认后配置每日 cron 备份（`docs/BACKUP_RESTORE.md` 第 4 节），次日检查日志确认执行成功。
4. 做一次恢复演练（恢复到 `backlinkpilot_restore`，之后删除临时库），保存输出。
5. 创建正式管理员、把首次登录改密流程走完；按需创建 operator/viewer 账号，遵循最小权限。
6. 记录部署版本（镜像标签 `1.0.0` + git 提交号）、部署时间与验收结果。

## 3. 日常巡检（建议每日一次，5 分钟）

在服务器执行（只读）：

```bash
cd /opt/backlinkpilot
# 容器状态：4 个核心容器都应 Up ... (healthy)
docker compose ps
# API 就绪
curl -fsS http://127.0.0.1:8101/api/v1/health/ready && echo
# 登录页
curl -s -o /dev/null -w "web_login=%{http_code}\n" http://127.0.0.1:8100/login
# 资源占用（看 MEM USAGE / LIMIT 与 CPU%）
docker stats --no-stream backlinkpilot-postgres backlinkpilot-api backlinkpilot-worker backlinkpilot-web
# 内存与磁盘
free -m
df -h / /var/backups
# 最近备份
ls -lht /var/backups/backlinkpilot/daily/ | head -5
# 最近错误日志（按需）
docker compose logs --since 24h api worker web postgres | grep -iE "error|exception|traceback" | tail -n 30
```

检查项：

| 项目 | 健康标准 | 异常处理 |
|---|---|---|
| 容器 | 4 个核心容器 healthy；无频繁 Restarting | 看 `docker compose logs <service> --tail 100`；必要时 `docker compose restart <service>`（只重启单个 BacklinkPilot 服务）或回滚 |
| 内存 | 系统可用内存不持续低于约 150MB；无 OOM kill | 保持 n8n 关闭；不要同时构建；查看 `docker stats` 定位；不调整 ShikakuCheck 资源 |
| 磁盘 | 磁盘使用率 < 80%，`/var/backups` 空间充足 | 清理旧备份（保留至少最近一份 daily + weekly）、旧日志；不要直接删数据卷 |
| 备份 | 当天 daily 有新增文件且 cron 日志有 `BACKUP_DONE` | 手动执行备份脚本并排查 cron/磁盘 |
| HTTPS | `curl -I https://backlink.shikakucheck.com/login` 200 且证书有效 | 看 Caddy 日志；确认 DNS 与网络接入；按 RUNBOOK 回滚配置 |
| ShikakuCheck | 主站访问正常；Caddy 未被重启 | 若异常立即停止对 Caddy 的操作并向用户汇报 |

## 4. 启停与重启（只操作 BacklinkPilot）

```bash
cd /opt/backlinkpilot
# 查看状态
docker compose ps
# 重启单个服务（例如 API 改配置后）
docker compose restart api
# 仅停止 BacklinkPilot 应用层（保留数据库与数据卷；不影响 ShikakuCheck）
docker compose stop web api worker
# 重新启动
docker compose start api worker web
# 需要按 compose 声明重建/启动（不删除卷）
docker compose up -d
# 停止全部 BacklinkPilot 服务但保留容器数据（不推荐随意执行）
docker compose stop
```

- **绝对不要**在 `/opt/backlinkpilot` 以外的目录执行 compose；不要停止/重启 `deploy-caddy-1` 或 `/opt/jpqm` 下服务，除非用户明确批准。
- `docker compose down` 会移除 BacklinkPilot 容器和网络（命名卷仍在，但 Caddy 接入 `backlinkpilot_net` 可能丢失，需要重新 `docker network connect`）；如非必要不要使用；若使用，重新部署后按 RUNBOOK 第 5.3 节恢复网络连接。

## 5. 日志与监控

- 容器日志已配置 json-file 轮转：`max-size=10m`、`max-file=3`，单服务最多约 30MB。
- 查看日志：`docker compose logs -f --tail 100 api`（worker/web/postgres 同理）。
- 备份 cron 日志：`/var/log/backlinkpilot-backup.log`，定期检查体积，必要时手动归档/清空（不要删除正在写入的当前日志文件前未确认）。
- 部署/回滚日志：`logs/deploy-*.log`、`logs/rollback-*.log`（`*.log` 已被 gitignore）。
- 业务数据查看：管理后台 /dashboard 的概览指标（发现、审核、申请、外链验证、通知）；`GET /api/v1/dashboard/summary`。
- 应用内站内通知（/notifications）由 WF-03/WF-04/WF-05/WF-06 生成；V1.0 不发送外部邮件/飞书消息。

## 6. 用户与权限管理

- 角色：`admin`（用户管理、全部运维/审核）、`operator`（日常审核/申请/验证操作）、`viewer`（只读）。最小权限分配，不共享账号。
- 管理员可通过后台或 API 创建/禁用用户；禁用会吊销会话；改密码会吊销该用户全部会话。
- 管理员密码重置（服务器交互输入，不写入历史/日志）：
  ```bash
  cd /opt/backlinkpilot
  docker compose exec api python -m app.cli reset-password --email admin@example.com
  ```
- 用户被锁定（连续失败 5 次锁 15 分钟）可等待自动解锁或执行：
  ```bash
  docker compose exec api python -m app.cli unlock-user --email <email>
  ```
- 查看用户：`docker compose exec api python -m app.cli list-users`
- 审计日志只增不改（数据库触发器禁止 UPDATE/DELETE）；保留至少 1 年；不得手工清空审计表。

## 7. 密钥与配置变更

任何密钥变更前先备份 `.env`；变更会影响服务，需在低峰执行并验证。

| 变更 | 步骤 | 影响 |
|---|---|---|
| 更换 `SECRET_KEY` | 编辑 `/opt/backlinkpilot/.env` → `docker compose up -d api web`（重建使 env 生效） | 所有现有会话/CSRF 失效，用户需重新登录；不影响数据库数据 |
| 更换 `INTERNAL_API_TOKEN` | 编辑 `.env` → `docker compose up -d api worker`；若启用 n8n 需同时重启 n8n 或更新其环境 | 内部任务调用短暂失败，Worker 重试；确保 API 与 Worker 使用同一值 |
| 更换 `POSTGRES_PASSWORD` | 先 `ALTER USER backlinkpilot WITH PASSWORD '<新密码>';`（在容器内 psql）→ 同步更新 `.env` 的 `POSTGRES_PASSWORD` 与 `DATABASE_URL` → `docker compose up -d postgres api worker` | 期间可能短暂连接失败；操作前备份；避免密码含 URL 特殊字符 |
| 修改抓取/通知/限额配置 | 编辑 `.env` → `docker compose up -d api worker` | 重建容器，短暂重启（秒级） |
| 开启付费搜索/AI | **禁止自行开启**；需用户单独确认预算、Provider 与限额，并按规格记录修改 | 可能产生费用 |
| 开启 n8n | 见 RUNBOOK 第 11 节；默认关闭 | 增加内存占用 |

> `docker compose restart` 不会重新读取修改后的 `.env`；修改环境变量后需使用 `docker compose up -d <service>` 让容器以新环境重建。

## 8. 升级发布流程

1. 本地运行 `.\scripts\check.ps1` 并通过；准备源码包/镜像包。
2. 服务器先备份：`cd /opt/backlinkpilot && bash scripts/backup-db.sh`。
3. 上传新源码包并解压覆盖（保留服务器 `.env` 与备份，不要把本地 `.env` 上传覆盖）。
4. 导入新镜像：`bash scripts/import-images.sh /tmp/<新镜像包>.tar`。
5. 更新 `IMAGE_TAG`（若使用新版本号；V1.0 默认 `1.0.0`，部署脚本构建/导入同标签新镜像前会自动把旧镜像打为 `rollback-last`）。
6. 执行部署脚本：`bash scripts/deploy-prod.sh --confirm --no-build`（脚本会迁移前备份、迁移、启动、健康检查并输出报告）。
7. 按验收清单验证；失败按 `scripts/rollback.sh --confirm --reason "..."` 回滚，并记录原因、时间、结果。
8. 不要把任何密钥/备份文件提交到 Git。

## 9. 安全巡检（建议每月一次）

```bash
cd /opt/backlinkpilot
# 1) 仅回环监听检查：只应看到 127.0.0.1:8100 / 127.0.0.1:8101（及启用时 127.0.0.1:8102）
ss -ltn
# 2) 公网不应直接访问 8100/8101/8102（从外部机器或本地）：
# curl --max-time 5 http://47.79.87.163:8101/api/v1/health 预期超时/拒绝
# 3) 安全响应头检查
curl -sI https://backlink.shikakucheck.com/login | grep -iE "strict-transport-security|x-content-type-options|x-frame-options|referrer-policy"
# 4) 容器加固检查（no-new-privileges、资源限制）
docker inspect backlinkpilot-api backlinkpilot-web backlinkpilot-worker backlinkpilot-postgres --format '{{.Name}} {{.HostConfig.SecurityOpt}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}'
# 5) 数据库审计不可改触发器存在性
docker compose exec -T postgres psql -U backlinkpilot -d backlinkpilot -c "SELECT tgname FROM pg_trigger WHERE tgname LIKE 'audit%';"
# 6) 备份目录权限
ls -ld /var/backups/backlinkpilot /var/backups/backlinkpilot/config
```

- 确认只有管理员拥有服务器 SSH 权限；不在聊天/文档/脚本中保存明文密码。
- 确认后台无多余管理员；离职/不再使用的账号及时禁用。
- 确认未开启付费搜索 API / AI；检查 `.env` 中 `SEARCH_PROVIDER=none`、`AI_ENABLED=false`、`EXTERNAL_API_*_LIMIT_USD=0`。
- 发现漏洞或凭据泄露：先改密钥/禁用账号/阻断入口，保留证据与审计日志，再向用户汇报；不要删除审计记录。

## 10. 资源与容量管理

- 单服务限额来自 `.env`（`POSTGRES/API/WORKER/WEB_MEM_LIMIT=256m`，`N8N_MEM_LIMIT=384m`，CPU 各 0.5）；不要随意提高，尤其不要占用 ShikakuCheck 余量。
- `docker compose ps`、`docker stats --no-stream` 观察；页面响应变慢时先看内存/swap 和慢查询。
- `postgres` 数据量增长慢（外链运营数据文本为主）；磁盘低于 20% 可用时清理旧备份/旧镜像（操作前确认不删数据卷）。
- 日志轮转已配置；如磁盘告警，优先 `du -sh /var/lib/docker/containers/*` 和备份目录排查，**不要**执行 `docker system prune --volumes`。

## 11. 故障场景速查

| 场景 | 处理 |
|---|---|
| 网站打不开（BacklinkPilot） | `docker compose ps`→ 看对应服务日志 → `curl 127.0.0.1:8101/api/v1/health/ready` → 若最近升级过，按 RUNBOOK 回滚镜像 |
| ShikakuCheck 打不开 | **立即停止对 BacklinkPilot/Caddy 的变更**；检查 `docker ps` 中 deploy 项目容器状态；若怀疑与 Caddy reload 有关，按 RUNBOOK 5.6 还原 Caddyfile 并 reload；向用户汇报；不要自行重启服务器/重建 ShikakuCheck |
| 证书过期/未签发 | 看 `docker logs deploy-caddy-1 --tail 100`；确认 DNS 灰云与 A 记录；恢复 Caddyfile 备份 |
| 磁盘满 | 清理旧备份（保留最近一份）、检查日志与镜像；不要删 postgres 数据卷 |
| 数据库无法启动 | 看 `docker compose logs postgres`；确认磁盘空间；不要删除卷；必要时从最近备份恢复到新环境并请用户确认 |
| Worker 不消费任务 | `docker compose logs worker --tail 100`；确认 `INTERNAL_API_TOKEN` 与 API 一致；检查 API 内部端点可达；必要时 `docker compose restart worker` |
| 登录失败/被锁 | 等待 15 分钟自动解锁，或用 CLI `unlock-user`；检查系统时间（`date`）与浏览器时间 |
| 备份 cron 没跑 | `crontab -l`、`tail -n 50 /var/log/backlinkpilot-backup.log`；确认脚本路径/权限；手动执行一次 |

完整的部署期排障见 `docs/RUNBOOK.md` 第 12 节。

## 12. 变更记录要求

每次生产变更（部署、升级、回滚、密钥变更、Caddy/DNS 修改、恢复）都要记录：

- 日期时间与操作人
- 变更内容与原因
- 执行命令/文件
- 验证结果（命令输出）
- 回滚方案及是否回滚
- 对 ShikakuCheck 的影响确认（未受影响也记录）

建议将记录追加到 `docs/CHANGE_LOG.md`（部署时由操作人填写，不包含任何密钥）。
