# SERVER_PREFLIGHT_REPORT — BacklinkPilot V1.0（Sprint 0）

- 检查日期：2026-12-15（Asia/Shanghai）
- 检查对象：ShikakuCheck 生产服务器（`47.79.87.163`）
- 检查性质：**只读预检**。未安装软件、未修改配置、未重启服务、未新建容器、未开放端口、未购买任何 API。
- 原始证据：[docs/evidence/server-preflight-2026-12-15.txt](evidence/server-preflight-2026-12-15.txt)（由 [scripts/preflight/server-preflight.sh](../scripts/preflight/server-preflight.sh) 在服务器上直接执行生成）
- 正式规格：[BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md](../BacklinkPilot_V1.0_开发规格与DeepSeek_Harness任务书.md)

---

## 1. 结论摘要

| 项目 | 结论 |
|---|---|
| 服务器基础环境 | ✅ 可运行 Docker 应用；OS 为 Alibaba Cloud Linux 3，内核 5.10，Docker 26.1.3 + Compose v2.27.0，NTP 已同步 |
| 服务器地域 | 阿里云元数据返回 `ap-northeast-1a`（东京）；对日本市场有利；具体以控制台为准 |
| CPU | ⚠️ 2 vCPU（1 物理核 2 线程），检查时 load average 约 0.9–1.2；新增任务需限并发、限 CPU |
| 内存 | ⚠️ **主要瓶颈**：总内存 1870 MB，可用约 1.0–1.1 GB（检查时为 1091 MB）；swap 2 GB 且 `vm.swappiness=0` |
| 磁盘 | ✅ 根分区 40 GB，已用 19 GB，可用 19 GB（50%）；Docker 镜像/构建缓存有约 9 GB 可回收但不急于处理 |
| 端口 | ✅ `8100–8105` 全部空闲；现有 80/443 由 Caddy 容器占用；22 为 SSH；111 rpcbind 为既有安全观察项 |
| 反向代理现状 | ❌ **没有宝塔面板，也没有宿主 nginx**；实际反向代理是现有 Caddy 容器（`deploy-caddy-1`，镜像 `jpqm-caddy:2.11.9-br`） |
| ShikakuCheck 运行方式 | Docker Compose 项目 `deploy`，位于 `/opt/jpqm/deploy/docker-compose.prod.yml`；包含 db/api/admin/web/caddy 五个服务，全部无资源限制 |
| Caddy 配置风险 | ⚠️ 现网 `/opt/jpqm/deploy/caddy/Caddyfile` 与生产栈共用；文件注释记录 2026-12-08 曾因部署覆盖丢失手写站点块；改动前必须备份并确认由谁维护 |
| 备份现状 | 现有 ShikakuCheck 每天 04:15 由宿主机 cron 做 `pg_dump -Fc` 到 `/var/backups`，保留 14 天；**仅本机备份**；BacklinkPilot 备份尚未建立 |
| 外网出站 | ✅ 可达 DeepSeek API、Docker Hub、GitHub、Brave；`shikakucheck.com` 通过 Caddy 正常返回 200 |
| 搜索 API | ✅ 有几家可选，但 **Google CSE 新客户不可用、Bing 已退役**；首推零成本的 RSS/种子/CSV 先行；付费首选候选 DeepSeek Search API（$0.75/1000 次成功请求），Brave 备选（需核条款） |
| 是否可进入 Sprint 1 | ✅ 可以，但 **Sprint 1 只在本地开发，不动服务器**；生产部署留到 Sprint 6 并在用户逐项确认后执行 |
| 是否可在当前 2GB 内存上同时部署全部 5 个新服务 | ⚠️ **不建议**；建议核心 4 服务（postgres/api/worker/web）并设内存上限，n8n 延后或在 Sprint 5 前升级到 4GB 内存 |

**一句话结论**：服务器可以承载 BacklinkPilot，但内存余量偏紧、反向代理实际是 Caddy 而非宝塔 Nginx。建议 Sprint 1–5 全部在本地开发与测试，Sprint 6 部署时采用「4 个核心服务 + 严格资源限额」方案，n8n 待资源确认后再启用。现有 ShikakuCheck 生产环境本次未做任何改动。

---

## 2. 检查方式与边界

- 通过既有 SSH 管理通道（root，密码方式，凭据保存在本机 `.local` 文件中，未写入任何文档或日志）连接服务器执行只读命令。
- 使用项目内只读脚本 `scripts/preflight/server-preflight.sh`，输出保存到 `docs/evidence/server-preflight-2026-12-15.txt`。
- 额外只读查看：`docker inspect` 标签/挂载、`/opt` 目录、现有 compose 文件、Caddyfile 的路由行、root crontab、`/var/backups`、阿里云实例元数据（region/zone）。
- **未做**：未读取或输出现有 `.env` 密钥；未修改任何文件；未执行 `docker compose up/down/restart`；未 `systemctl restart`；未改 Caddy；未改防火墙/安全组；未拉取新镜像；未调用任何付费 API；未在服务器上写入任何文件（脚本通过 stdin 执行，不落盘到服务器）。
- 数据库与业务内容不在本次预检范围内（只读环境层面）。

