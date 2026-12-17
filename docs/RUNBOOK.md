# BacklinkPilot V1.0 生产部署与故障排查手册（RUNBOOK）

> 适用版本：V1.0 / 镜像标签 `1.0.0`。本手册用于**用户确认后**的生产部署；截至本手册编写时，**尚未对生产服务器执行任何部署、反向代理修改、DNS 修改、端口开放或重启操作**。

## 0. 先读：安全红线与需要你确认的事项

**部署原则（来自规格与 Sprint 0 决策）**

- 独立 Compose 项目 `backlinkpilot`，位于建议目录 `/opt/backlinkpilot`；绝不修改或重启现有 ShikakuCheck（`/opt/jpqm`、`deploy` 项目、`deploy-caddy-1` 的现有站点配置、`/opt/jpqm` 数据库）。
- 只绑定 `127.0.0.1`：`8100`（web）、`8101`（api）；数据库不暴露宿主机端口。`n8n` 默认关闭。
- 不重启服务器（重启会影响 ShikakuCheck）；服务器重启恢复验收需单独安排维护窗口并获你确认。
- 不启用付费搜索 API / AI（`SEARCH_PROVIDER=none`、`AI_ENABLED=false`、预算限额 0）；不启用 n8n（除非你单独确认）。
- 所有外部提交仍由人工确认；`AUTO_SUBMIT_ENABLED` / `AUTO_REGISTER_ENABLED` / `AUTO_EMAIL_ENABLED` 必须保持 `false`（脚本会拦截 true）。

**开始前需要你逐项确认（可以一次回复全部）**

| 编号 | 事项 | 风险/影响 | 推荐 |
|---|---|---|---|
| P1 | 允许把代码/镜像上传到服务器并部署到 `/opt/backlinkpilot` | 新增 4 个容器，占用约 1GB 上限（实际更低） | 推荐 |
| P2 | 允许在 Cloudflare 为 `backlink.shikakucheck.com` 新增 A 记录（灰云/仅 DNS）→ `47.79.87.163` | 仅新增子域名记录，不动主域名 | 推荐 |
| P3 | 允许把现有 `deploy-caddy-1` 接入 `backlinkpilot_net` 网络并追加站点配置 | 修改现有反向代理配置；按第 5 节先备份、validate 后再 reload，失败可还原 | 推荐（唯一需触碰现有容器的动作） |
| P4 | 是否现在启用 n8n | 额外约 384MB 内存上限，当前服务器余量紧张 | 暂不启用（Sprint 5 决策） |
| P5 | 重启验证：是否允许在维护窗口重启服务器验证“服务器重启后自动恢复” | 会短暂影响 ShikakuCheck 与 BacklinkPilot | 先用“只重启 BacklinkPilot 容器”验证；整机重启单独约时间 |

## 1. 部署拓扑

```text
Internet
  │  443/80
  ▼
deploy-caddy-1（现有 Caddy，deploy_default 网络）
  │  接入 backlinkpilot_net 后访问 backlinkpilot-web:3000
  ▼
backlinkpilot-web (127.0.0.1:8100 -> 3000)  ── backlinkpilot_net
  │
  ▼  http://api:8101
backlinkpilot-api (127.0.0.1:8101)  ── backlinkpilot_net + backlinkpilot_data
  │                                   ▲
  ▼                                   │
backlinkpilot-postgres（无宿主机端口，仅 backlinkpilot_data）  backlinkpilot-worker（仅内网）
```

- 容器：`backlinkpilot-postgres`、`backlinkpilot-api`、`backlinkpilot-worker`、`backlinkpilot-web`（`n8n` 为可选 profile，默认不启动）。
- 端口：`127.0.0.1:8100`（web）、`127.0.0.1:8101`（api）、可选 `127.0.0.1:8102`（n8n）；公网不直接暴露任何容器端口。
- 反向代理：服务器上实际是 **Caddy 容器**（不是宝塔/Nginx），配置文件在宿主机 `/opt/jpqm/deploy/caddy/Caddyfile`，以 `/etc/caddy:ro` 挂载进 `deploy-caddy-1`。Caddy 在 `deploy_default` 网络，默认无法访问 `backlinkpilot-web`，因此需要第 5 节的网络接入。

## 2. 部署前本地准备（不碰生产）

在 Windows 本地项目根执行：

```powershell
cd "E:\Dev_Program\Backlink Pilot"
.scriptscheck.ps1
```

