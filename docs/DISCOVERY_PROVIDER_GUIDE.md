# 外链机会发现源配置说明（DISCOVERY_PROVIDER_GUIDE.md）

> 适用范围：Sprint 2 已实现的免费/付费发现源接入方式、配额与合规边界。

## 1. 设计原则

- **免费、合规源默认启用**：手工种子（seed）、CSV 导入（csv）、RSS/Atom 订阅源（rss）。
- **付费搜索 API 默认关闭**：`SEARCH_PROVIDER=none`，且日/月费用上限为 `0`；未获用户确认预算前不启用、不产生费用。
- **绝不抓取搜索引擎结果页（SERP）HTML**：搜索能力只能通过合规的搜索 API 获取；系统不会用爬虫模拟搜索或绕过验证码/反爬。
- **抓取安全**：RSS/网页抓取统一经过公网地址校验（拒绝 localhost、内网、链路本地、云 metadata、非 HTTP(S)），并限制重定向次数与响应大小；遇到 401/403/429 记录为 `FETCH_BLOCKED` 并停止，不尝试绕过。
- **可追溯**：每条机会保留 `source_evidence`（Provider、查询、关键词、运行 ID、发现时间等）以及 `discovery_run_items` 原始记录。

## 2. 支持的发现源

| provider | 说明 | 是否产生费用 | 默认状态 |
|---|---|---|---|
| `seed` | 提交一组候选 URL（API 请求 `seed_urls`，或 `.env` 的 `SEED_URLS`） | 否 | 启用（`SEED_ENABLED=true`） |
| `csv` | 提交 CSV 文本（`csv_content`，或 `database/seeds/sample_candidates.csv` 示例） | 否 | 启用（`CSV_ENABLED=true`） |
| `rss` | 读取用户指定的 RSS 2.0 / RSS 1.0 / Atom 订阅源（`feed_urls` 或 `.env` 的 `RSS_FEED_URLS`），按查询词过滤标题/描述/链接 | 否 | 启用（`RSS_ENABLED=true`） |
| `search_api` | 通过 DeepSeek Search API 或 Brave Search API 执行查询 | **是**（需显式开启并设限额） | 关闭（`SEARCH_PROVIDER=none`） |

### 2.1 种子 URL（seed）

适合：你人工整理或从公开资源页复制来的候选链接。

- 请求字段：`provider="seed"`，`seed_urls` 为非空字符串数组（单次最多 200 条，每条 ≤ 2048 字符）。
- 也支持在 `.env` 配置 `SEED_URLS`（逗号或换行分隔）作为默认值；请求未传 `seed_urls` 时使用。
- 示例文件：`database/seeds/sample_seed_urls.txt`。
- 校验：每个 URL 必须为 `http(s)`，非法 URL、内网/本机地址进入 `invalid_count`，不生成机会。

### 2.2 CSV 导入（csv）

适合：已有外链候选清单（表格导出）。

- 请求字段：`provider="csv"`，`csv_content` 为 CSV 文本（单次最大 `DISCOVERY_CSV_MAX_CHARS=200000` 字符，最多 `DISCOVERY_CSV_MAX_ROWS=500` 行，超出截断并写入 warnings）。
- 表头兼容：URL 列名可为 `url` / `link` / `website` / `href`；可选列 `title`、`description`、`category`、`opportunity_type`、`language`、`country_code`。
- 支持 UTF-8 BOM；空文件或没有任何有效数据行返回 `EMPTY_IMPORT`。
- 示例文件：`database/seeds/sample_candidates.csv`（故意包含重复 URL、`ftp://` 以及 `127.0.0.1` 用于演示去重与安全拦截）。

### 2.3 RSS / Atom 订阅源（rss）

适合：你主动订阅的行业博客、资源页更新、目录站公告等公开 Feed。

- 请求字段：`provider="rss"`，`query` 必填（按空格分词做宽松匹配，任一词命中标题/描述/链接即保留；不支持通配符，请填写实际关键词），`feed_urls` 可选数组（≤50 条；未传时使用 `.env` 的 `RSS_FEED_URLS`）。
- 每个 Feed 最多解析 `RSS_MAX_ENTRIES_PER_FEED=50` 条；单个 Feed 失败（403、超时、非 Feed 内容）会记录在 run 的 `feeds` 与 `errors` 中，所有 Feed 都失败时任务失败（`RSS_FETCH_FAILED`）。
- 公网 Feed 可能临时返回 502/超时；Worker 会按任务重试策略重试（默认最多 3 次），仍失败时 run 状态为 `failed`，`error_message` 与 `feeds` 会保留具体失败原因，可在「发现任务」页面看到并人工重跑。本地走查脚本 `scripts/local_csv_rss_walkthrough.py` 默认使用 AWS Training and Certification 官方博客 RSS，也可用 `--rss-feed` 指定其他 Feed 或在离线时用 `--skip-rss`。
- 拒绝包含 `<!DOCTYPE` 的 XML（防实体扩展攻击）；只解析 RSS/Atom，不执行脚本。
- 示例文件：`database/seeds/sample_feed.xml`。