---

## 3. 服务器基础信息

| 项 | 值 |
|---|---|
| 主机名 | `iZ6we0orb3n3k9dbbinl5xZ`（阿里云 ECS） |
| 公网 IP / 域名 | `47.79.87.163`；`shikakucheck.com`、`www.shikakucheck.com` 的 A 记录指向此 IP |
| 地域 | `ap-northeast-1a`（阿里云元数据）；以控制台为准 |
| 操作系统 | Alibaba Cloud Linux 3.2104 U12 (OpenAnolis Edition) |
| 内核 | `5.10.134-19.1.al8.x86_64` |
| 架构 | x86_64 |
| 运行时长 | 约 32 天（检查时） |
| 时区 / 时间同步 | Asia/Shanghai (CST)；NTP active，System clock synchronized: yes |
| 文件描述符上限 | `ulimit -n` = 65535 |
| CPU | 2 vCPU（Intel Xeon Platinum，1 物理核 / 2 线程） |
| 内存 | 总计 1870 MB；已用约 779 MB；buff/cache 约 321 MB；**可用约 1091 MB** |
| Swap | `/swapfile` 2 GB，已用约 293 MB；`vm.swappiness=0` |
| 根分区 | `/dev/vda3` ext4，40 GB，已用 19 GB（50%），可用 19 GB；inode 使用 19% |
| 负载 | load average 约 0.91 / 1.24 / 0.90（检查时刻） |
| 主要目录占用 | `/var/log` 411 MB；`/opt` 117 MB；`/var/backups` 7.2 MB |

> 说明：`vm.swappiness=0` 表示系统尽量不使用 swap，内存紧张时更容易触发 OOM Killer。这对「新增容器」是重要风险点，详见第 8 节。

---

## 4. Docker 与现有容器

### 4.1 Docker 环境

| 项 | 值 |
|---|---|
| Docker Engine | 26.1.3 |
| Docker Compose | v2.27.0（`docker compose` 插件） |
| 服务状态 | `docker.service` active |
| `/etc/docker/daemon.json` | 不存在（默认配置，未配日志大小限制） |
| 镜像 | 59 个，总计 5.723 GB；被使用 8 个；可回收 4.915 GB（85%） |
| 构建缓存 | 131 项，4.158 GB，可回收 4.158 GB |
| 本地卷 | 4 个（3 个使用中），82.8 MB |

### 4.2 正在运行的容器（检查时刻）

| 容器 | 镜像 | 端口 | 内存占用 | 归属 / 说明 |
|---|---|---|---|---|
| `deploy-caddy-1` | `jpqm-caddy:2.11.9-br` | `0.0.0.0:80`, `0.0.0.0:443`（tcp+udp） | 17.8 MiB | 生产项目 `deploy`；实际反向代理 |
| `deploy-web-1` | `deploy-web` | 内部 3000/4100 | 107.5 MiB | ShikakuCheck 主站（Next.js 风格 Node 服务） |
| `deploy-api-1` | `deploy-api` | 内部 3000/4100 | 106.8 MiB | ShikakuCheck API |
| `deploy-admin-1` | `deploy-admin` | 内部 3000/4100 | 33.0 MiB | ShikakuCheck 管理端（`/admin` 路径） |
| `deploy-db-1` | `postgres:18-alpine` | 内部 5432 | 41.5 MiB | ShikakuCheck 数据库，卷 `deploy_pgdata` |
| `bq-or-bust` | `bq-or-bust-app` | `127.0.0.1:3000` | 34.4 MiB | 独立容器，接入 `deploy_default` 网络，由 Caddy 反代 `game.waystoneai.online` |
| `waystone` | `waystone:latest` | 内部 3000 | 22.6 MiB | 独立容器，接入 `deploy_default`，由 Caddy 反代 `waystoneai.online` |
| `blog` | `nginx:1.27-alpine` | 内部 80 | 2.3 MiB | 独立容器，接入 `deploy_default`，由 Caddy 反代 `blog.waystoneai.online` |

- 以上容器**均未设置内存/CPU 限制**（`mem_limit=0`、`nano_cpus=0`），重启策略均为 `unless-stopped`。
- 现有容器总内存约 **366 MiB**（检查时刻）；宿主 `dockerd` 亦占用约 195 MB。
- 网络：`deploy_default`、`bq-or-bust_default`、`bridge`、`host`、`none`。命名的卷：`deploy_pgdata`、`deploy_caddy_data`、`deploy_caddy_config`。

### 4.3 现有 ShikakuCheck 生产栈（只读观察）

