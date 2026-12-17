# n8n 工作流导入与配置说明（Sprint 5）

> 适用版本：BacklinkPilot V1.0（含 P1-04/P2-02 文档更新）。n8n 是**可选增强**组件，默认关闭（`docker compose up -d` 不会启动它）。**不启用 n8n 时，Worker 内置调度（默认每 60 秒 tick）会自动调度全部 WF-01~06**，并写入 `workflow_executions`、失败时生成站内通知；后台「工作流」页面可查看状态并人工补跑。n8n JSON 只是可导入模板，**未导入/未联调**，默认不参与任何生产定时。

## 一、六个工作流概览

| 编号 | 文件 | 触发时间（Asia/Shanghai） | 调用端点 | 作用 |
| --- | --- | --- | --- | --- |
| WF-01 | `n8n/workflows/wf-01-daily-discovery.json` | 每天 06:00 | `POST /api/v1/internal/workflows/wf01/daily-discovery` | 读取启用的关键词，按 Provider 创建发现任务（当天已跑过的关键词跳过） |
| WF-02 | `n8n/workflows/wf-02-fetch-and-score.json` | 每 10 分钟 | `POST /api/v1/internal/workflows/wf02/enqueue-evaluations?limit=50` | 为未评估候选机会入队抓取/规则/AI 评估任务（重复入队会跳过） |
| WF-03 | `n8n/workflows/wf-03-review-notifications.json` | 每天 09:00 | `POST /api/v1/internal/workflows/wf03/notify-pending` | 生成待审核站内摘要提醒（只含后台链接，**不会自动批准**） |
| WF-04 | `n8n/workflows/wf-04-followup-reminders.json` | 每天 09:30 | `POST /api/v1/internal/workflows/wf04/followup-reminders` | 为超过跟进时间的已提交申请生成站内提醒（**不会自动发邮件**） |
| WF-05 | `n8n/workflows/wf-05-link-verification.json` | 每周一 03:00 | `POST /api/v1/internal/workflows/wf05/enqueue-due-link-checks` | 为到期外链入队验证任务（同一外链已有活跃任务则跳过） |
| WF-06 | `n8n/workflows/wf-06-weekly-report.json` | 每周一 08:00 | `GET /api/v1/internal/workflows/wf06/weekly-report` 然后 `POST .../wf06/weekly-report/notify` | 实时聚合生成每周运营报告并写入站内周报通知（同一 ISO 周只写一次） |

所有工作流 JSON 均为标准 n8n 可导入格式（`name` / `nodes` / `connections` / `settings`），`active=false`，导入后不会自动启用，需要你手动核对并启用。普通节点执行顺序：定时触发 → HTTP Request 调用本系统内部 API（带 `X-Internal-Token`）→ Code 节点汇总日志。

### 与 Worker 内置默认调度的关系（P1-04 / P2-02）

| 工作流 | Worker 内置默认时刻（`APP_TIMEZONE`） | n8n JSON 时刻 | 默认是否自动执行 |
| --- | --- | --- | --- |
| WF-01 | 每天 06:00 | 每天 06:00 | 是（Worker 内置） |
| WF-02 | 每 10 分钟 | 每 10 分钟 | 是（Worker 内置） |
| WF-03 | 每天 09:00 | 每天 09:00 | 是（Worker 内置） |
| WF-04 | 每天 09:30 | 每天 09:30 | 是（Worker 内置） |
| WF-05 | 每小时整点（与旧 Worker 到期验证一致） | 每周一 03:00 | 是（Worker 内置） |
| WF-06 | 每周一 08:00 | 每周一 08:00 | 是（Worker 内置） |

**交付状态统一口径：**

