# BacklinkPilot V1.0 备份与恢复手册（BACKUP_RESTORE）

> 适用版本：V1.0（镜像标签 1.0.0）。本手册覆盖 **BacklinkPilot 自己的数据库** 与关键配置；**不涉及、不修改 ShikakuCheck 的数据库和备份**（ShikakuCheck 现有每天 04:15 的 pg_dump 备份保持不变）。

## 1. 备份策略

| 项目 | 内容 |
|---|---|
| 备份对象 | PostgreSQL 数据库 `backlinkpilot`（Compose 服务 `postgres`） |
| 备份方式 | `pg_dump -Fc`（自定义格式，支持高效恢复；不使用直接拷贝数据卷） |
| 备份目录 | 生产：`/var/backups/backlinkpilot`；本地：`data/backups` |
| 目录结构 | `daily/` 每日备份；`weekly/` 每周备份；`config/` `.env` 受限副本 |
| 保留策略 | daily 默认保留 7 份；weekly 默认保留 4 份（可用 `BACKUP_DAILY_KEEP` / `BACKUP_WEEKLY_KEEP` 调整；周日或加 `--weekly` 生成 weekly） |
| 备份时间 | 建议生产每天 **03:30**（Asia/Shanghai），避开 ShikakuCheck 现有 04:15 备份；Sprint 6 只提供脚本，**cron 尚未在服务器安装**，需在部署确认后按第 4 节配置 |
| 配置备份 | 脚本会把 `.env` 复制到 `config/.env.<时间戳>`（Linux 下 `chmod 600`）。该文件含密钥，禁止提交 Git、禁止放进普通云盘；正式环境建议额外离线加密保存 |
| 异地备份 | V1.0 脚本不自动上传异地（避免在未确认前接入云存储/产生费用）。建议人工定期把 `daily` 最新备份复制到本机或其他安全位置 |
| 校验 | 每次备份后自动在容器内执行 `pg_restore -l` 校验备份可读；恢复脚本会自动统计关键表行数 |
| RPO / RTO | 每日备份下 RPO ≤ 24 小时；单机本地恢复预计 5–15 分钟（取决于数据量），实际以恢复演练为准 |

> 注意：`postgres` 使用命名卷 `backlinkpilot_postgres_data`，但**备份不通过拷贝卷文件**；只使用逻辑备份 `pg_dump`，避免数据库运行期间文件不一致。

## 2. 脚本清单

| 脚本 | 运行环境 | 用途 |
|---|---|---|
| `scripts/backup-db.ps1` | Windows 本地 | 本地开发库备份（已实测） |
| `scripts/restore-db.ps1` | Windows 本地 | 本地恢复到验证库（已实测） |
| `scripts/backup-db.sh` | Linux 服务器 / WSL | 生产备份（语法检查通过，待服务器首次实跑） |
| `scripts/restore-db.sh` | Linux 服务器 / WSL | 生产恢复（语法检查通过，待服务器恢复演练） |

脚本从项目根目录的 `.env` 读取 `POSTGRES_DB` / `POSTGRES_USER` / `BACKUP_DIR` 等变量，必须在项目根目录或通过脚本路径执行（脚本会自动切到项目根）。依赖 `docker compose` 与当前用户的 Docker 权限。

## 3. 备份操作

### 3.1 本地 Windows（已实测）

在项目根目录执行：

```powershell
cd "E:\Dev_Program\Backlink Pilot"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup-db.ps1
```

- 备份输出：`data/backups/daily/backlinkpilot-<yyyyMMdd-HHmmss>.dump`
- 需要生成周备份可加 `-Weekly`；不想复制 `.env` 可加 `-SkipEnv`
- 本次实测：备份成功，文件 71,372 字节，`pg_restore -l` 校验通过。

### 3.2 Linux 服务器（部署后配置）

```bash
cd /opt/backlinkpilot
bash scripts/backup-db.sh
# 需要立即生成周备份时：
bash scripts/backup-db.sh --weekly
```

成功输出示例：`BACKUP_DONE /var/backups/backlinkpilot/daily/backlinkpilot-20261215-033000.dump`

### 3.3 首次运行前确认

1. `cd /opt/backlinkpilot` 且 `.env` 已就绪，`docker compose ps` 显示 `backlinkpilot-postgres` 为 `healthy`。
2. 备份目录磁盘空间充足（建议至少保留 2GB 可用；`df -h /var/backups`）。
3. 首次手动执行一次并看到 `BACKUP_DONE`，再配置 cron。

## 4. 定时备份（生产，需用户确认后执行）

以 `root` 登录服务器，执行 `crontab -e`，加入一行（每天 03:30，日志追加到 `/var/log/backlinkpilot-backup.log`）：

```cron
30 3 * * * cd /opt/backlinkpilot && /usr/bin/bash scripts/backup-db.sh >> /var/log/backlinkpilot-backup.log 2>&1
```

说明：

- 脚本在周日自动额外写 `weekly/`，不需要第二条 cron。
- 确认系统时区：`timedatectl`；如不是 Asia/Shanghai，请换算时间或设置 `TZ`（`cron` 不支持 `TZ=...` 行在部分系统有效，最稳妥是按服务器本地时区调整小时）。
- 验证 cron 生效：第二天查看 `tail -n 30 /var/log/backlinkpilot-backup.log` 应出现 `BACKUP_DONE`，并确认 `ls -lh /var/backups/backlinkpilot/daily` 有新文件。
- 如需限制日志体积，可另配 logrotate；V1.0 可手动清理旧日志。
- **不要在服务器上执行本地开发用的 `local-up.ps1` 或改动 `/opt/jpqm`**。

