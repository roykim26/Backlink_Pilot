# Sprint 2 验收说明（SPRINT_2_ACCEPTANCE.md）

> 日期：2026-12-15 ｜ 范围：外链机会发现与去重（seed / CSV / RSS 先行，search_api 适配层默认关闭） ｜ 环境：本机 Docker Desktop（未触碰生产服务器）

## 1. 本次交付内容

1. **关键词管理**：`keywords` 表新增 `category`、`run_frequency`（daily/weekly/manual），大小写不敏感唯一索引；迁移内置 15 条初始关键词（9 日/JP、6 英/US）；新增 `/api/v1/keywords` 增删改查（admin/operator 可写、viewer 只读、写操作需 CSRF，审计留痕）。
2. **发现运行**：`POST/GET /api/v1/discovery-runs`；创建运行与入队 `jobs(discover_run)` 同事务；Worker 行锁领取并通过内部端点执行（`X-Internal-Token`）；支持指数退避重试与失败记录。
3. **四类发现源**：`seed`、`csv`、`rss`、`search_api`（DeepSeek/Brave 适配层；默认 `SEARCH_PROVIDER=none`，受开关、配额与费用预算多重闸门拦截）。
4. **URL 规范化与安全**：统一规范化（默认端口/fragment/跟踪参数/查询排序/IDN）、SSRF 防护（私网/本机/链路本地/云 metadata 拒绝，重定向逐跳校验）、响应大小上限、403/429 不绕过。
5. **去重与溯源**：同一 `normalized_url` 不重复建机会；同域名不同资源页面分别保存；每次发现追加 `source_evidence.discoveries` 与 `discovery_run_items`（保留关键词、Provider、查询词、时间、运行 ID）。
6. **机会查询**：`GET /api/v1/opportunities` 与 `GET /api/v1/opportunities/{id}`（筛选、分页、域名详情、发现来源）。
7. **示例数据与文档**：`database/seeds/` 下 15 条初始关键词 SQL、seed 列表、候选 CSV、示例 RSS；`docs/DISCOVERY_PROVIDER_GUIDE.md`；`.env.example`、`docs/DATABASE.md`、`docs/DEPENDENCIES.md`、`README.md` 同步更新。

## 2. 自动化检查结果（2026-12-15，最终一轮）

| 检查 | 命令 | 结果 |
|---|---|---|
| 全部检查脚本 | `.\scripts\check.ps1` | ✅ 退出码 0，输出「全部检查通过。」 |
| 后端测试 | `cd apps\api; .\.venv\Scripts\python.exe -m pytest -q` | ✅ **79 passed**（含 Sprint 1 全部回归 + Sprint 2 新增） |
| Worker 单测 | `cd workers\backlink_worker; .\.venv\Scripts\python.exe -m unittest discover -s tests -v` | ✅ **7 tests OK** |
| 前端类型检查 / 单测 / 构建 | `cd apps\web; pnpm typecheck; pnpm test; pnpm build` | ✅ 通过，Vitest **6 passed**，Next.js 构建成功 |
| 迁移回环（全新临时库） | `alembic upgrade head → downgrade base → upgrade head` | ✅ 通过，最终版本 `9c1f4a7b2e10`，初始关键词 15 条 |
| 容器健康 | `docker compose ps` | ✅ postgres/api/worker/web 全部 healthy |
| 健康检查（经 Web 代理） | `GET http://127.0.0.1:8100/api/v1/health` | ✅ `{"status":"ok","service":"backlinkpilot-api","version":"1.0.0","env":"development"}` |

> 说明：`scripts/check.ps1` 已修复 Windows PowerShell 5.1 把原生命令 stderr 日志当成终止错误的问题（改为 `Continue` + 逐项检查 `$LASTEXITCODE`），文件保持 UTF-8 BOM。

## 3. 端到端验证（真实容器 + Worker + Web 代理）

通过 Web 反向代理（`http://127.0.0.1:8100`）登录临时管理员后执行，结果：