1. **API 逻辑已实现**：WF-01~06 内部端点均已实现并有自动化测试。
2. **默认自动执行**：Worker 内置调度在 `N8N_ENABLED=false` 时自动调度全部 WF-01~06；同一槽位由 `workflow_executions.idempotency_key` 去重，单次 tick 只补最近一个遗漏周期（窗口受限），单个工作流失败隔离并记录/通知。
3. **执行记录与人工补跑已落地**：`workflow_executions`、`GET /api/v1/workflows`、`POST /api/v1/workflows/{wf}/run`（operator/admin + CSRF + 审计 `workflow.manual_run`）、后台 `/workflows` 页面。
4. **n8n JSON 已提供但未导入/未联调**：`n8n/workflows/*.json` 为模板，默认不启用；启用前请按本文步骤验证。
5. **必须启用 n8n 才定时的功能：无**。启用 n8n 后建议只保留一种定时源，避免与 Worker 内置调度重复触发入口（业务层虽幂等，但会产生重复请求/审计）。

## 二、为什么这些都是安全的（硬性约束）

- 工作流只调用 BacklinkPilot 的**内部工作流端点**，这些端点做的是：创建发现任务、创建评估任务、写站内通知、入队外链验证。**没有任何端点会自动注册账号、自动提交外链、自动发邮件或绕过验证码**。
- 内部 API 以 `X-Internal-Token`（`INTERNAL_API_TOKEN`）鉴权；令牌只存在 `.env` 和容器环境变量中，工作流 JSON 里只有 `={{ $env.BACKLINKPILOT_INTERNAL_TOKEN }}` 表达式，**没有明文密钥**。
- WF-01 在搜索 API 未启用时不会发起付费搜索；若以后启用，仍受 `EXTERNAL_API_DAILY/MONTHLY_COST_LIMIT_USD` 预算门禁限制。
- WF-05 的重置/去重由数据库 jobs 表保证：同一外链已有 queued/running 的验证任务时不会重复创建。

## 三、启用步骤（本地或服务器，按顺序执行）

### 1. 配置 `.env`

在 `.env` 中确认以下几项（不要提交 `.env`）：

```dotenv
N8N_ENABLED=true
N8N_DB_NAME=backlinkpilot_n8n
N8N_DB_USER=n8n
N8N_DB_PASSWORD=换成一个强随机密码，不要含 @ : / 等 URL 特殊字符
N8N_ENCRYPTION_KEY=换成一个 32 位以上强随机字符串
# 必须固定到已验证版本或 @sha256 摘要（禁止 latest；留空时 --profile n8n 会直接报错）
N8N_IMAGE=n8nio/n8n:<已验证版本或@sha256:摘要>
# 生产如通过 HTTPS 反向代理访问 n8n，再设为 true 并配置 N8N_HOST 为管理域名
N8N_SECURE_COOKIE=false
```

生成随机值的方法（PowerShell）：

```powershell
-join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | ForEach-Object {[char]$_})
```

### 2. 初始化 n8n 独立数据库和用户

Windows：

```powershell
cd "E:\Dev_Program\Backlink Pilot"
.\scripts\init-n8n-db.ps1
```

Linux 服务器：

```bash
cd /opt/backlinkpilot   # 以实际部署目录为准
bash scripts/init-n8n-db.sh
```

脚本只会在现有的 `postgres` 容器内创建独立角色 `n8n` 和独立数据库 `backlinkpilot_n8n`，**不会碰业务表**。重复执行是幂等的（已存在则更新密码）。

### 3. 启动 n8n 容器（可选 profile）

```powershell
cd "E:\Dev_Program\Backlink Pilot"
docker compose --profile n8n up -d n8n
docker compose --profile n8n ps
```

首次拉取镜像可能较慢、约几百 MB；容器限制 `384m` 内存、`0.5` CPU，端口只绑定 `127.0.0.1:8102`。低内存服务器上如需常驻，请先看 `docker stats` 再决定（默认推荐先不常驻）。

停止 n8n（不影响主系统）：