必须看到“全部检查通过。”退出码 0。然后准备源码包与镜像包（**推荐本地构建后传到服务器**，避免 2GB 内存服务器上构建 Next.js 内存不足）：

```powershell
# 1) 仅打包 Git 跟踪的源码（不包含 .env、data、备份、密钥）
git archive --format=tar.gz -o ..\backlinkpilot-src-1.0.0.tar.gz HEAD

# 2) 构建/导出三个镜像（约几分钟，生成 data\exports\images\*.tar 和 .sha256）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\export-images.ps1
```

> 如本机架构不是 x86_64，或服务器不是 x86_64，请先确认：服务器 `uname -m` 预期为 `x86_64`；本地 Docker Desktop 默认构建 `linux/amd64` 镜像。源码包中的 `data/backups` 不随包上传。

## 3. 上传源码和镜像到服务器

以下命令在本地 PowerShell 执行（需要你能 SSH 登录 root@47.79.87.163；若你的 SSH 端口/用户不同，替换相应值）：

```powershell
scp ..\backlinkpilot-src-1.0.0.tar.gz root@47.79.87.163:/tmp/
scp .\data\exports\images\backlinkpilot-images-1.0.0-*.tar root@47.79.87.163:/tmp/
```

然后在服务器上（SSH 登录后）：

```bash
mkdir -p /opt/backlinkpilot
tar -xzf /tmp/backlinkpilot-src-1.0.0.tar.gz -C /opt/backlinkpilot
cd /opt/backlinkpilot
bash scripts/import-images.sh /tmp/backlinkpilot-images-1.0.0-<时间戳>.tar
# 预期输出 IMAGES_LOADED
```

> 不要覆盖或修改 `/opt/jpqm` 下任何文件；不要执行现有 deploy 项目的 compose 命令。

## 4. 配置生产 `.env` 并首次部署

### 4.1 生成生产环境变量

```bash
cd /opt/backlinkpilot
cp .env.example .env
chmod 600 .env
# 需要以下值；请把 CHANGE_ME_* 换成强随机值（不要含 @ : / 等 URL 特殊字符，数据库密码尤其注意）
nano .env
```

必须修改的关键项：

| 变量 | 生产值 / 说明 |
|---|---|
| `APP_ENV` | `production` |
| `APP_BASE_URL` | `https://backlink.shikakucheck.com` |
| `COOKIE_SECURE` | `true`（HTTPS） |
| `POSTGRES_PASSWORD` | 强随机密码（≥24 字符，无 `@ : /`） |
| `DATABASE_URL` | 与数据库密码一致，主机名保持 `postgres`：`postgresql+psycopg://backlinkpilot:<密码>@postgres:5432/backlinkpilot` |
| `SECRET_KEY` / `INTERNAL_API_TOKEN` | 各 ≥32 字符随机值（可用 `openssl rand -hex 32` 分别生成） |
| `FETCH_CONTACT_EMAIL` / `FETCH_USER_AGENT` | 真实联系邮箱（抓取礼貌标识） |
| `N8N_ENCRYPTION_KEY` | 若保留 n8n 配置，先填一个 32 字符以上随机值（不启用也需通过 compose 校验） |
| `BACKUP_DIR` | `/var/backups/backlinkpilot` |
| `BIND_ADDRESS` | `127.0.0.1`（禁止 `0.0.0.0`；部署预检会拒绝） |
| `TRUSTED_PROXIES` | API 实际 TCP 对端（Web 容器）在 `backlinkpilot_net` 的 IP/最小网段；**不要填 Caddy 地址**，禁止留空或 `0.0.0.0/0`、`::/0`（应用启动与部署预检都会拒绝） |
| 业务开关 | `AUTO_*`=false；`SEARCH_PROVIDER=none`；`AI_ENABLED=false`；`DEEPSEEK/BRAVE_SEARCH_ENABLED=false`；`N8N_ENABLED=false`；`NOTIFY_ENABLED=false` 保持默认 |
| `WORKFLOW_SCHEDULER_INTERVAL_SECONDS` | `60`（生产必填；旧变量 `LINK_SCHEDULER_INTERVAL_SECONDS` 仅兼容回退并打印弃用告警，旧值 `3600` 会导致调度延迟；缺失/非 60 会被部署预检拒绝） |
| `IMAGE_TAG` | `1.0.0` |

安全提醒：`.env` 权限保持 600；不要把其内容发到聊天/邮件；首次生成管理员密码不要写进 `.env`，使用第 4.3 节命令行交互创建。

