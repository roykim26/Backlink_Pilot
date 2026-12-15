# BacklinkPilot V1.0 评分模型说明（Sprint 3）

> 适用范围：`apps/api/app/scoring/`、`apps/api/app/ai/`、`apps/api/app/analysis/`。
> 核心原则：评分只用于辅助人工判断，**任何规则分或 AI 建议都不会自动把机会标为 `approved`**；最终是否提交始终由人工审核决定。

## 1. 六维评分与权重

| 维度 | 代码字段 | 权重 | 主要判断依据 |
|---|---|---|---|
| 主题相关性 | `relevance` | 25 | 页面标题/描述/正文与发现关键词、分类、领域的匹配度；URL 与关键词相关性 |
| 内容质量 | `content_quality` | 20 | 正文长度、标题层级、标题/描述完整性、是否有实质内容 |
| 站点合法性 | `site_legitimacy` | 15 | `https`、About/Contact/Privacy 页面、域名黑名单/白名单标记 |
| 技术质量 | `technical_quality` | 15 | HTTP 状态、可抓取性、`noindex`/robots 惩罚、HTML 结构完整性 |
| 链接环境 | `link_environment` | 15 | 外链数量、nofollow 外链占比、sponsored 标记、链接质量信号 |
| 提交价值 | `submission_value` | 10 | 机会类型（directory/resource_page/editorial/community/product_listing/other）、是否免费、是否无需交换、自动化政策 |

- 权重定义：`apps/api/app/scoring/model.py` 的 `SCORE_WEIGHTS`。
- 规则分 `rule_score` 由 `score_rules()` 计算，输出 0–100 及各维度明细；`hard_block=True` 时规则总分为 0。
- 评分版本写入 `opportunities.score_breakdown.scoring_version`（当前 `rule-v1`）。

## 2. 评分档位（Score Bands）

| 总分 | 档位 | 中文说明 | 建议动作 |
|---|---|---|---|
| ≥ 85 | `high_priority_human_review` | 高优先级待人工审核 | 优先人工复核，不自动通过 |
| 70–84.99 | `normal_human_review` | 常规待人工审核 | 常规人工复核 |
| 50–69.99 | `needs_more_research` | 需进一步调研 | 人工补充判断 |
| < 50 | `suggest_reject` | 建议拒绝 | 仅作建议，仍由人工决定 |

- 最终分数 `final_total` 四舍五入保留两位小数，`opportunities.quality_score` 为整数（0–100）。
- `score_breakdown.band` / `band_label` / `recommended_action` 同步写入，`auto_approved` 恒为 `false`。

## 3. 规则分与 AI 分的关系

1. **规则分先算**：页面抓取成功后，先做硬性风控 `evaluate_risks()`，再算 `score_rules()`。
2. **硬拦优先**：命中最严风险（黑名单/付费/交换/垃圾/诈骗/外链出售等）时：`review_status=rejected`、`quality_score=0`、`hard_block_reason` 写入原因；AI 调用被跳过（`ai_status=skipped`，`ai_skip_reason=HARD_BLOCK`）。
3. **非硬拦时**：默认以规则分 `rule_total` 作为 `final_total`；若 AI 启用且调用成功返回合法 JSON，则用 AI 的 `total_score` 作为 `final_total`（并保留 `rule_total`、`rule_dimensions` 供人工对照）。
4. **AI 只给建议**：AI 输出中的 `decision`、`free_status`、`exchange_status`、`automation_policy`、`risk_flags` 只会追加风险标记并触发人工复核，不会自动改 `approved`。
5. **不确定即需人工**：`free_status` / `exchange_status` / `automation_policy` 任一为 `unknown`，或有 AI 风险/低置信/失败标记时，`review_status=needs_review`，否则可为 `pending`（仍不会自动通过）。

### 3.1 AI 跳过原因（`score_breakdown.ai_skip_reason`）