- Compose 项目：`deploy`，工作目录 `/opt/jpqm/deploy`，文件 `docker-compose.prod.yml`（修改时间 2026-12-05）。
- `/opt/jpqm` 是 Git 仓库，远端为 `https://github.com/roykim26/jp_qualification_media.git`。
- 服务：
  - `db`：`postgres:18-alpine`；数据库 `qualification_media`，用户 `qualification_prod`；卷挂载到 `/var/lib/postgresql`；带 healthcheck。
  - `api`：Node 服务 `dist/services/api/src/server.js`，容器内端口 4100。
  - `admin`：Node 服务 `dist/apps/admin/src/server.js`，容器内端口 3002；通过 `ADMIN_AUTH_USERS` 配置管理员。
  - `web`：Node 服务 `dist/apps/web/src/server.js`，容器内端口 3000；`SITE_ORIGIN=https://shikakucheck.com`。
  - `caddy`：`jpqm-caddy:2.11.9-br`；挂载 `/opt/jpqm/deploy/caddy → /etc/caddy:ro`、`/opt/jpqm/deploy/caddy-logs → /var/log/caddy`，以及卷 `caddy_data`、`caddy_config`；依赖 web/admin 健康。
- 现有栈没有资源限制、没有配置 Docker 日志轮转（`/etc/docker/daemon.json` 不存在），日志写入 `caddy-logs` 卷/目录。

---

## 5. 端口、DNS、防火墙与网络

### 5.1 当前监听端口

| 端口 | 进程 | 说明 |
|---|---|---|
| 22/tcp | sshd | SSH 管理入口（IPv4/IPv6） |
| 80/tcp、443/tcp、443/udp | docker-proxy → `deploy-caddy-1` | Caddy 对外提供 HTTP/HTTPS |
| 127.0.0.1:3000 | docker-proxy → `bq-or-bust` | 仅本机回环 |
| 0.0.0.0:111 | rpcbind | **既有安全观察项**（非本项目改动范围），建议后续与用户评估关闭 |

- **候选端口检查**：`8100、8101、8102、8103、8104、8105` 全部空闲（`ss` 检查）。
- 计划使用：`127.0.0.1:8100`（web）、`127.0.0.1:8101`（api，仅本机/调试）、`127.0.0.1:8102`（n8n）；PostgreSQL **不发布任何宿主端口**。

### 5.2 DNS

- `shikakucheck.com` A 记录 = `47.79.87.163`；`www.shikakucheck.com` 同样指向该 IP。
- 权威 DNS 为 Cloudflare（`curt.ns.cloudflare.com`、`daphne.ns.cloudflare.com`）；当前 A 记录直连，未见 Cloudflare 代理（灰云）特征。
- 结论：新增后台子域名需要在 Cloudflare 添加 A 记录指向 `47.79.87.163`，建议保持「仅 DNS / 灰云」，由现有 Caddy 走自动 ACME 签发证书。

### 5.3 防火墙

- 宿主机 `firewalld`：**未运行**；未安装 ufw（或未启用）。
- iptables `INPUT` 默认策略 `ACCEPT`，仅有 fail2ban 的 `f2b-sshd` 链。
- **阿里云安全组规则无法从主机内部读取**，需在阿里云控制台确认：80/443 对公网开放，22 仅对必要来源开放，**不要把 8100–8102 等端口放进安全组公网规则**。
- 由于 BacklinkPilot 端口只绑 `127.0.0.1`，即便安全组误放行也不会直接暴露；但仍建议安全组保持最小开放。

### 5.4 出站连通性（只读探测）

| 目标 | 结果 | 耗时 |
|---|---|---|
| `https://api.deepseek.com/` | HTTP 401（可达，未带鉴权） | 0.19 s |
| `https://registry-1.docker.io/v2/` | HTTP 401（可达） | 0.53 s |
| `https://github.com/` | HTTP 200 | 0.05 s |
| `https://api.search.brave.com/` | HTTP 301（可达） | 0.31 s |

- `https://shikakucheck.com/` 经现有 Caddy 正常返回 200（既有服务正常）。
- 结论：后续拉取镜像、调用 DeepSeek API 的网络路径通畅；搜索 API 可达性正常。

---

## 6. 现有网站服务与反向代理现状

### 6.1 宝塔 Nginx 检查结果

| 检查项 | 结果 |
|---|---|
| 宝塔面板目录 `/www/server/panel` | 不存在 |
| `bt` 命令 | 不存在 |
| `nginx` 二进制 | 不存在 |
| `nginx.service` | inactive |

**规格书中的「现有宝塔 Nginx 反向代理」与实际情况不符**：服务器没有宝塔，也没有宿主机 nginx。实际承担 TLS 与反向代理的是运行在 Docker 中的 **Caddy**（容器 `deploy-caddy-1`，配置来自宿主 `/opt/jpqm/deploy/caddy/Caddyfile`，容器内为只读挂载）。

### 6.2 Caddy 当前站点路由（摘要）