### 4.2 部署（部署脚本需 `--confirm`）

```bash
cd /opt/backlinkpilot
# 只做配置预检（不调用 docker、不构建、不迁移、不启动容器）
bash scripts/deploy-prod.sh --precheck-only
# 校验镜像
docker compose config -q
docker images | grep backlinkpilot
# 执行部署（使用已导入镜像，不重新构建）
bash scripts/deploy-prod.sh --confirm --no-build
```

脚本第 1 步在调用 `docker compose config` 之前做 fail-closed 配置预检（纯 bash，不调用 docker）：`APP_ENV=production`、`COOKIE_SECURE=true`、`BIND_ADDRESS=127.0.0.1`、`AUTO_SUBMIT_ENABLED/AUTO_REGISTER_ENABLED/AUTO_EMAIL_ENABLED` 及所有 `AUTO_*` 开关显式为 `false`、`SEARCH_PROVIDER=none`、`AI_ENABLED/DEEPSEEK_SEARCH_ENABLED/BRAVE_SEARCH_ENABLED=false`、`N8N_ENABLED=false`、`WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60`、`TRUSTED_PROXIES` 非空且每项为合法 IP/CIDR（禁止 `0.0.0.0/0`、`::/0`）、密钥非占位且长度达标。任何一项不满足会汇总输出全部 `PRECHECK_FAIL` 并以非零退出，**不会执行 docker build、`alembic upgrade head` 或启动容器**；修正 `.env` 后重跑，不要绕过检查。

**旧部署配置迁移（调度间隔变量）**：若现有 `.env` 只有旧变量 `LINK_SCHEDULER_INTERVAL_SECONDS=3600`（或未设置新变量），必须写入 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60` 并重启 worker；旧变量仅作兼容回退，回退时 `docker compose logs worker` 会打印 `LINK_SCHEDULER_INTERVAL_SECONDS ... deprecated` 告警。验证：

```bash
docker compose exec -T worker python -c "from backlink_worker.config import WorkerConfig; print(WorkerConfig.from_env().workflow_scheduler_interval_seconds)"
# 期望输出 60；若为 3600 说明仍在回退旧变量
docker compose logs worker | grep -i LINK_SCHEDULER_INTERVAL_SECONDS || true
# 期望无输出（无弃用告警）
```
如确需启用 n8n，必须同时显式传入 `--allow-n8n`、在 `.env` 显式设置 `N8N_IMAGE` 并固定到具体版本或 sha256 摘要（禁止 `:latest`；compose 中该变量无默认值，留空时 `docker compose --profile n8n` 会直接报错）；默认部署拒绝 `N8N_ENABLED=true`。
预检通过后脚本执行其余步骤：检查端口 → 标记旧镜像为 `rollback-last` → 迁移前备份（首次无旧库则跳过）→ 使用现有镜像 → 启动 postgres 并等待健康 → `alembic upgrade head` → 启动 api/worker/web → 健康检查 + API/Web 探针，并输出报告 `logs/deploy-<时间戳>.log`。成功应看到 `DEPLOY_OK`。

> 若镜像包传不上去，也可在服务器执行 `bash scripts/deploy-prod.sh --confirm`（不加 `--no-build`）让服务器自行构建，但 2GB 内存服务器构建 Next.js 可能很慢或触发 swap，请先在维护时段确认；推荐使用本地构建好的镜像。

### 4.3 创建首个管理员（必须交互输入密码）

```bash
cd /opt/backlinkpilot
docker compose exec api python -m app.cli create-admin --email admin@example.com --display-name 管理员
```

密码要求：至少 12 位，含大写、小写、数字、特殊字符四类；首次登录会要求修改密码。随后用浏览器访问（经 Caddy HTTPS，见第 5 节）`https://backlink.shikakucheck.com/login`。

可选只读验证：

```bash
docker compose ps
curl -fsS http://127.0.0.1:8101/api/v1/health/ready
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8100/login   # 预期 200
docker compose exec -T api alembic current                              # 预期 5d7e9b1c3a20 (head)
```

## 5. 反向代理（Caddy）接入（P3 确认后执行）

> Caddy 配置曾于 2026-12-08 被覆盖（见 `docs/SERVER_PREFLIGHT_REPORT.md`）。因此**每次修改前必须备份**，修改后先 `validate`，再 `reload`（不重启容器，不影响 ShikakuCheck 现有站点），并确认现有站点仍正常。