### 2.4 搜索 API（search_api，默认关闭）

> 当前 `.env` / `.env.example` 为 `SEARCH_PROVIDER=none`，任何 `search_api` 请求都会返回 400 `SEARCH_PROVIDER_DISABLED` 或 `DISCOVERY_QUERY_LIMIT_REACHED` 等错误。未获你明确同意预算前，请不要开启。

开启（需用户确认预算后）的最小配置（以 Brave 为例）：

```dotenv
SEARCH_PROVIDER=brave
BRAVE_SEARCH_ENABLED=true
BRAVE_SEARCH_API_KEY=<你的密钥，只写入 .env，不写入仓库/数据库/日志>
BRAVE_SEARCH_DAILY_LIMIT=20
EXTERNAL_API_DAILY_COST_LIMIT_USD=1.0
EXTERNAL_API_MONTHLY_COST_LIMIT_USD=10.0
```

DeepSeek Search 需要 `SEARCH_PROVIDER=deepseek`、`DEEPSEEK_SEARCH_ENABLED=true`、`DEEPSEEK_SEARCH_API_KEY`（或 `DEEPSEEK_API_KEY`）、`DEEPSEEK_SEARCH_DAILY_LIMIT>0` 以及正的日/月费用上限。其请求/响应字段在首次启用前必须对照官方最新文档复核（代码见 `apps/api/app/discovery/providers/search.py`）。

内置闸门（按顺序校验）：

1. Provider 开关与 API Key 是否配置；
2. 当日 `search_api` 运行次数 < `DISCOVERY_MAX_QUERIES_PER_DAY`（按 UTC 日计算）；
3. 当日 Provider 调用次数 < 对应 `*_DAILY_LIMIT`（记在 `external_api_usage`）；
4. 当日/当月累计费用 < `EXTERNAL_API_DAILY_COST_LIMIT_USD` / `EXTERNAL_API_MONTHLY_COST_LIMIT_USD`；上限 ≤ 0 直接拒绝。

每次调用（成功或失败）都会写 `external_api_usage(provider, operation='search', units=1, cost_usd=...)`，便于审计与成本控制。

## 3. `.env` 配置项（Sprint 2）

| 变量 | 默认 | 说明 |
|---|---|---|
| `SEED_ENABLED` / `CSV_ENABLED` / `RSS_ENABLED` | true | 三类免费源总开关 |
| `SEED_URLS` / `RSS_FEED_URLS` | 空 | 默认种子 URL / Feed URL 列表（逗号或换行） |
| `RSS_MAX_ENTRIES_PER_FEED` | 50 | 单个 Feed 最大解析条数（1–500） |
| `DISCOVERY_MAX_ITEMS_PER_RUN` | 200 | 单次运行最多处理候选数（1–2000） |
| `DISCOVERY_CSV_MAX_ROWS` / `DISCOVERY_CSV_MAX_CHARS` | 500 / 200000 | CSV 导入上限 |
| `DISCOVERY_MAX_QUERIES_PER_DAY` | 20 | 每日 `search_api` 运行次数上限 |
| `SEARCH_PROVIDER` | none | `none` / `deepseek` / `brave` |
| `EXTERNAL_API_DAILY_COST_LIMIT_USD` / `EXTERNAL_API_MONTHLY_COST_LIMIT_USD` | 0 | 付费 API 费用硬上限，0 = 禁止 |
| 其余 `DEEPSEEK_SEARCH_*` / `BRAVE_SEARCH_*` | 见 `.env.example` | 付费搜索 API 密钥、限额、单价估算 |

## 4. API 使用说明（管理后台登录态）

所有 `/api/v1/*` 接口需要管理员登录会话。写操作（POST/PATCH/DELETE）必须同时携带 `bp_session` Cookie 与 `X-CSRF-Token` 请求头（值取自 `bp_csrf` Cookie）。