| 域名/路径 | 转发目标 | 备注 |
|---|---|---|
| `shikakucheck.com` | `web:3000` | 主站；`/admin` 走独立处理 |
| `shikakucheck.com/admin` | `admin:3002`（`handle_path` 去前缀） | 加 `noindex` |
| `/admin` | 308 重定向到 `/admin/` | |
| `www.shikakucheck.com` | 301 → `https://shikakucheck.com` | |
| 特定验证文件路径 | 直接响应 | Google / Bing 站点验证等 |
| `blog.waystoneai.online` | `blog:8080` | 独立容器接入 `deploy_default` |
| `waystoneai.online` | `waystone:3000` | 独立容器接入 `deploy_default` |
| `www.waystoneai.online` | 301 → `https://waystoneai.online` | |
| `game.waystoneai.online` | `bq-or-bust:3000` | 独立容器接入 `deploy_default` |

- Caddyfile 大小 6707 字节，修改时间 2026-12-08 11:09；同目录有备份 `Caddyfile.bak-20261127`、`Caddyfile.bak-20261203`。
- **Caddyfile 没有 `import` 指令**（没有拆分目录加载机制），也没有显式 `tls`/`email` 指令 → Caddy 使用自动 ACME 签发证书，证书保存在卷 `deploy_caddy_data`。
- **重要风险（文件注释记载）**：2026-12-08 曾有一次部署使用仓库中的 Caddyfile 副本覆盖线上文件，导致手写的 blog/waystone/game 站点块丢失并出现 `ERR_SSL_PROTOCOL_ERROR`。因此：
  - 未来新增 BacklinkPilot 路由前，必须先确认该文件由谁维护、是否会被 `/opt/jpqm` 的部署流程覆盖；
  - 必须备份原文件并展示差异；
  - 必须经用户确认后再 reload Caddy；
  - 本次 Sprint 0 **未做任何修改**。

### 6.3 现有备份与定时任务（只读）

root crontab（摘要）：

| 时间 | 任务 |
|---|---|
| 每天 04:15 | `docker compose -f /opt/jpqm/deploy/docker-compose.prod.yml exec -T db pg_dump -U qualification_prod -Fc qualification_media > /var/backups/jpqm-$(date +%F).dump`，并删除 14 天前 dump |
| 每 5 分钟 | `cd /opt/jpqm && PUBLIC_READY_URL=https://shikakucheck.com/ sh scripts/readiness-cron.sh` |
| 每天 09:17 | `cd /opt/jpqm && sh scripts/ops-daily-cron.sh` |
| 每周日 09:47 | `cd /opt/jpqm && sh scripts/prune-var.sh --apply` |

- `/var/backups` 下现有 `jpqm-2026-12-04.dump` 至 `jpqm-2026-12-15.dump`，大小约 474–510 KB/天。
- 观察：现有备份只存在同一台服务器上（本机磁盘），没有异地副本；本项目不擅自改动现有备份策略。BacklinkPilot 自身备份将在 Sprint 6 设计并执行恢复演练。
- 现有生产数据库是 PostgreSQL 18（`postgres:18-alpine`），与规格书「PostgreSQL」一致；BacklinkPilot 将使用**独立数据库/用户/卷**，不复用 `qualification_media`。

---

## 7. 技术风险清单（预检阶段）

| # | 风险 | 影响 | 缓解措施 / 建议 |
|---|---|---|---|
| R1 | 2GB 内存余量小，swap 基本不用（`swappiness=0`） | 新增服务 + 抓取/AI 任务可能挤占内存，触发 OOM，甚至影响现有网站 | 严格内存限额（见第 8 节）；worker 并发固定为 1；n8n 延后或升级内存；上线后监控 `free -m`、`docker stats`、`dmesg` OOM |
| R2 | 反向代理是 Caddy 且现网配置曾被部署覆盖 | 改错 Caddyfile 会影响 shikakucheck.com、blog 等现有站点 | Sprint 6 前查明维护来源；先备份、后 diff、经确认再 reload；只在 Sprint 6 动 |
| R3 | 2 vCPU + 现有负载约 0.9–1.2 | 抓取/评分高峰可能导致 CPU 争抢 | CPU 限额；抓取低频（单域 5s 间隔）；并发 1；调度放在低峰时段 |
| R4 | Docker 日志未配置轮转 | 新容器日志可能持续增长占满磁盘 | BacklinkPilot 在 compose 中显式配置 `json-file` 日志轮转（10MB × 3） |
| R5 | 安全组规则不可从主机查看 | 端口暴露状态未知 | 所有新端口只绑 `127.0.0.1`；请用户在控制台确认安全组 |
| R6 | 搜索 API 条款/价格变化快 | 超预算或合规风险 | Provider 抽象、每日/每月成本上限默认 0（禁止付费）、启用前再次核对官方条款；先用 RSS/种子/CSV |
| R7 | 本机 Docker Desktop 无法启动（本地检查发现） | Sprint 1「空环境按 README 启动」验收受阻 | Sprint 1 前修复 Docker Desktop，或按计划采用替代本机验证方式（详见 Sprint 1 计划） |
| R8 | 现有服务器存在既有安全观察项：root 密码 SSH 登录、`rpcbind` 暴露 111、iptables 默认 ACCEPT | 既有风险，不一定与本项目相关 | 本项目不改动；建议用户后续单独评估加固（SSH 密钥登录、限制安全组、关闭不必要服务） |
| R9 | 现有备份仅本机存储 | 实例/磁盘损坏时数据丢失 | 本项目 Sprint 6 做自身备份与恢复演练；可另行讨论异地备份（可能产生费用，需用户确认） |
| R10 | 规格书假设宝塔 Nginx，实际情况不同 | 若照搬规格会做无用功或误操作 | 采用「现有 Caddy + 独立 Compose」；在架构文档中记录该偏差，待用户确认 |
| R11 | 2GB 下 n8n 内存开销大（通常 200–350MB 起） | 与现有服务争抢内存 | n8n 作为可选 profile，默认不启动；核心调度由 Python worker 内置定时触发；Sprint 5 再评估 |
| R12 | 磁盘 50% 已用，镜像/构建缓存约 9GB 可回收 | 长期运行可能磁盘紧张 | 当前 19GB 可用足够；Sprint 6 前再评估是否清理（需用户同意，清理只影响重建速度，不影响运行容器） |