| 原因码 | 含义 |
|---|---|
| `HARD_BLOCK` | 规则引擎已硬拦，不调用 AI |
| `AI_DISABLED` | `AI_ENABLED=false`（V1.0 默认） |
| `AI_KEY_MISSING` | 未配置 `DEEPSEEK_API_KEY` |
| `AI_DAILY_REQUEST_LIMIT` | 未设置每日上限或当日成功/失败调用已达上限 |
| `EXTERNAL_API_BUDGET` | 日/月外部 API 预算为 0 或已用尽 |

跳过时仍会写一条 `ai_evaluations` 记录（`status=skipped`、`cost_usd=0`），不发起任何外部请求。

## 4. AI 调用与输出校验

- 默认关闭：`AI_ENABLED=false`、`AI_DAILY_REQUEST_LIMIT=0`、`EXTERNAL_API_*_COST_LIMIT_USD=0`。启用前必须由用户确认预算。
- 调用参数：`DEEPSEEK_API_BASE_URL` + `DEEPSEEK_API_KEY`，模型 `DEEPSEEK_CHAT_MODEL`，`temperature=0`、`response_format=json_object`、超时 `AI_TIMEOUT_SECONDS`。
- 提示词版本：`AI_PROMPT_VERSION=eval-v1`（定义于 `apps/api/app/ai/prompt.py` 的 `PROMPT_VERSION`；每次改提示词须递增并写入 `ai_evaluations.prompt_version`）。
- 输入：URL/域名、标题、描述、正文摘录（受 `AI_MAX_INPUT_CHARS` 限制）、外链样本、规则分与风险上下文；提示词明确禁止编造 ShikakuCheck 的产品功能、用户数据、评价或机构关系。
- 输出 JSON 必须通过 `validate_ai_output()` 严格校验（字段、范围、枚举、`evidence` 数组等）；不合法记为 `status=failed` 并打 `AI_FAILED` 标记。
- 评估记录保存在 `ai_evaluations`（请求/响应/建议/置信度/状态/token 与估算成本），调用成本写入 `external_api_usage`。
- 成本估算使用 `DEEPSEEK_API_KEY` 所在配置的价格参数 `AI_INPUT_COST_PER_MILLION_USD` / `AI_OUTPUT_COST_PER_MILLION_USD`（默认 0.27 / 1.10 USD 每百万 token，启用前需按官方价格复核）。

## 5. AI 追加的风险标记

| 标记 | 含义 |
|---|---|
| `AI_LOW_CONFIDENCE` | AI 置信度低于 `AI_MIN_CONFIDENCE`（默认 0.6） |
| `AI_SUGGESTED_REJECT` | AI 建议拒绝 |
| `AI_SUGGESTED_HARD_BLOCK` | AI 标记 `hard_block=true` |
| `AI_FLAGGED_PAID` | AI 认为需要付费；若规则判 free 则同时加 `AI_CONFLICT_FREE_STATUS` |
| `AI_FLAGGED_EXCHANGE_REQUIRED` | AI 认为需要交换链接；与规则冲突加 `AI_CONFLICT_EXCHANGE_STATUS` |
| `AI_FLAGGED_AUTOMATION_PROHIBITED` | AI 认为禁止自动化；与规则冲突加 `AI_CONFLICT_AUTOMATION_POLICY` |
| `AI_FAILED` | AI 调用/校验失败 |
| `AI_RISK_<原标记>` | AI 返回的任意其他风险标记（清洗为大写下划线） |

## 6. score_breakdown 主要字段

`scoring_version`、`weights`、`rule_total`、`rule_dimensions`、`rule_notes`、`ai_total`、`ai_confidence`、`ai_status`、`ai_decision`、`ai_skip_reason`、`final_total`、`band`、`band_label`、`recommended_action`、`requires_human_review`、`auto_approved`（恒 false）、`uncertainties`、`whitelisted`、`hard_block`、`hard_block_reason`、`risk_evidence`、`evaluated_at`、`prompt_version`。