### 5.1 确认当前容器与配置路径（只读）

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'
ls -la /opt/jpqm/deploy/caddy/
```

确认 Caddy 容器名为 `deploy-caddy-1`、镜像是预检时的 `jpqm-caddy:2.11.9-br`（若名称不同，以下替换成实际名称）。不要凭猜测修改。

### 5.2 备份现有 Caddyfile（备份放到不会影响 Caddy 加载的目录）

```bash
TS=$(date +%Y%m%d-%H%M%S)
cp /opt/jpqm/deploy/caddy/Caddyfile /root/Caddyfile.backup-$TS
ls -l /root/Caddyfile.backup-$TS
```

### 5.3 将 BacklinkPilot web 接入 Caddy 所在网络（无需重启）

```bash
# 只新增网络连接，不重启 Caddy，不改 ShikakuCheck 配置
docker network connect backlinkpilot_net deploy-caddy-1
# 验证 Caddy 已在 backlinkpilot_net 中：
docker inspect deploy-caddy-1 --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}'
```

> 说明：这一步让 Caddy 能解析并访问 `backlinkpilot-web:3000`。如果以后 Caddy 容器被重建（例如升级或 compose 重建），这个额外网络连接可能丢失，需要重新执行本步。若你希望完全不触碰现有 Caddy 的网络连接，替代方案是单独起一个反向代理容器/改绑端口，但会多占内存，需要另行方案确认。

### 5.4 追加站点配置

把 `deploy/caddy/backlinkpilot.caddy.snippet` 的内容追加到 `/opt/jpqm/deploy/caddy/Caddyfile` 末尾（**追加，不替换**；不要改原有站点块）：

```bash
# 防止重复追加：先确认现有 Caddyfile 中还没有 backlink.shikakucheck.com
grep -n "backlink.shikakucheck.com" /opt/jpqm/deploy/caddy/Caddyfile && echo "已存在同名站点块，停止追加，先人工核对！" || \
cat /opt/backlinkpilot/deploy/caddy/backlinkpilot.caddy.snippet >> /opt/jpqm/deploy/caddy/Caddyfile
```

在 reload 前先展示差异并校验：

```bash
diff -u /root/Caddyfile.backup-$TS /opt/jpqm/deploy/caddy/Caddyfile
docker exec deploy-caddy-1 caddy validate --config /etc/caddy/Caddyfile
```

确认 diff 只有新增的 `backlink.shikakucheck.com` 站点块且 validate 输出 `Valid configuration` 后，再热加载：

```bash
docker exec deploy-caddy-1 caddy reload --config /etc/caddy/Caddyfile
```

### 5.5 验证 Caddy 与现有站点

```bash
# 先看 DNS（需先完成第 6 节 DNS 记录）
getent hosts backlink.shikakucheck.com || true
# 等待 Caddy 自动申请证书后验证
curl -I --max-time 15 https://backlink.shikakucheck.com/login      # 预期 200
curl -I --max-time 15 https://shikakucheck.com/                    # 现有站点仍正常（按实际主页路径）
```

常见情况：首次访问若 502，检查 `docker network inspect backlinkpilot_net` 是否有 Caddy 和 web、`docker logs deploy-caddy-1 --tail 50` 是否有 DNS/证书错误；DNS 刚生效时证书申请可能需等待 1–2 分钟。

### 5.6 反向代理回滚

```bash
cp /root/Caddyfile.backup-<TS> /opt/jpqm/deploy/caddy/Caddyfile
docker exec deploy-caddy-1 caddy validate --config /etc/caddy/Caddyfile
docker exec deploy-caddy-1 caddy reload --config /etc/caddy/Caddyfile
# 可选：断开额外网络
docker network disconnect backlinkpilot_net deploy-caddy-1
# 验证现有站点与 BacklinkPilot 状态
curl -I --max-time 15 https://shikakucheck.com/
```

## 6. Cloudflare DNS（P2 确认后执行）

在 Cloudflare 控制台，为 `shikakucheck.com` 新增记录：

- 类型：`A`
- 名称：`backlink`
- IPv4：`47.79.87.163`
- 代理状态：**仅 DNS（灰云）**——必须灰云，避免 Cloudflare 代理干扰 Caddy 自动 ACME 证书签发（沿用 Sprint 0 推荐默认值）
- TTL：自动

本地验证：

```powershell
nslookup backlink.shikakucheck.com
# 预期解析到 47.79.87.163
```

> 只新增子域名记录，不要修改 `shikakucheck.com` 主站记录。DNS 未生效前不要反复 reload Caddy。

## 7. 部署后验收清单

| 项目 | 命令/操作 | 预期 |
|---|---|---|
| 容器健康 | `docker compose ps` | 4 个核心容器 `healthy` |
| API 存活/就绪 | `curl -fsS http://127.0.0.1:8101/api/v1/health/ready` | HTTP 200 |
| 登录页（本机回环） | `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8100/login` | 200 |
| 公网 HTTPS 登录页 | 浏览器打开 `https://backlink.shikakucheck.com/login` | 证书有效、页面正常 |
| 管理后台权限 | 用管理员登录 → 访问 /dashboard；创建/禁用测试账号验证角色 | 未登录跳转 /login；无权限接口返回 403 |
| 修改密码/退出 | 首次登录提示修改密码；退出后会话失效 | 符合 Sprint 1 安全设计 |
| 数据库迁移版本 | `docker compose exec -T api alembic current` | `5d7e9b1c3a20 (head)` |
| 备份与恢复演练 | 见 `docs/BACKUP_RESTORE.md` | `BACKUP_DONE` + `RESTORE_OK` |
| ShikakuCheck 未受影响 | 浏览器/curl 访问主站，检查容器未被重启（看 `docker ps` 的 Up 时间） | 正常 |
| 端口暴露检查 | `ss -ltn` 查看 8100/8101 仅 127.0.0.1 | 无 0.0.0.0 暴露 |
| 重启恢复（容器级，安全） | `docker compose restart api worker web`；或重启单个容器 | 自动恢复 healthy，API/页面 200 |
| 整机重启恢复（需维护窗口确认） | 见第 10 节 | 重启后 4 容器与 Caddy、ShikakuCheck 均恢复 |