---

## 8. 新增服务资源影响评估

### 8.1 现状余量（检查时刻）

- 内存：总计 1870 MB，可用 **1091 MB**（另一时刻采样为 966 MB，说明余量在 1 GB 上下波动）。
- 现有容器内存合计约 366 MiB；宿主已用约 779 MB（含 page cache 等）。
- Swap 2 GB，已用约 293 MB，`swappiness=0`。
- CPU：2 vCPU，load average 约 0.9–1.2。
- 磁盘：可用 19 GB。

### 8.2 建议的容器资源上限（2GB 内存方案）

| 服务 | 内存上限（建议） | CPU 上限 | 典型空闲内存（估算） | 说明 |
|---|---|---|---|---|
| `postgres` | 256 MB | 0.5 | 40–80 MB | 独立数据库；限制 `shared_buffers`/`max_connections`；不暴露端口 |
| `api` | 256 MB | 0.5 | 80–120 MB | uvicorn 单 worker |
| `worker` | 256 MB | 0.5 | 60–110 MB | 并发 1；抓取与 AI 调用串行 |
| `web` | 256 MB | 0.5 | 100–150 MB | Next.js 服务端 |
| **核心 4 服务合计上限** | **1024 MB** | **2.0** | **约 280–460 MB** | 限额是上限，不是常态占用 |
| `n8n`（可选，默认不启动） | 384 MB | 0.5 | 150–300 MB | 若与核心服务同时运行，总上限 1408 MB，**超过可用内存** |

> 以上为工程估算，不是精确承诺；实际占用会随页面抓取、解析、AI 响应大小波动。限额需在 Sprint 6 部署前根据实机再次校准。

### 8.3 评估结论

1. **可以运行核心 4 服务**：`postgres + api + worker + web` 在设置内存/CPU 上限、worker 并发为 1 的条件下，典型空闲内存约 300–460 MB，处于可用约 1.1 GB 的余量内。
2. **全部 5 个服务（含 n8n）在 2GB 服务器上风险偏高**：n8n 自身连同 Node 运行时通常需要 200–350 MB；在抓取/评分高峰或 n8n 激活时，可能挤压 ShikakuCheck 的内存空间。由于 `vm.swappiness=0`，系统宁可触发 OOM 也不轻易换页。
3. **对现有网站的影响**：Docker Compose 独立项目不会直接修改现有容器；共享的是宿主 CPU、内存、磁盘和内核。预计空闲时影响很小；风险集中在：内存高峰、CPU 争抢、磁盘写满。通过资源限额、低并发、日志轮转与监控可控制。
4. **推荐方案（分阶段）**：
   - Sprint 1–5：全部在本地开发/测试，**不占用服务器资源**；
   - Sprint 6 部署：先上核心 4 服务 + 严格限额 + 备份 + 健康检查；
   - n8n：放到 compose 的 `workflows` profile 中，默认不启动；Sprint 5 根据实际可用内存决定「直接启用 / 升级到 4GB / 用 worker 内置调度替代」。
5. **可选的服务器措施（需用户同意，Sprint 6 前再定）**：
   - 升级内存到 4GB（阿里云可能产生费用，需用户在控制台确认价格和操作；不建议我自己操作）；
   - 或者接受「无 n8n / 低并发」的 2GB 方案；
   - Docker 镜像/构建缓存清理可释放约 9 GB 磁盘，但对内存无帮助；非必要不做。

---

## 9. 搜索 API 与 AI 成本调研（2026-12-15，以官方最新信息为准）

### 9.1 可选方案对比

