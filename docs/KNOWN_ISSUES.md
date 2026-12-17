# BacklinkPilot V1.0 已知问题与限制（KNOWN_ISSUES）

> 状态截至 2026-12-17 二轮审计整改后（版本 1.0.0 / 代码基线 `main` @ `69c0cae` + 未提交工作树；**未创建 git 提交、未部署、未做生产验证**）。下列条目中，标注“待生产确认”的事项尚未在服务器执行，属于交付时明确的未完成项。

## 1. 生产部署相关（待用户确认）

| 编号 | 事项 | 状态 | 影响 / 说明 | 处理方式 |
|---|---|---|---|---|
| KI-01 | 生产服务器尚未部署 BacklinkPilot | 未执行（等待 P1 确认） | 目前只有本地 Docker 环境验证；生产无 BacklinkPilot 服务 | 按 `docs/RUNBOOK.md` 第 1–4 节，经用户确认后执行 |
| KI-02 | 子域名 `backlink.shikakucheck.com` DNS 尚未创建 | 未执行（等待 P2 确认） | HTTPS/公网入口不可用 | Cloudflare 新增 A 记录，灰云（仅 DNS）→ 47.79.87.163 |
| KI-03 | Caddy 反向代理尚未修改、Caddy 尚未接入 `backlinkpilot_net` | 未执行（等待 P3 确认） | 公网无法访问管理后台；本机 127.0.0.1:8100 正常 | 按 RUNBOOK 第 5 节：备份 Caddyfile → `docker network connect` → 追加站点块 → validate → reload；先展示 diff |
| KI-04 | 服务器重启恢复未实际演练 | 未执行（等待 P5 确认） | compose 已配置 `restart: unless-stopped`，但整机重启会短暂影响 ShikakuCheck，需维护窗口 | 先做容器级重启验证（`docker compose restart ...`）；整机重启单独约时间并确认后按 RUNBOOK 第 10 节验收 |
| KI-05 | 生产定时备份 cron 未安装 | 未执行 | 部署后若不加 cron，不会自动产生每日备份 | 按 `docs/BACKUP_RESTORE.md` 第 4 节在确认后配置；此前每次变更先手动备份 |
| KI-06 | 生产 `.env`、管理员账号未创建 | 未执行 | 首次部署需要服务器生成随机密钥并交互创建管理员 | 按 RUNBOOK 第 4 节；密钥不通过聊天传输，管理员密码交互输入 |

## 2. 基础设施与运维限制

| 编号 | 事项 | 影响 | 缓解 |
|---|---|---|---|
| KI-07 | 备份仅保存在同机 `/var/backups/backlinkpilot`，无自动异地备份 | 服务器磁盘故障/机房故障时备份同时丢失；RPO ≤ 24h | 人工定期把最新 `daily` 备份复制到其他安全位置；未来可评估加密对象存储（不在 V1.0 自动范围） |
| KI-08 | 服务器资源紧张（2 vCPU / 约 1.9GB 内存 / 40GB 磁盘，可用内存约 1GB） | 同时构建镜像或启用 n8n 可能引起内存压力，极端情况影响同机 ShikakuCheck | 推荐本地构建镜像后 `docker save` + `scp` + `scripts/import-images.sh`，服务器用 `deploy-prod.sh --no-build`；保持 n8n 关闭；严格限额已配置 |
| KI-09 | n8n 默认关闭；`.env.example` 中 `N8N_IMAGE=` 为空（二轮 P2-08 起不再默认 `n8nio/n8n:latest`） | 启用 n8n profile 前必须先固定镜像；未设置时 `docker compose --profile n8n` 会按预期报错（fail-closed），部署预检也拒绝空值、`:latest` 或未带 digest 的引用 | 启用前把 `N8N_IMAGE` 固定到已验证的 `版本@sha256:...` 并做功能验证；本次未启用 n8n |
| KI-10 | 基础镜像 digest 固定状态（二轮 P2-08 已处理） | 已无此风险：`postgres`、`python`、`node` 镜像在 `docker-compose.yml` 与 Dockerfile 均以 `标签@sha256:...` 固定，`scripts/check_image_pins.py` 校验固定状态 | 升级镜像时同步更新固定 digest、`docs/DEPENDENCIES.md` 与校验脚本并回归；记录见 `docs/DEPENDENCIES.md` |
| KI-11 | Caddy 接入 `backlinkpilot_net` 是额外网络连接 | 若 Caddy 容器被重建，额外网络连接可能丢失，导致 502 | 每次 Caddy 重建后按 RUNBOOK 5.3 重新 `docker network connect` 并验证 |
| KI-12 | 无高可用/多实例；数据库单容器 | 单机故障时服务中断；重启期间短暂不可用 | V1.0 定期备份 + 可恢复流程；不做自动故障切换 |
| KI-13 | 生产恢复演练尚未执行（仅本地验证通过） | 服务器上的 `backup-db.sh` / `restore-db.sh` 虽已做语法检查，但未在服务器实跑 | 部署后立即手动备份并做一次恢复到 `backlinkpilot_restore` 的演练 |
| KI-14 | 跨平台：服务器预期 x86_64，本地镜像为 linux/amd64 | 若服务器架构不同，导入镜像无法运行 | 上传前在服务器执行 `uname -m` 确认 |

## 3. 功能与外部集成限制（Sprint 1–5 既有设计）