## 8. 备份定时任务与运维

生产备份 cron 安装步骤见 `docs/BACKUP_RESTORE.md` 第 4 节；日常巡检见 `docs/OPERATIONS.md`。部署完成后务必先手动备份一次，再按确认后的时间点加 cron。

## 9. 回滚

### 9.1 应用回滚（不影响 ShikakuCheck）

```bash
cd /opt/backlinkpilot
bash scripts/rollback.sh --confirm --reason "说明回滚原因"
```

脚本只停/启 `backlinkpilot-api` / `backlinkpilot-worker` / `backlinkpilot-web`，使用部署时标记的 `rollback-last` 镜像（由 `scripts/deploy-prod.sh` 在构建前打标），等待 healthy 并检查 API；不停止 postgres，不碰 Caddy/ShikakuCheck，不删除备份。记录写入 `logs/rollback-<时间戳>.log`（原因 + 时间 + 结果）。

### 9.2 数据库回滚

- 若本次发布执行了不兼容迁移：优先评估 `alembic downgrade`（迁移在 Sprint 6 之前已做过空库升级/降级/再升级回环测试），或使用部署前自动备份按 `docs/BACKUP_RESTORE.md` 第 6 节恢复到临时/正式库。
- **不要在未确认前删除或覆盖原始备份**；恢复前先停 api/worker；记录原因与时间。
- 回滚完成后确认 `curl -fsS http://127.0.0.1:8101/api/v1/health/ready` 与页面正常，再向用户汇报。

## 10. 服务器重启恢复验收（P5 确认后执行）

> 重启服务器会短暂中断 ShikakuCheck 与 BacklinkPilot，**必须单独获得用户确认并选择低峰维护窗口**。Sprint 6 不会擅自执行。

重启前：

1. 确认所有容器策略为 `restart: unless-stopped`（compose 已配置）；确认 Docker 服务开机自启状态只读检查：`systemctl is-enabled docker`（若未 enabled，需用户确认后才可修改）。
2. 记录当前 `docker ps`、`curl` 结果与 `df -h`。
3. 通知维护窗口。