```text
login 200
keywords_total 15
create_run seed 202
seed_run1 success found 2 new 2 dup 0 invalid 0 err None
create_run seed 202
seed_run2 success found 2 new 0 dup 2
create_run csv 202
csv_run success found 6 new 2 dup 2 invalid 2
opportunities_total 4
opp_detail https://example.com/certification-directory domain example.com discoveries 1 evidence_keys ['discoveries', 'provider_detail']
search_disabled_status 400 SEARCH_PROVIDER_DISABLED
noauth_opportunities 401
E2E_OK
```

对应验收点：

- `seed_run1`：2 条种子 URL 新建 2 个机会并写入溯源；
- `seed_run2`：相同 URL 不重复创建机会（`new=0`），`duplicate=2`，发现来源继续追加；
- `csv_run`：样例 CSV 6 行中 2 行新建（同域名 `example.com` 下不同页面分别保存）、2 行重复（含同次运行内重复）、2 行非法/内网地址被拦截，且响应不回显 `csv_content`；
- 默认关闭搜索 API 时，`search_api` 请求被拒绝（400 `SEARCH_PROVIDER_DISABLED`）；
- 未登录访问 `/api/v1/opportunities` 返回 401。

临时管理员账号在验证后已从本地开发库删除；本地开发库保留了 4 条示例机会和 3 次发现运行供后台/接口查看。

### 复现步骤（本地）

```powershell
cd "E:\Dev_Program\Backlink Pilot"
# 1) 重建并启动 API（包含迁移代码）
docker compose build api worker
docker compose up -d api
docker compose exec api alembic upgrade head
docker compose up -d worker web
# 2) 查看容器状态（应全部 healthy）
docker compose ps
# 3) 用你自己的管理员账号访问 http://127.0.0.1:8100/login，在 Swagger 或接口工具中以 Cookie + X-CSRF-Token 调用：
#    GET  /api/v1/keywords
#    POST /api/v1/discovery-runs  {provider:seed, keyword_id:<id>, seed_urls:[...]}
#    GET  /api/v1/discovery-runs/{id} / GET /api/v1/opportunities
```

> 非生产环境下 OpenAPI 文档位于 `http://127.0.0.1:8101/api/docs`（生产禁用）。

## 4. 测试覆盖（新增用例清单）

- `apps/api/tests/test_sprint2_units.py`：
  - URL 规范化（大小写、默认端口、fragment、跟踪参数、业务参数排序、IDN、多级后缀）；
  - SSRF/非法地址 12 组参数化用例（ftp、localhost、127.0.0.1、169.254.169.254、10.0.0.1、::1、userinfo、内网域名等）；
  - seed/csv Provider 与样例文件（含 BOM、列名别名、行数上限警告）；
  - RSS/Atom 解析、DOCTYPE 拒绝、HTML 清理、按查询过滤、403 记为 `FETCH_BLOCKED`；
  - Brave / DeepSeek 请求形状、429 可重试、默认关闭；
  - 安全抓取：重定向到私网不跟随、DNS 解析到私网不发起请求、响应大小上限、403 不重试；
  - Settings 硬约束（自动提交/注册/邮件开关、生产 Cookie、占位密钥、付费 API 必须配置正预算）。
- `apps/api/tests/test_sprint2_discovery.py`：
  - 关键词 CRUD、权限（viewer 只读）、CSRF、重复 409、审计日志；
  - seed 运行完整去重/同域多页/溯源/幂等（重复执行成功运行不重复建项）/权限；
  - CSV 导入去重、BOM、非法条目统计、响应不泄露原文；RSS 参数校验；
  - 搜索 API 默认禁用与配额/预算闸门单元（调用次数、日预算、零预算、日运行次数）；
  - 机会列表筛选与详情；401/404 错误结构。
- `apps/api/tests/test_migrations.py`：新增关键词列、CHECK 约束、大小写不敏感唯一索引校验。
- `workers/backlink_worker/tests/test_worker_basics.py`：配置校验、心跳、退避重试/失败判定、内部调用请求头与 200/401/503/网络错误分支。