### 4.1 关键词维护

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/keywords` | 登录用户 | 分页/筛选：`q`、`language`、`country_code`、`category`、`run_frequency`、`enabled` |
| POST | `/api/v1/keywords` | admin / operator | 新建；`(keyword, language, country_code)` 大小写不敏感唯一，重复返回 409 `KEYWORD_EXISTS` |
| PATCH | `/api/v1/keywords/{id}` | admin / operator | 部分更新（keyword/language/country_code/category/notes/priority/enabled/run_frequency） |
| DELETE | `/api/v1/keywords/{id}` | admin / operator | 删除（历史运行中的关键词 ID 仍保留） |

字段：`keyword`、`language`（如 `ja`/`en`）、`country_code`（如 `JP`/`US`）、`category`（可为空）、`priority`（默认 50）、`enabled`（默认 true）、`run_frequency`（`daily`/`weekly`/`manual`，默认 `daily`）、`notes`。

首次迁移自带 15 条初始关键词（9 条日语/日本、6 条英语/美国，`notes=initial_seed_v1`），可在 `database/seeds/initial_keywords.sql` 查看原样。

### 4.2 触发发现运行

`POST /api/v1/discovery-runs`（admin/operator）返回 `202`，创建 `discovery_runs` 记录与 `jobs` 队列任务，由 Worker 异步执行。

请求体示例：

```json
{
  "provider": "seed",
  "keyword_id": "<关键词 UUID>",
  "seed_urls": ["https://example.com/qualification-resources"],
  "max_items": 50
}
```

字段说明：

- `provider`：`seed` / `csv` / `rss` / `search_api`。
- `keyword_id` 可选（关联关键词并继承其 language/country_code/category；关键词被禁用时返回 400 `KEYWORD_DISABLED`）。
- `query`：显式查询词（`rss` / `search_api` 必填；未传时回退关键词文本）。
- `language` / `country_code`：不传时回退关键词；再回退 `ja` / `JP`。
- `seed_urls`、`csv_content`、`feed_urls`：按 provider 使用。
- `max_items`：1–2000，且不会超过 `DISCOVERY_MAX_ITEMS_PER_RUN`。

查询运行状态：

- `GET /api/v1/discovery-runs`：分页列表，可按 `status`、`provider` 筛选。
- `GET /api/v1/discovery-runs/{run_id}`：返回 `status`（`queued`/`running`/`success`/`failed`）、`found_count`、`new_count`、`duplicate_count`、`invalid_count`、`error_message`、`feeds` 等。

### 4.3 查看机会

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/opportunities` | 分页列表；筛选：`review_status`、`discovery_source`、`opportunity_type`、`language`、`free_status`、`exchange_status`、`domain`（精确主机名）、`q`（匹配 URL/标题/描述） |
| GET | `/api/v1/opportunities/{id}` | 详情：域名信息（`domain_detail`）+ 最多 50 条 `discoveries` 发现记录 |

每个机会的 `source_evidence` 包含 `provider_detail` 与 `discoveries`（最近 10 条发现来源：`run_id`、`keyword_id`、`provider`、`query`、`source_url`、`discovered_at`、`position`）。同一 URL 再次被发现时不会新建机会，只会累加 `duplicate_count` 并追加来源证据。

### 4.4 内部端点（仅 Worker 调用）

`POST /api/v1/internal/discovery-runs/{run_id}/execute`：需要请求头 `X-Internal-Token: <INTERNAL_API_TOKEN>`；未通过返回 401 `INTERNAL_AUTH_FAILED`。接口不出现在生产环境的 OpenAPI 文档中。

## 5. URL 规范化与去重规则

实现位置：`apps/api/app/discovery/urls.py`。

- 只接受 `http`/`https`；拒绝包含用户信息（`user:pass@`）、控制字符、超过 4096 字符的 URL。
- 主机名转小写并做 IDNA（`例え.jp` → `xn--...jp`），同时保留展示用主机/URL。
- 去掉默认端口（`http:80`、`https:443`）、`#fragment`、非根路径末尾的 `/`。
- 移除跟踪参数（`utm_*`、`gclid`、`fbclid`、`msclkid` 等），保留业务参数并按 key/value 排序，保证同一地址产生稳定的 `normalized_url`。
- **同一 `normalized_url` 只对应一个机会**（数据库唯一索引 `uq_opportunities_normalized_url`）；同一域名下的不同资源页面会分别建立机会（`domains` 按主机名唯一）。
- **SSRF 防护**：解析域名得到的所有 IP 必须为公网地址；禁止 localhost、私网、链路本地、云 metadata（`169.254.169.254` 等）和非 HTTP(S)。重定向逐跳重新校验，最多 `FETCH_MAX_REDIRECTS=3` 次。