| 方案 | 类型 / 可用性 | 价格（调研日） | 免费额度 | 日本/语言支持 | 合规/注意事项 | 结论 |
|---|---|---|---|---|---|---|
| **RSS / 种子 URL / CSV** | 自有数据源 | 免费 | 全部免费 | 由种子决定，可控 | 只抓公开页面，遵守 robots/访问政策 | ✅ **Sprint 2 默认启用**，零成本、零供应商锁定 |
| **DeepSeek Search API** | 官方搜索 API（`POST https://api.deepseek.com/v1/tools/search`） | **$0.75 / 1000 次成功请求**（Fetch API 同价；中文公告约 5 元/1000 次成功请求） | 未查到公开免费额度（以账户实际为准，不作依赖） | 支持 `lang:`、`site:`、`count`（1–50）、`localization`；日文结果质量需小规模实测 | 与 DeepSeek AI 同一 Key；使用条款中关于结果存储/展示的约定需在启用前核对；有第三方称 5 QPS 上限 | ⭐ **首选候选**（需用户确认预算 + 小规模验证后再启用） |
| **Brave Search API** | 独立索引搜索 API | $5 / 1000 次请求；每月含 $5 免费额度（约 1000 次）；需绑定信用卡 | 每月约 1000 次（需绑卡） | 英文强；日文可用性需实测 | 有第三方资料称其条款限制存储/训练结果；**启用前必须核对官方最新条款**，若不允许存储则不适合本项目（需留存证据） | 备选；仅在条款允许且实测可接受时采用 |
| SerpApi | 第三方 Google SERP API | Free 250 次/月；Starter $25/月 1000 次；Developer $75/月 5000 次；Production $150/月 15000 次；仅成功搜索计费 | 250 次/月 | Google 结果，日文覆盖好 | 数据来自 Google 抓取，授权/合规性灰色；成本偏高 | ❌ 不作首选 |
| Serper | 第三方 Google SERP API | 约 $0.30/1000 次起（官网摘要）；注册送 2500 次一次性免费（有效期以官网为准） | 一次性 2500 次 | Google 结果 | 同第三方 SERP 的授权/稳定性风险 | ❌ 不作首选 |
| Tavily | 面向 AI 的搜索 API | PAYG $0.008/credit；Project $30/月 4000 credits | 1000 credits/月（免卡） | 英文为主，日文未知 | AI 搜索更适合调研，但对「外链目录/资源页」召回需实测 | 不优先，可作远期备选 |
| Mojeek | 独立小索引搜索 API | Personal £1 CPM（2000 次/日）；Startup £2/1000 次；Business £3/1000 次 | 无 | 日文覆盖弱，索引小 | 数据独立、条款相对清晰 | 仅作补充候选 |
| Google Custom Search JSON API | Google 官方 | 原价 $5/1000 次，100 次/日免费 | — | Google | **新客户已不可用**，且服务 2027-01-01 停止 | ❌ 不可用 |
| Bing Web Search API | Microsoft | — | — | — | **2025-08-11 已退役** | ❌ 不可用 |
| Yahoo! JAPAN Web Search API | Yahoo Japan | — | — | — | 2013 年已停止 | ❌ 不可用 |

> 上述价格、免费额度与条款来自 2026-12-15 的公开检索，**以各供应商官网与合同为准**；实际启用前必须再次核对，尤其是数据存储/使用条款、QPS 限制和计费口径。

### 9.2 成本估算（假设场景，用于预算讨论，不是承诺）

假设：每天 20 条搜索查询、每条 10 个结果、约 200 个候选页面/天；页面抓取由我们自己的 Worker 完成（不调用付费 Fetch API）；AI 只对通过硬性规则的页面评估。

| 项目 | 估算 |
|---|---|
| DeepSeek Search | 20 次/天 × $0.75/1000 次 ≈ $0.015/天 ≈ **$0.45/月**（约 3 元人民币/月，按调研价） |
| DeepSeek AI 评估（`deepseek-flash`） | 单页约 3–6K 输入 token + 0.5–1K 输出 token；按 2026-12-15 价格约 **$0.001–0.002/页**（高峰/低谷不同）；200 页/天 ≈ $0.2–0.4/天，即 **约 $6–12/月**（约 40–85 元/月） |
| 合计（假设场景） | **约 $7–15/月（约 50–110 元/月）**；实际取决于候选页面数量、页面长度、模型与是否使用缓存 |

建议：
- **Sprint 2 不启用任何付费搜索 API**，先用 RSS/种子/CSV 完成发现、去重、证据链；
- 搜索 API 的首选候选是 **DeepSeek Search API**（同供应商、便宜、支持 `lang:`），但必须先让用户确认预算与条款；
- 通过 `EXTERNAL_API_DAILY_COST_LIMIT_USD=0` 与 `EXTERNAL_API_MONTHLY_COST_LIMIT_USD=0` 默认封死付费调用，用户确认后再显式放开并设上限；
- AI 评估（Sprint 3）同理默认关闭，等用户确认模型和预算后开启；
- 若用户希望极小预算验证：建议先设「仅 DeepSeek Search API、每天 ≤20 次查询、AI 先不开」或「AI 每天 ≤50 页」的小限额；具体额度由用户定。

---

## 10. 技术规格冲突与偏差清单

以下为规格书与服务器实际情况的差异，**均不涉及改动已确认的业务约束**，需要用户知悉/确认：