重启后验证：

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}'
curl -fsS http://127.0.0.1:8101/api/v1/health/ready
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8100/login
curl -I --max-time 15 https://shikakucheck.com/
curl -I --max-time 15 https://backlink.shikakucheck.com/login
```

若 BacklinkPilot 未自动启动：查看 `docker ps -a`、`docker logs backlinkpilot-postgres`；只对 BacklinkPilot 执行 `cd /opt/backlinkpilot && docker compose up -d`；若 Caddy 未恢复或网络连接丢失，先检查 `docker ps -a` 与 `docker network inspect backlinkpilot_net`，不得直接修改 ShikakuCheck 配置，先向用户汇报。

## 11. n8n 可选启用（P4 确认后执行，默认关闭）

```bash
cd /opt/backlinkpilot
# 1) 初始化独立 n8n 数据库/用户（脚本幂等，仅操作 postgres 内 n8n 库；需先在 .env 设置 N8N_DB_PASSWORD）
bash scripts/init-n8n-db.sh
# 2) 设置 N8N_ENABLED=true；生产请把 N8N_IMAGE 固定到已验证版本（不要用 latest）
nano .env
# 3) 启动 n8n（仅 127.0.0.1:8102 映射）
docker compose --profile n8n up -d n8n
docker compose --profile n8n ps
# 4) 通过 SSH 隧道在本地浏览器访问首次设置页（不要把 8102 直接开放公网）
# 本地 PowerShell： ssh -L 8102:127.0.0.1:8102 root@47.79.87.163
# 浏览器打开 http://127.0.0.1:8102 并创建 n8n 管理员
```

然后按 `docs/N8N_WORKFLOW_GUIDE.md` 导入 6 个 JSON 工作流并验证。n8n 启用后如需公网访问，需单独设计受保护路径（不在本次默认范围）。暂不建议启用：当前服务器可用内存约 1GB。

## 12. 故障排查

| 现象 | 检查命令 | 处理 |
|---|---|---|
| 容器一直 unhealthy | `docker compose ps`；`docker compose logs api --tail 100`；`docker inspect backlinkpilot-api --format '{{json .State.Health}}'` | 先看日志中错误；数据库密码/URL 不一致常见；确认 postgres healthy |
| API 启动即退出 | `docker compose logs api --tail 100` | 检查 `.env`：`SECRET_KEY`/`INTERNAL_API_TOKEN` ≥32 字符、数据库密码不含 URL 特殊字符、`AUTO_*` 不能为 true、生产 `COOKIE_SECURE=true` |
| 登录页 502（经 Caddy） | `docker logs deploy-caddy-1 --tail 50`；`docker network inspect backlinkpilot_net` | 确认 Caddy 已 `docker network connect`；确认 `backlinkpilot-web` healthy；确认 Caddyfile 里是 `backlinkpilot-web:3000` |
| HTTPS 证书未签发 | `docker logs deploy-caddy-1 --tail 100`；`nslookup backlink.shikakucheck.com` | 确认 DNS 灰云且指向 47.79.87.163；等待 1–2 分钟；不要频繁重试 |
| 迁移失败 | `docker compose run --rm api alembic current`；`docker compose logs postgres --tail 100` | 若首次部署：确认库为空/密码正确；若升级：从部署前备份恢复或修复后重试；不要删数据卷 |
| 备份失败 | `docker compose ps`；`df -h`；`tail -50 /var/log/backlinkpilot-backup.log` | 清理磁盘/旧备份；确认 postgres healthy；确认服务端 .env 的 `BACKUP_DIR=/var/backups/backlinkpilot` 且运行用户有写权限 |
| 磁盘空间不足 | `docker system df`；`du -sh /var/backups/*`；`docker compose logs --tail 50` | 清理旧备份、旧镜像/构建缓存（`docker image prune` 需用户确认，不要动 ShikakuCheck 镜像）；日志已限制 10m×3 |
| 内存紧张/容器被 OOM | `docker stats --no-stream`；`free -m`；`dmesg | tail` | 保持 n8n 关闭；不要同时跑构建；确需调整限额先评估不影响 ShikakuCheck |
| 页面显示异常但 API 正常 | `docker logs backlinkpilot-web --tail 100`；`curl -I http://127.0.0.1:8100/login` | 查看 Next.js 日志；回滚镜像（第 9 节） |
| n8n 无法访问或工作流失败 | `docker compose --profile n8n logs n8n --tail 100`；`bash scripts/init-n8n-db.sh` | 确认 n8n 库/账号已创建、`INTERNAL_API_TOKEN` 与 API 一致；工作流用 `$env` 读取地址与令牌 |

## 13. 回滚/恢复联系人速查（只读命令）

```bash
cd /opt/backlinkpilot
docker compose ps
docker compose logs --tail 100 api worker web postgres
curl -fsS http://127.0.0.1:8101/api/v1/health/ready
ls -lh /var/backups/backlinkpilot/daily/ /var/backups/backlinkpilot/weekly/
docker images | grep backlinkpilot
```

> 任何涉及生产服务器、Caddy、DNS、端口、重启、付费 API 的操作，都先向用户说明要执行的命令、风险和回滚方式，获得明确确认后再执行。