| 编号 | 事项 | 影响 | 说明 |
|---|---|---|---|
| KI-15 | 外部通知未实现：V1.0 只写站内通知（/notifications） | 不会收到邮件/飞书推送，需要登录后台查看提醒 | 配置校验禁止 `NOTIFY_ENABLED=true` 且通道为 email/feishu_webhook；后续版本单独评审 |
| KI-16 | 付费搜索 API 默认关闭（`SEARCH_PROVIDER=none`），AI 默认关闭（`AI_ENABLED=false`） | 发现依赖 seed/CSV/RSS；AI 评估不会调用，机会走规则评分 + 人工审核 | 需用户单独确认预算/Provider 后才可开启；当前预算限额为 0；AI 输出永远不能自动批准 |
| KI-17 | 不自动注册、不自动提交、不自动发邮件 | 外部提交需人工完成并登记证据 | 业务硬约束；代码层拒绝 `AUTO_*=true`；`submissions` 表约束要求审批/提交/证据完整 |
| KI-18 | n8n 工作流 JSON 已提供但未实际导入/联调；n8n 默认关闭 | 若启用 n8n，需按 `docs/N8N_WORKFLOW_GUIDE.md` 验证 6 个 WF | **统一交付状态**：API 业务逻辑已实现；Worker 默认自动执行 WF-01~06（默认每 60 秒 tick，具备槽位幂等、窗口内补跑、`workflow_executions` 执行记录、失败站内通知和 `/workflows` 人工补跑页面）；n8n JSON 仅为模板（`active=false`，未导入联调）。**只能人工调用的流程：无**；**必须启用 n8n 才定时的流程：无**；不自动注册/提交/发邮件的硬约束不变。WF-05 内置调度为每小时整点，而 n8n JSON 仍为周一 03:00 |
| KI-19 | 后台页面为管理端基础实现，未做多语言/移动端深度适配 | 不影响核心流程；界面以中文为主 | 按 Sprint 4 交付说明；可在后续迭代优化 |
| KI-20 | 审计日志只增不改，无自动归档/清理任务 | 长期增长但数据量小；需关注磁盘空间 | 保留至少 1 年；不得手工修改/删除审计记录；磁盘由日常巡检监控 |
| KI-21 | 生产 OpenAPI 文档：按设计仅非生产开放 | 生产 `/api/docs` 不可用属预期 | 需要时本地开发环境查看接口文档 |
| KI-22 | 服务器上没有宝塔/Nginx（预检结论），"宝塔反向代理"以实际 Caddy 方案代替 | 与任务书泛称不同，但与 Sprint 0 预检事实一致 | 复用现有 Caddy，不安装宝塔/不新增反向代理占用内存 |
| KI-23 | 自动策略判定基于页面规则与证据推断（`policy-auto-v1`），不调用付费 AI；公共机构/资源页在无收费信号时会推断为免费、无需互链 | 推断非站点正式授权；普通商业页/无线索页仍保留未确认需人工调研；仅解析服务端 HTML，JS 渲染表单不可见 | 后台详情页展示逐项依据与置信度，人工审核仍为最终闸门且永不自动批准；规则与限制详见 docs/AUTO_POLICY_INFERENCE.md |

## 4. 已知测试与验证边界

- 自动化测试（2026-12-17 二轮审计整改后，仓库本地、未提交工作树）：后端 pytest **209 passed**、Worker unittest **22 OK**、前端 vitest **16 passed**（3 个文件）、typecheck/Next build（15 条路由）通过，镜像固定检查与文档链接检查通过（`scripts/check.ps1` 全量通过，退出码 0；Windows PowerShell 5.1 下 `scripts/check.ps1` 以 UTF-8 BOM 保存，且本机 DSH 沙箱禁止 Node forks 子进程，脚本内 vitest 使用 `--pool=threads`，测试断言未改）。P1/P2 首轮测试覆盖 SSRF IP pinning 与真实 TLS/SNI 证书校验、政策人工核实门禁与失效清理、登录 IP/账号联合限速与可信代理边界、工作流全量调度/幂等/补跑与陈旧 running 回收、canonical 独立风险标记/去重/内网不抓取、搜索预算原子预留与并发、供应商失败计费口径与 429、搜索成功后后续处理异常仍保留成功计费摘要、崩溃遗留预留超时回收（`SEARCH_RESERVATION_TIMEOUT_MINUTES`）。二轮新增测试覆盖：真实 Uvicorn 子进程下不受信对端伪造 `X-Forwarded-For` 的负控、可信多跳/左侧伪造/经 Web 代理的客户端 IP 解析、登录限速与审计记录同一 IP（P1-05）；`scripts/test-deploy-precheck.sh` 生产预检正向与多类负控在 `docker build`/迁移/启动前失败、合法生产配置通过（P1-06）；零请求预留不计入每天搜索次数调用数、真实外发仍计入、并发原子性（P2-05）；超时未知预留保留单位成本 `unknown_reserved` 不抬高可用预算、人工对账确认未计费才释放（P2-06）；镜像 digest 固定检查与 n8n 未固定镜像拒绝（P2-08）；旧调度变量回退告警与生产预检拒绝非 60 配置（P2-09）。详细命令、真实输出与负控证据见 `P1_FIX_TEST_REPORT.md`、`P1_2ND_FIX_TEST_REPORT.md`、`P1_CODE_REVIEW.md`、`P2_CODE_REVIEW.md`。
- 本地备份/恢复脚本已实跑通过（`backup-db.ps1` / `restore-db.ps1`）；Linux 版本只做过 `bash -n` 语法检查，未在 Linux 服务器实际执行（无服务器部署权限/尚未确认）。
- 服务器端到端（公网 HTTPS、Caddy reload、重启恢复、生产恢复演练）必须在用户确认后的生产部署阶段完成，届时更新本文件与 `docs/ACCEPTANCE_REPORT.md`。
- 抓取/AI/搜索真实外网调用在自动化测试中均使用替身/本地数据，未消耗任何付费额度；生产部署后仍保持付费开关关闭。