| # | 规格书 | 实际情况 | 建议处理 |
|---|---|---|---|
| 1 | 使用「现有宝塔 Nginx」进行反向代理 | 服务器无宝塔、无宿主 nginx；实际是 Caddy 容器（`deploy-caddy-1`） | 沿用现有 Caddy；不安装宝塔/nginx。Sprint 6 前确认 Caddyfile 维护方式并备份；经用户确认后新增站点块 |
| 2 | 部署 5 个服务（web/api/worker/postgres/n8n） | 服务器可用内存约 1.1 GB，且 `swappiness=0`；现有业务已占用约 0.78 GB | 核心 4 服务 + 严格限额；n8n 改为可选 profile，延后决定；或升级 4GB（需用户决定） |
| 3 | 使用现有服务器并控制资源影响 | 现有生产容器均无资源限制、无 Docker 日志轮转 | 只给 BacklinkPilot 自身容器设限额和日志轮转；不擅动现有容器 |
| 4 | 独立部署、不改 ShikakuCheck | Caddyfile 是共享文件，且历史上被部署覆盖过 | 部署时把 Caddy 路由变更列为「需用户确认的生产操作」，备份 + 差异说明 + 平稳 reload；不改 ShikakuCheck 其他配置 |
| 5 | 浏览器渲染可选（Playwright） | 2GB 内存下 Chromium 开销大（单实例常 >200–300MB） | V1.0 生产默认 `ALLOW_PLAYWRIGHT=false`；仅当确认必要且资源允许时评估；静态 HTML 优先 |
| 6 | 备份 | 现有备份仅本机磁盘，没有异地副本 | BacklinkPilot 做独立备份（宿主机 cron + `/var/backups/backlinkpilot`）并在 Sprint 6 做恢复演练；异地备份另行讨论（可能产生费用） |
| 7 | 子域名与证书 | DNS 在 Cloudflare；当前无后台子域名 | Sprint 6 前由用户添加子域名 A 记录（建议灰云/DNS only），由 Caddy 自动 ACME 签发 |
| 8 | 搜索 API 选型 | Google CSE 新客户不可用、Bing 已退役；其余多为付费/条款待核 | Sprint 2 先做免费源；付费 API 以 DeepSeek Search 为首选候选、Brave 备选，待用户确认 |
| 9 | 本地开发环境 | 本机 Docker Desktop 当前无法启动 | Sprint 1 前修复；或采用替代本地验证方式（见 Sprint 1 计划），不影响生产 |

---

## 11. 需要用户确认的事项（阻塞项 / 决策清单）

> 以下 8 项不会阻塞 Sprint 1 的本地基础工程开发（Sprint 1 不依赖搜索 API、子域名、n8n、生产部署）。但第 3、4、8 项会影响 Sprint 2–5，建议现在或进入对应 Sprint 前确认。

### D1. 服务器资源方案（影响 Sprint 6 部署形态）
- 选项 A（**推荐**）：保持 2GB 内存；Sprint 6 只部署核心 4 服务（postgres/api/worker/web）并设内存/CPU 限额；n8n 默认不启动，Sprint 5 再决定是否启用/升级。风险：核心服务功能完整，仅工作流 UI 延后。费用：无。
- 选项 B：升级服务器内存到 4GB（需用户在阿里云控制台确认价格并操作；会产生费用）。之后可启用全部 5 服务 + 更宽裕的限额。
- 选项 C：2GB 上同时运行全部 5 服务（不推荐；OOM 风险会波及 ShikakuCheck）。
- **建议默认**：A。

### D2. 管理后台子域名与 DNS（影响 Sprint 6 及之后访问）
- 建议：新增 `backlink.shikakucheck.com`（备选 `admin.shikakucheck.com`），在 Cloudflare 添加 A 记录指向 `47.79.87.163`，**Proxy 状态设为 DNS only（灰云）**；由现有 Caddy 自动签发 HTTPS 证书。
- 需要用户：在 Cloudflare 控制台添加记录（或指示我提供逐步操作说明，用户自行点击）；Sprint 6 改 Caddyfile 前需再次确认。
- **建议默认**：`backlink.shikakucheck.com` + 灰云 + 现有 Caddy。

### D3. 搜索 API 选择与预算（影响 Sprint 2 之后）
- Sprint 2 先用 RSS/种子/CSV（零成本）。
- 付费搜索 API 首选候选：**DeepSeek Search API**（$0.75/1000 次成功请求；支持 `lang:`；与 AI 同 Key）；备选：Brave Search API（需先核对存储条款）。
- 请确认：
  1. 是否已有 DeepSeek API 账号与 API Key（**不要把 Key 发在聊天里**；将来只写入服务器 `.env`）；
  2. 可接受的搜索 API 月预算上限（例如：先设 10 元/月或 30 元/月做小规模验证）；
  3. 是否同意通过 `EXTERNAL_API_*_COST_LIMIT` 硬上限封顶；
  4. Brave 是否作为备选（需绑卡、需核条款）。
- **在用户明确确认前不购买、不充值、不启用任何付费调用。**