```powershell
docker compose --profile n8n stop n8n
# 彻底移除容器（保留卷 n8n_data）：
docker compose --profile n8n rm -f n8n
```

### 4. 打开 n8n 并创建管理员账号

浏览器访问 `http://localhost:8102`（服务器上可用 SSH 端口转发：`ssh -L 8102:127.0.0.1:8102 用户@服务器`），按页面提示创建**仅你自己使用**的 n8n 管理员账号。不要把 8102 直接开放到公网。

### 5. 导入六个工作流

1. n8n 左上角菜单 → **Workflows** → **Create Workflow**（或直接右上角 **Import from File**）。
2. 对 `n8n/workflows/` 下 6 个 JSON 文件逐个执行 **Import from File**。
3. 若通过界面导入后看不到 `$env` 变量：进入每个 HTTP Request 节点确认 URL 是 `={{ $env.BACKLINKPILOT_API_URL }}/api/v1/internal/workflows/...`、请求头含 `X-Internal-Token: ={{ $env.BACKLINKPILOT_INTERNAL_TOKEN }}`。compose 已设置 `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` 和这两个环境变量；若你自己改过 compose，请保留它们。
4. 逐个打开工作流右上角开关启用（`Active`）。首次启用建议先用 **Execute Workflow** 手动跑一次，核对输出 `created_count` / `enqueued_count` / `created` 等字段。

也可以把 JSON 挂载到 n8n 容器后走官方 CLI 导入（可选，不强制）：

```bash
docker compose --profile n8n exec n8n n8n import:workflow --separate --input=/import/workflows
```

（使用 CLI 导入需要你在 compose 中把 `./n8n/workflows:/import/workflows:ro` 挂进 n8n 容器；默认不挂载，界面导入最省事。）

## 四、每个工作流做什么 / 不做什么

- **WF-01 每日机会发现**：按 `keywords` 表中启用的关键词（含 `run_frequency`：daily / weekly / manual）选择 Provider。免费源：RSS（需要 `RSS_FEED_URLS` 或关键词匹配）、seed（`SEED_URLS` 每天只建一次）、CSV 由人工通过页面/API 导入。搜索 API 默认 `SEARCH_PROVIDER=none`，不会调用也无法绕过预算检查。同一关键词同一天只创建一次发现任务。
- **WF-02 候选抓取与评分**：仅为 `review_status` 为 `pending` / `needs_review` 且 `quality_score` 为空的机会入队；抓取、硬规则、可选 AI 评估都由 Worker 在 jobs 表里执行。AI 关闭时只做规则评分；低置信度结果只标记复核，**不会自动 approved**。
- **WF-03 待审核提醒**：每天最多写一条 `pending_review_summary` 站内通知（按日期幂等），列出待审核数量、高分数量和最多 10 条详情链接。不批准、不提交。
- **WF-04 提交跟进提醒**：筛选 `submission_status` 为 `submitted` / `pending` 且 `response_status=none`，并且已到 `follow_up_at` 或提交超过 `FOLLOWUP_WAIT_DAYS` 的申请，按申请+日期写 `submission_followup_reminder` 站内通知。不发送邮件。
- **WF-05 外链验证**：筛选 `last_checked_at` 为空或超过 `LINK_VERIFY_INTERVAL_DAYS` 天的外链，入队 `check_link` 任务；Worker 低频抓取公开页并保存不可篡改的 `link_checks` 历史。临时 403/429/超时/验证码只标 `uncertain`；连续 `LINK_MISSING_ALERT_THRESHOLD` 次确认缺失才标 `missing` 并发站内通知。
- **WF-06 每周运营报告**：`weekly-report` 按最近 7 天窗口实时聚合数据库（新发现/去重、类别、审核结果、申请/反馈、有效/失效/不确定链接、失败任务、外部 API 与 AI 成本），不使用演示数据；`notify` 按 ISO 周幂等写入 `weekly_report` 站内通知。

