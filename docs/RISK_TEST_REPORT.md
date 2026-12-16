# BacklinkPilot V1.0 风控与抓取安全测试报告（Sprint 3）

> 结论：Sprint 3 的抓取安全、硬性风控与评分链路已通过自动化测试与本地端到端验证；**未发起任何付费 API 调用**（搜索 API 与 AI 均保持关闭）。

## 1. 测试范围与结果

| 测试集 | 命令 | 结果 |
|---|---|---|
| 后端单元与集成测试 | `cd apps\api; .\.venv\Scripts\python.exe -m pytest -q` | **104 passed**（含 `test_sprint3_units.py`、`test_sprint3_api.py`） |
| Worker 测试 | `cd workers\backlink_worker; .\.venv\Scripts\python.exe -m unittest discover -s tests -v` | **Ran 11 tests OK**（含 `test_sprint3_jobs.py`） |
| 全量检查脚本 | `.\scripts\check.ps1` | 退出码 0「全部检查通过。」（pytest + worker + `tsc --noEmit` + vitest 6 passed + next build 成功） |
| 容器健康 | `docker compose ps` | `backlinkpilot-postgres/api/worker/web` 全部 healthy |
| 本地端到端 | 临时脚本（已删除），真实 HTTP + Worker | `SPRINT3_E2E_OK`（见第 4 节） |

## 2. 抓取安全（SSRF / robots / 限速 / 验证码）

- **SSRF 防护**：复用 Sprint 2 的 URL 规范化与安全解析（`apps/api/app/discovery/http.py`）：只允许 `http/https`；解析后拒绝 localhost、私网、链路本地、云 metadata 等地址；重定向每一跳都重新校验；限制 `FETCH_MAX_REDIRECTS`、`FETCH_MAX_RESPONSE_BYTES` 与连接/读取超时。
- **robots.txt**：`apps/api/app/fetching/robots.py` 在抓取页面前按 User-Agent 检查；robots 获取超时/失败会以可重试错误返回，遵守 `FETCH_RESPECT_ROBOTS=true`；禁止抓取时返回 `ROBOTS_DISALLOWED`、`page_status=blocked`、`review_status=needs_review`。
- **限速**：`apps/api/app/fetching/rate_limit.py` 使用数据库 `app_settings` 计数（多进程安全），按域名最小间隔、每日每域上限、全局每小时上限（`FETCH_PER_DOMAIN_MIN_INTERVAL_SECONDS=5`、`FETCH_PER_DOMAIN_DAILY_LIMIT=20`、`FETCH_GLOBAL_HOURLY_LIMIT=120`）限流；被限流时返回 `RATE_LIMITED` 并保留原页面状态。
- **验证码/反爬识别**：`apps/api/app/fetching/fetcher.py` 的 `detect_captcha()` 检测 Cloudflare challenge、reCAPTCHA、hCaptcha、常见“Just a moment / Verify you are human / Checking your browser”等标记；命中后返回 `CAPTCHA_DETECTED`、`page_status=blocked`，**不绕过、不重试绕过**。
- **访问受限响应**：401/403/429 记为 `blocked`（`HTTP_401/403/429` 等）；仅 5xx/429 在抓取层标记可重试，404 等 4xx 记为 `inaccessible`，由 Worker 按 `JOB_MAX_ATTEMPTS=3` 退避处理。
- **不启用 Playwright**：`ALLOW_PLAYWRIGHT=false`（V1.0 默认），不自动启动浏览器规避反爬。
- **抓取日志不保存密钥**：User-Agent 使用 `FETCH_USER_AGENT`（含 `FETCH_CONTACT_EMAIL`），不写入任何 API Key。

### 2.1 抓取失败状态映射（`app/analysis/service.py`）

| 抓取结果 | page_status | review_status | risk_flags |
|---|---|---|---|
| unsafe URL / SSRF | `blocked` | `rejected` | `UNSAFE_URL`（`hard_block_reason=UNSAFE_URL`） |
| invalid URL | `blocked` | `needs_review` | `INVALID_URL` |
| robots 禁止 / 401/403/429 / 验证码 | `blocked` | `needs_review` | `ROBOTS_DISALLOWED` / `HTTP_403` / `CAPTCHA_DETECTED` 等 |
| rate_limited | 保持原状态 | 保持 | `RATE_LIMITED` |
| HTTP 4xx（非 401/403/429）/ 非 HTML 等 | `inaccessible` | `needs_review` | `HTTP_404` / `NON_HTML_CONTENT` 等 |
| 网络超时 / 5xx / robots 获取暂时失败 | 不改状态，Worker 重试 | — | — |

## 3. 硬性风控规则（`apps/api/app/risk_engine/rules.py`）

### 3.1 黑名单优先级

- 黑名单表 `blacklist_domains`（`domain`、`reason_code`、`reason_note`、`created_by`、`created_at`、`expires_at`）；域名完全匹配或其子域匹配（`sub.example.com` 命中 `example.com`），过期条目不生效。
- 黑名单在规则引擎最前面判断：**直接硬拦**，`hard_block_reason` 取黑名单原因码（非法值回退 `MANUAL_BLOCK`），`risk_flags` 包含 `BLACKLISTED` 与该原因码；其他规则不再改变结论。
- 种子 reason_code：`PAID_LINK_REQUIRED`、`LINK_EXCHANGE_REQUIRED`、`SPAM_CONTENT`、`MALWARE_OR_SCAM`、`LINK_SELLING`、`AUTOMATION_PROHIBITED`、`IRRELEVANT_LOW_VALUE`、`MANUAL_BLOCK`。
- 白名单 `whitelist_domains` 仅追加 `WHITELISTED` 标记与证据，**不会绕过黑名单或硬性规则**。