## 5. 恢复演练（恢复到临时库，不覆盖正式库）

恢复脚本默认目标库为 `backlinkpilot_restore`：会删除并重建这个临时库，然后导入备份，**不会碰正式库 `backlinkpilot`**。适合每次部署前或每月一次验证备份可用。

### 5.1 本地 Windows（已实测）

```powershell
cd "E:\Dev_Program\Backlink Pilot"
$f = (Get-ChildItem .\data\backups\daily\backlinkpilot-*.dump | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore-db.ps1 -File $f -TargetDb backlinkpilot_restore
# 查看统计后，可删除临时验证库：
docker compose exec -T postgres psql -U backlinkpilot -d postgres -c "DROP DATABASE IF EXISTS backlinkpilot_restore WITH (FORCE);"
```

本次实测输出：`users=4`、`audit_logs=64`、`alembic_version=5d7e9b1c3a20`，并输出 `RESTORE_OK`。

### 5.2 Linux 服务器（部署后演练）

```bash
cd /opt/backlinkpilot
ls -lh /var/backups/backlinkpilot/daily/
bash scripts/restore-db.sh /var/backups/backlinkpilot/daily/<最新备份>.dump
# 记录输出 users=... / audit_logs=... / alembic_version=... 和 RESTORE_OK
# 演练后清理临时库（可选）：
docker compose exec -T postgres psql -U backlinkpilot -d postgres -c "DROP DATABASE IF EXISTS backlinkpilot_restore WITH (FORCE);"
```

恢复脚本只使用来自 `.env` 的数据库用户名（默认也是 `POSTGRES_USER`），**不需要**在命令行输入密码。

## 6. 正式库恢复（紧急，需用户确认）

> 风险：会删除并重建目标库 `backlinkpilot`，期间未提交的数据会丢失。操作前必须先停止写入（api/worker），确认要恢复的备份文件与时间点，并确保不影响 ShikakuCheck。

推荐步骤（每个动作先向用户说明并获得确认）：

1. 停写（只停 BacklinkPilot 的 api、worker，保留 postgres 和 web；不影响 ShikakuCheck）：
   ```bash
   cd /opt/backlinkpilot
   docker compose stop api worker
   ```
2. （可选）先对当前库再做一次临时备份，避免选错文件：
   ```bash
   bash scripts/backup-db.sh
   ```
3. 恢复到正式库（必须显式确认覆盖）：
   ```bash
   ALLOW_OVERWRITE=1 bash scripts/restore-db.sh /var/backups/backlinkpilot/daily/<选定备份>.dump backlinkpilot
   ```
4. 启动 api/worker/web，并等待健康：
   ```bash
   docker compose start api worker
   docker compose ps
   curl -fsS http://127.0.0.1:8101/api/v1/health/ready
   ```
5. 验证：`docker compose exec -T api alembic current` 应为 `5d7e9b1c3a20 (head)`；登录后台抽查审计日志/外链数据；记录恢复原因、时间、使用的备份文件。
6. 若恢复了旧备份而镜像仍为新版本：先确认数据库版本与代码兼容；如回滚镜像，按 `docs/RUNBOOK.md` 第 9 节执行 `scripts/rollback.sh`。

**禁止**：直接删除数据卷 `backlinkpilot_postgres_data` 来“恢复”；删除任何原始备份；在未确认前重启 ShikakuCheck 或 Caddy。

## 7. 配置（.env）恢复

`.env` 不在数据库备份内，脚本只做受限目录副本 `config/.env.<时间戳>`。

- 本地恢复：从 `data/backups/config/.env.<时间戳>` 复制回项目根 `.env`。
- 生产恢复：从 `/var/backups/backlinkpilot/config/.env.<时间戳>` 复制到 `/opt/backlinkpilot/.env`，执行 `chmod 600 .env`，再执行 `docker compose config -q` 校验；如更换了 `SECRET_KEY`，所有现有会话会失效（需要重新登录）。
- 绝不要把 `.env` 或含密钥的备份提交到 Git、粘贴到聊天或公开位置。

## 8. 常见问题

| 现象 | 排查 |
|---|---|
| `pg_dump failed` | 确认 `backlinkpilot-postgres` 正在运行且 healthy；`docker compose ps`；查看 `docker compose logs postgres`；检查磁盘空间 |
| `No space left on device` | 清理旧备份（保留至少最近 1 份 daily + weekly）、清理系统日志；检查 `df -h` |
| 恢复失败 `pg_restore: error` | 确认备份文件未损坏：`docker compose exec -T postgres pg_restore -l /tmp/...` 或重新从备份目录选取；确认目标库没有连接（脚本用 WITH (FORCE)） |
| 恢复后 API 启动失败 | 检查迁移版本是否与镜像匹配：`docker compose exec -T api alembic current`；查看 `docker compose logs api` |
| 备份脚本在本地报路径错误 | 在项目根执行；确认 PowerShell 5.1+；检查 `.env` 中 `POSTGRES_DB/USER` 是否存在 |

## 9. 验收记录

- 本地备份：通过（`scripts/backup-db.ps1` 实跑，`BACKUP_DONE`）
- 本地恢复：通过（`scripts/restore-db.ps1` 实跑，`RESTORE_OK`，回读 users/audit_logs/alembic_version）
- Linux 脚本语法：`bash -n scripts/backup-db.sh scripts/restore-db.sh` 通过（服务器实跑待部署确认后执行）
- 生产定时备份：未安装（待用户确认生产部署后按第 4 节配置）