## 五、启用 n8n 之后与 Worker 内置调度的关系

- 默认不启用 n8n 时，Worker 内置调度默认每 60 秒（生产必填 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60`；旧环境变量 `LINK_SCHEDULER_INTERVAL_SECONDS` 仅作兼容回退，回退时打印弃用告警）执行一次 tick，自动调度 WF-01~06 全部六个工作流，并写入 `workflow_executions`。同一槽位由 `idempotency_key` 幂等去重；单次 tick 只补最近一个遗漏周期（各工作流补跑窗口不同），单个工作流失败隔离并记录/通知。
- 启用 n8n 后，n8n JSON 只是可选定时源（默认 `active=false`，需手动导入并启用），与 Worker 内置调度可能同时触发同一工作流。业务层幂等/去重（发现任务同日幂等、外链验证活跃任务去重、提醒/周报按日期或 ISO 周幂等）会防止重复副作用，但会产生重复请求与审计，因此建议只保留一种定时源。
- 若要让 n8n 接管全部 WF-01~06，可将 `WORKFLOW_SCHEDULER_INTERVAL_SECONDS=0` 关闭 Worker 内置调度；旧的 `LINK_SCHEDULER_INTERVAL_SECONDS` 变量与旧内部端点仍保留兼容。
- 如果不启用 n8n，也无需手动配置外部定时器：Worker 内置调度会负责全部 WF-01~06；仍可通过后台「工作流」页面或带 `X-Internal-Token` 的内部端点人工补跑/调用。

## 六、验证清单（本地/测试环境）

1. 导入后检查每个工作流 JSON 可被 n8n 打开，节点连接顺序正确（6 个文件均可通过 `python -m json.tool` 或本仓库测试）。
2. 手动运行 WF-01：输出应包含 `created_count`、`skipped`、`errors`；同一天再次运行，已有发现任务的关键词应进入 `skipped`（`ALREADY_RUN_TODAY`）。
3. 手动运行 WF-03：当天只应新增一条 `pending_review_summary` 通知；再次运行应返回 `created=false`、`reason=ALREADY_NOTIFIED_TODAY`。
4. 手动运行 WF-06：返回 `report` 统计与数据库一致；同一周再次运行 `notify` 应 `created=false`。
5. 打开后台 `/notifications` 和 `/dashboard`，确认能看到对应的站内通知和真实统计。
6. 检查 `docker compose --profile n8n logs n8n` 无内部令牌/密钥明文（工作流只引用环境变量）。

## 七、常见问题

- **访问 `http://localhost:8102` 空白或拒绝连接**：确认执行过 `docker compose --profile n8n up -d n8n`，并查看 `docker compose --profile n8n logs n8n`。默认 `docker compose up -d` 不会启动 n8n 是刻意设计。
- **HTTP Request 返回 401 `INTERNAL_AUTH_FAILED`**：`.env` 中 `INTERNAL_API_TOKEN` 与 n8n 容器环境变量不一致，或修改 `.env` 后只重启了 api/worker 没重建 n8n；执行 `docker compose --profile n8n up -d n8n` 让容器读到新值。
- **HTTP Request 返回连接错误**：确认 api 容器健康且 `BACKLINKPILOT_API_URL=http://api:8101` 在 n8n 容器内可访问（compose 已配置同一 `app` 网络）。
- **`$env` 取不到值**：确认 n8n 容器环境有 `BACKLINKPILOT_API_URL`、`BACKLINKPILOT_INTERNAL_TOKEN`，且 `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`。
- **不需要 n8n 但想省内存**：保持默认（不启动 n8n 容器）即可；本仓库的 `docker compose up -d` 只启动 4 个核心服务。
- **数据库错误 / 用户不存在**：先执行 `scripts/init-n8n-db.ps1`（或 `.sh`），并确认 `N8N_DB_PASSWORD` 已改为非 `CHANGE_ME` 的强密码。