### D4. AI 评估预算与模型（影响 Sprint 3）
- 建议使用 `deepseek-flash`（2026-12-15 调研价：cache-miss 输入 $0.15–0.30/1M token，输出 $0.6–1.2/1M token，低谷半价），并设置每日请求上限与费用上限。
- 请确认 AI 评估是否启用、每日最大评估页数/最大日费用（建议先设很小额度验证质量，如每天 ≤50 页、月费用上限 ≤30 元）；**未确认前默认关闭**。

### D5. 通知渠道 / 邮箱（影响 Sprint 4–5）
- 通知用于：高分待审核提醒、提交跟进提醒、外链失效告警、每周运营报告。V1.0 不自动群发邮件。
- 请提供：用于接收通知的邮箱地址，或是否使用飞书 Webhook（个人开发者可用邮箱）；默认在未配置前不发任何通知。

### D6. 英文市场是否纳入 V1.0 第一轮（影响 Sprint 2 关键词与数据源）
- 建议：**先只做日本市场**（ShikakuCheck 核心市场），数据模型与 Provider 支持英文，但第一轮默认只启用日语关键词；英文在后续版本开启。
- 如希望第一轮同时做英文，请说明。

### D7. 代码仓库与远端（影响协作与备份）
- 本次已在本地 `E:\Dev_Program\Backlink Pilot` 初始化 Git 仓库并提交 Sprint 0 文件（未配置远端）。
- 建议：在 GitHub 创建**私有仓库**（例如 `backlinkpilot`）并推送，便于版本管理与备份；需要用户确认是否创建、仓库名、是否私有。不推送到公开仓库（`.env` 永远不入库）。
- **建议默认**：先本地仓库；用户确认后再建私有远端。

### D8. Sprint 1 授权与本地环境
- 请确认：允许我按 `docs/SPRINT_1_PLAN.md` 进行 Sprint 1 **本地开发**（不改服务器、不部署、不购买任何服务）。
- 本机 Docker Desktop 当前无法启动（`Docker Desktop is unable to start`）。请协助：重启 Docker Desktop 并确认其正常工作；若暂时无法修复，Sprint 1 会先做代码与静态校验、单元测试，但「空环境按 README 启动」的容器验收需要 Docker Desktop 可用后补做。

### D9. n8n 是否必须纳入 V1.0 首期
- 规格书包含 n8n WF-01~06。受内存限制，建议：核心调度由 Python worker 内置定时任务完成；n8n 作为可选编排层，在 Sprint 5 且资源确认后再启用（或升级 4GB 后启用全部）。
- 请确认是否接受「n8n 延后/可选」；业务约束和功能验收项不变（WF 的业务效果由 worker/API 等价实现）。

---

## 12. Sprint 1 计划摘要

完整计划见 [docs/SPRINT_1_PLAN.md](SPRINT_1_PLAN.md)。摘要：

- 范围：Next.js / FastAPI / Worker 基础工程；Docker Compose（本地开发用）；PostgreSQL schema + Alembic 迁移；用户认证、角色权限、审计日志；health checks；本地启动说明；`DATABASE.md` / `SECURITY.md` / 自动化测试。
- **不包含**：机会发现、网页抓取、AI、n8n、外链验证、生产部署、服务器改动。
- 验收：空环境可按 README 启动；migration 可从空库执行并可回滚；认证/权限/审计测试通过；密钥未提交 Git。
- 前置条件：用户确认授权（D8）；本机 Docker Desktop 可用（或接受先做代码与单元测试、容器验收后补）。

---

## 13. 本次交付文件与变更声明

新增文件（均在本地仓库，未上传服务器）：

| 文件 | 说明 |
|---|---|
| `README.md` | 项目说明、约束、文档导航、当前状态、预检复跑方式 |
| `.env.example` | 完整环境变量模板（所有付费项默认关闭；无真实密钥） |
| `.gitignore` | 排除 `.env`、密钥、依赖与运行数据 |
| `docs/SERVER_PREFLIGHT_REPORT.md` | 本报告 |
| `docs/ARCHITECTURE.md` | 架构设计（含对现状的适配） |
| `docs/TECH_STACK_DECISIONS.md` | 技术选型与版本策略 |
| `docs/SPRINT_1_PLAN.md` | Sprint 1 详细计划 |
| `docs/evidence/server-preflight-2026-12-15.txt` | 服务器只读预检原始输出 |
| `scripts/preflight/server-preflight.sh` | 可重复执行的只读预检脚本 |
| 目录骨架与 `.gitkeep` | `apps/web`、`apps/api`、`workers/backlink_worker`、`n8n/workflows`、`database/*`、`data/*` |

**服务器变更**：无。**生产操作**：无。**费用**：无（未购买、未调用付费 API）。**Git**：仅本地初始化并提交，无远端。

---

## 14. 复检方式与证据

- 证据文件：`docs/evidence/server-preflight-2026-12-15.txt`（执行时间 2026-12-15 18:17:38 CST，由脚本直接在服务器上执行）。
- 复跑方式见 `README.md`「重新运行服务器只读预检」。
- 证据文件不包含任何密码、API Key、`.env` 内容或数据库业务数据。