## 5. 文件变更清单

### 5.1 修改

- `.env.example`（新增 `API_INTERNAL_URL`、RSS/种子/CSV 配置、`DEEPSEEK_SEARCH_API_KEY`）
- `docker-compose.yml`（worker 增加 `API_INTERNAL_URL`、`INTERNAL_API_TOKEN`，依赖 api healthy）
- `README.md`、`docs/DATABASE.md`、`docs/DEPENDENCIES.md`
- `apps/api/pyproject.toml`、`apps/api/uv.lock`、`apps/api/requirements.txt`（httpx 升为运行时依赖）
- `apps/api/app/config.py`、`apps/api/app/main.py`、`apps/api/app/models/__init__.py`、`apps/api/app/schemas.py`
- `workers/backlink_worker/backlink_worker/config.py`、`main.py`、`tests/test_worker_basics.py`
- `scripts/check.ps1`（PowerShell 5.1 stderr 兼容修复）

### 5.2 新增

- `apps/api/app/discovery/{__init__,urls,types,http,service}.py`
- `apps/api/app/discovery/providers/{__init__,base,seed,csv,rss,search}.py`
- `apps/api/app/routers/{keywords,discovery_runs,opportunities,internal}.py`
- `apps/api/tests/test_sprint2_units.py`、`apps/api/tests/test_sprint2_discovery.py`
- `workers/backlink_worker/backlink_worker/jobs.py`
- `database/migrations/versions/9c1f4a7b2e10_sprint2_keywords_discovery.py`
- `database/seeds/{initial_keywords.sql,sample_candidates.csv,sample_feed.xml,sample_seed_urls.txt}`
- `docs/DISCOVERY_PROVIDER_GUIDE.md`、`docs/SPRINT_2_ACCEPTANCE.md`

## 6. 验收结论对照

| Sprint 2 验收要求 | 状态 | 证据 |
|---|---|---|
| 相同 URL 不重复创建机会 | ✅ | 唯一索引 + 端到端 `seed_run2 new=0 dup=2` + 自动化测试 |
| 同域名不同资源页面可分别保存 | ✅ | 端到端 4 个机会分布于 example.com/example.org 多个页面 + 测试 `opportunities_total=2` 同域两页 |
| 每条机会可追溯关键词、Provider、时间 | ✅ | `source_evidence.discoveries` / `discovery_run_items`，端到端 `evidence_keys=['discoveries','provider_detail']` |
| 不抓取 SERP HTML | ✅ | 搜索仅走 Search API 适配层（默认关闭）；RSS/抓取仅访问用户给定公开 URL 且做 SSRF 校验；无任何搜索引擎爬虫代码 |
| 发现模块可运行 | ✅ | Worker 消费 `discover_run` 实际执行，seed/CSV 端到端成功 |
| Provider 配置说明 | ✅ | `docs/DISCOVERY_PROVIDER_GUIDE.md` |
| 初始日/英关键词种子 | ✅ | 迁移/种子 SQL 15 条（9 ja-JP + 6 en-US），端到端 `keywords_total=15` |
| 测试数据与测试报告 | ✅ | `database/seeds/*`、本文档第 2–4 节 |

## 7. 已知边界与未做事项（后续 Sprint）

- 管理后台页面尚未展示关键词/发现运行/机会列表（当前 Web 仅有登录、改密、退出壳）；Sprint 4 做审核后台时统一实现，当前通过 API 验证。
- 搜索 API 适配层未在真实付费接口上联调（按约束默认关闭、不购买）；启用前需对照官方最新文档复核请求/响应字段与价格。
- 页面抓取、硬性风控、质量评分、AI 评估属 Sprint 3，本 Sprint 仅完成 URL 级安全抓取基础设施（用于 RSS）。
- RSS 仅支持用户主动提供的 Feed 地址，不内置任何未经确认的站点列表。
- 未触碰生产服务器；未启用任何付费 API；未改变已确认的业务约束。