## 6. 任务队列与重试

- API 创建 `discovery_runs` 与 `jobs(job_type='discover_run')` 在同一事务提交。
- Worker 使用 `FOR UPDATE SKIP LOCKED` 原子领取任务（多 Worker 安全），默认每秒轮询 `WORKER_POLL_INTERVAL_SECONDS=5`。
- Worker 调用 API 内部端点执行；可重试错误按指数退避重新排队（`2^attempts` 秒，最长 300 秒），直到 `JOB_MAX_ATTEMPTS=3` 或不可重试错误；失败原因截断写入 `jobs.last_error`。
- 已成功的运行被重复执行时直接返回原结果（幂等）。
- 搜索计费口径：`billing.attempts` 表示实际尝试外发请求的次数（preflight/配置/预算阻断为 0，本地连接失败为 1）；`billed_basis` 在正常运行摘要中取值 `none`/`actual`/`conservative_attempt`，分别表示未计费、供应商请求成功计费、Brave 在本地连接错误时按尝试保守计费（不等于供应商确认账单）；`cost_basis` 进一步区分 `actual`/`conservative`/`none`。超时回收的未知占用标记 `billed_basis=unknown`（DeepSeek）或 `conservative_attempt`（Brave）、`cost_basis=unknown`/`conservative`、`budget_status=unknown_reserved`、`reconcile_required=true`，保留单位成本占用预算；人工对账 `python -m app.cli reconcile-search-usage` 后分别记为 `confirmed_actual`/`confirmed_zero` 并置 `budget_status=settled`。

## 7. 常见错误码

| 错误码 | 含义/处理 |
|---|---|
| `PROVIDER_CONFIG_ERROR` | 请求参数与 Provider 配置不匹配（如缺少种子/Feed URL） |
| `SEARCH_PROVIDER_DISABLED` | 搜索 API 未启用或未配置密钥（默认行为） |
| `SEARCH_DAILY_LIMIT_REACHED` / `DISCOVERY_QUERY_LIMIT_REACHED` / `EXTERNAL_API_BUDGET_EXCEEDED` | 达到配额或费用上限；等待次日/调整配置（需确认预算） |
| `EMPTY_IMPORT` / `INVALID_IMPORT` / `CSV_TOO_LARGE` / `CSV_CONTENT_REQUIRED` | 导入内容为空/格式错/超过字符上限 |
| `QUERY_REQUIRED` | `rss`/`search_api` 未提供查询词 |
| `INVALID_FEED` / `RSS_FETCH_FAILED` | Feed 非 RSS/Atom、含 DOCTYPE，或全部 Feed 抓取失败 |
| `FETCH_BLOCKED` / `UNSAFE_HOST` / `RESPONSE_TOO_LARGE` / `FETCH_TIMEOUT` | 抓取被 403/429 拒绝、地址不安全、响应超限或超时；不会绕过 |
| `KEYWORD_DISABLED` / `KEYWORD_EXISTS` | 关键词已禁用或重复 |

## 8. 测试数据与验证方式

仓库自带样例：

- `database/seeds/sample_seed_urls.txt`（2 条种子 URL）
- `database/seeds/sample_candidates.csv`（6 行，含重复、非法协议和内网地址）
- `database/seeds/sample_feed.xml`（RSS 2.0，2 条）
- `database/seeds/initial_keywords.sql`（15 条初始关键词）

自动化测试：`apps/api/tests/test_sprint2_units.py`（规范化/SSRF/Provider/设置约束）、`apps/api/tests/test_sprint2_discovery.py`（关键词权限、去重、溯源、幂等、CSV、RSS、预算闸门）。

端到端验证命令见 `docs/SPRINT_2_ACCEPTANCE.md`。

## 9. 后续如何新增一个发现源

1. 在 `apps/api/app/discovery/providers/` 实现新的 Provider 类，提供 `name`、`provider_detail` 与 `async def search(query, language, country, page_token=None) -> DiscoveryResult`。
2. 所有外呼统一走 `fetch_public_url` 或带同样安全校验的客户端；不得绕过 403/429 或验证码。
3. 在 `service.py` 的 `resolve_provider_detail` 与运行创建路由中注册配置校验与配额规则。
4. 补充单元测试（必须包含 SSRF/错误分级用例）并更新本文档。