### 3.2 文本硬规则（按优先级）

| 规则码 | 触发示例（多语言关键词，大小写不敏感，基于 title/description/headings/正文摘录/URL） | 结果 |
|---|---|---|
| `PAID_LINK_REQUIRED` | paid post / paid link / listing fee / 有料掲載 / 掲載料 / 月額 等 | 硬拦 rejected，score=0 |
| `LINK_EXCHANGE_REQUIRED` | link exchange / reciprocal link / 相互リンク / リンク交換 等（先剔除“相互リンク不要”等否定表达） | 硬拦 rejected |
| `LINK_SELLING` | sell links / buy links / リンク販売 等 | 硬拦 rejected |
| `SPAM_CONTENT` | casino / gambling / porn / カジノ / ギャンブル / アダルト 等 | 硬拦 rejected |
| `MALWARE_OR_SCAM` | malware / phishing / scam / マルウェア / 詐欺サイト 等 | 硬拦 rejected |
| `IRRELEVANT_LOW_VALUE` | link farm / free backlinks / backlink generator / 相互リンク集 等 | 硬拦 rejected |
| `AUTOMATION_PROHIBITED` | 页面声明禁止自动提交等 | 硬拦（若未硬拦） |
| `MANUAL_SUBMISSION_ONLY` | 仅接受人工提交（如按邮件/表单人工联系） | `automation_policy=manual_only`，不硬杀，转人工 |

- 非硬拦时给出：`free_status`（`free` / `paid` / `unknown`）、`exchange_status`（`no_exchange` / `exchange_required` / `unknown`）、`automation_policy`（`allowed` / `prohibited` / `unknown` / `manual_only`）；无法确定一律 `unknown` 并触发人工复核。
- 硬规则也作用于已抓取快照：对同一机会再次评估（复用快照）时，黑名单变更会立即重新判定。

## 4. 本地端到端验证（真实 HTTP + Worker + PostgreSQL）

时间：2026-12-15；环境：本机 Docker Compose 四容器 healthy；管理员测试账号为临时创建并在测试后删除。

| 步骤 | 结果 |
|---|---|
| 登录 `POST /api/v1/auth/login` | 200，返回 CSRF Token |
| `GET /api/v1/opportunities` | 200 |
| 黑名单 CRUD：新增 201 → 修改 200 → 删除 200 | 成功 |
| `POST /api/v1/opportunities/{id}/evaluate`（正常站点 `https://example.com/`） | 202 创建 job；Worker 实抓成功：`page_status=fetched`、`review_status=needs_review`、`quality_score=46`、`free_status=unknown`、`exchange_status=unknown`、`automation_policy=unknown`、`ai_status=skipped`、`auto_approved=false`、`evaluations=2`（一次 skipped 记录与重评）、`snapshots=1` |
| 加入黑名单 `example.com`（`PAID_LINK_REQUIRED`）后再次评估（复用快照） | 202 job；`review_status=rejected`、`quality_score=0`、`hard_block_reason=PAID_LINK_REQUIRED`、`risk_flags=["BLACKLISTED","PAID_LINK_REQUIRED"]` |
| 未登录 `GET /api/v1/opportunities` | 401 |
| 审计日志 | 包含 `opportunity.evaluate_requested`、`blacklist.domain_added`、`blacklist.domain_updated`、`blacklist.domain_removed` |

说明：本机容器访问 `example.com` 偶发超时（`ROBOTS_FETCH_TIMEOUT` / `FETCH_TIMEOUT`），属外部网络波动；硬拦验证改用复用快照方式保证确定性。测试结束后临时用户、临时机会与黑名单记录均已清理，开发库恢复原有 4 条机会。

## 5. 合规约束验证

- 代码层硬保护：`AUTO_SUBMIT_ENABLED` / `AUTO_REGISTER_ENABLED` / `AUTO_EMAIL_ENABLED` 任一为 true 时 API 与 Worker 拒绝启动（`test_config.py`）。
- `AUTO_SUBMIT` 不存在自动提交路径；所有外部提交必须人工确认（`submissions` 表 CHECK 约束）。
- 无付费调用：`AI_ENABLED=false`、`DEEPSEEK_SEARCH_ENABLED=false`、`BRAVE_SEARCH_ENABLED=false`、`SEARCH_PROVIDER=none`、`AI_DAILY_REQUEST_LIMIT=0`、`EXTERNAL_API_DAILY/MONTHLY_COST_LIMIT_USD=0`；测试中使用假客户端/传输，不访问真实 DeepSeek 或搜索 API。
- 不虚构 ShikakuCheck 信息：AI 提示词明确禁止编造；本轮未产生任何对外提交或邮件。
- 所有风控与评分结果仅辅助人工审核；`auto_approved` 恒为 false，测试断言覆盖。

## 6. 已知限制与后续建议

- 规则为关键词/启发式匹配，可能存在误判或漏判；因此所有 `unknown`、AI 标记与低置信结果都会转 `needs_review`，需要人工复核。白名单仅做记录标记，不会覆盖硬拦。
- 当前未实现页面 JS 渲染（`ALLOW_PLAYWRIGHT=false`），SPA 站点可能提取不到正文，后续可由用户决定是否启用（会增加内存/CPU 占用）。
- 生产部署时需将 `FETCH_CONTACT_EMAIL`、`FETCH_USER_AGENT` 替换为真实联系方式，并保持限速为保守值。
