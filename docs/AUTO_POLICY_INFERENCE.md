# 机会自动判定说明（免费 / 互链 / 自动化政策 / 申请方式）

> 适用版本：BacklinkPilot V1.0  
> 相关代码：`apps/api/app/risk_engine/inference.py`、`apps/api/app/analysis/service.py`、`apps/api/app/fetching/extract.py`、`apps/web/src/app/(protected)/opportunities/[id]/page.tsx`  
> 推断版本标识：`policy-auto-v1`

## 1. 为什么需要自动判定

Sprint 1–4 的规则引擎只识别页面里**明确写出的**词句（例如「无料掲載」「相互リンク不要」）。大多数资源页、链接集、大学/公共机构页面并不会写这些词，结果免费、互链、自动化政策全部变成「未确认」，审核人必须逐条手工核验，背离了「自动化发现、评估、初筛，人工确认后提交」的设计初衷。

自动判定模块在**不改变任何业务红线**的前提下，根据页面结构、页面文字和已知风险结果，先给出有依据的初判，把人工从「逐项全量核实」变成「核对自动判定的依据并批准/修正」。

## 2. 自动判定的字段

每一条机会会保存以下字段（与原来相同）：

| 字段 | 可能值 | 说明 |
|---|---|---|
| `opportunity_type` | directory / resource_page / editorial / community / product_listing / other | 机会页面类型 |
| `free_status` | free / unknown（以及规则层识别的 paid） | 是否免费 |
| `exchange_status` | no_exchange / unknown（以及规则层识别的 exchange_required） | 是否要求互链 |
| `automation_policy` | manual_only / allowed / prohibited / unknown | 自动化政策 |
| `submission_method` | form / email / editorial / manual / api | 建议申请方式 |

同时把完整依据写入 `opportunities.score_breakdown.policy_assessment`，在后台机会详情页的 **「自动判定结果与依据」** 卡片中展示：

- `decision`：`auto_inferred`（全部自动判定） / `partially_inferred`（部分仍需人工确认） / `blocked`（硬性拦截，不推断）
- `items`：每个字段的 `value`、`status`、`confidence`、`basis`、`source`

> **机器推断 ≠ 人工核实**：`free_status`、`exchange_status`、`automation_policy`、`submission_method` 的自动推断只用于初筛展示；人工核实结果单独保存在 `opportunities.policy_verification`（含核实人、时间、证据 URL、证据摘录/说明）。政策变化或重新评估后旧核实记录自动失效，必须重新核实；申请进入 `ready` 前要求四项人工核实记录完整且与当前值一致。
- `uncertainties`：仍无法自动确定的字段列表
- `notes`：说明与限制

状态含义：

| status | 页面显示 | 含义 |
|---|---|---|
| `explicit` | 页面明确 | 页面文字/结构中有直接依据（例如明写「無料掲載可」「相互リンク不要」） |
| `inferred` | 自动推断 | 根据页面类型、域名性质、缺失收费信号等综合推断，**不代表站点正式授权** |
| `policy_default` | 系统策略 | 依据 V1.0 合规策略给出的默认值（例如系统不自动注册/发邮件/提交，故默认「仅人工」） |
| `unknown` | 待人工确认 | 证据不足，不强行猜测 |
| `missing_signal` | 缺少线索 | 例如页面未发现任何表单、邮箱或投稿入口 |

## 3. 判定优先级与规则

### 3.1 硬性规则永远优先

先执行 `risk_engine/rules.py` 的硬性风控（黑名单、付费收录、链接交换、外链出售、垃圾/诈骗、低价值链接农场、禁止自动化等）。一旦命中硬性拦截：

- 机会直接保持拒绝/阻塞状态，不写入任何自动推断结果；
- 自动推断**不会覆盖或绕过**硬性规则、黑名单或白名单约束。

### 3.2 页面类型

根据标题、描述、正文词句和链接结构识别：目录/链接集（directory）、资源页（resource_page）、编辑文章（editorial）、社区/论坛（community）、产品列表（product_listing），其余归为 other，并记录匹配依据与外部链接数量。

### 3.3 免费状态

1. 页面明确出现「無料掲載」「免费收录」「submit for free」等表述 → `free`（explicit）。
2. 否则，若页面属于资源型/目录型（resource_page、directory、community、editorial 等）或域名属于公共机构后缀（`.ac.jp`、`.go.jp`、`.lg.jp`、`.edu`、`.gov`、`.gov.uk`、`.ac.uk`、`.edu.au`、`.or.jp`、`.int`）：
   - 未发现收费信号（有料掲載、掲載料、月額、membership fee、sponsored 等）→ `free`（inferred，置信度中），依据中明确写明「自动推断，非页面明示」；
   - 发现收费信号但未达到硬拦截阈值 → 保留 `unknown` 并列入 `uncertainties`，交人工确认。
3. 其他普通商业页面没有免费依据 → 保持 `unknown`，不为了减少人工而强行置为免费。

### 3.4 互链要求

1. 页面明确出现「相互リンク不要」「no link exchange」「返礼不要」等 → `no_exchange`（explicit）。
2. 否则与免费状态同样的可推断条件下，页面未出现「相互リンク」「リンク交換」「相互リンクを希望」等要求 → `no_exchange`（inferred）。
3. 其他情况保持 `unknown` 并列入 `uncertainties`。

### 3.5 自动化政策

1. 页面明确允许 API 或自动化提交 → `allowed`（explicit；但 V1.0 **仍不执行自动提交**，仅作为申请方式参考）。
2. 页面明确禁止自动化/爬虫提交 → `prohibited`（explicit；规则层会硬性拦截）。
3. 页面声明只能人工/邮件/表单 → `manual_only`（explicit）。
4. 没有明确表述 → `manual_only`（policy_default，置信度高）：依据 V1.0 不自动注册、不自动发邮件、不自动提交，且未发现公开 API 提交方式。

### 3.6 申请方式

按以下顺序判定，并记录命中的依据：

1. 页面存在可提交表单（排除密码表单、评论表单、搜索表单；识别 action 关键词、文本域+邮箱/字段、邮箱+字段等）→ `form`
2. 页面存在 `mailto:` 邮箱 → `email`
3. 显式允许 API 自动化提交 → `api`（仅提示，V1.0 不自动调用）
4. 页面存在表单/申请入口链接（路径含 entry/apply/form/submit/register/contact-form/inquiry-form 等）→ `form`
5. 页面存在联系/投稿入口链接（如 /contact、お問い合わせ、投稿、掲載 等）→ `editorial`
6. 以上都没有 → `manual`（缺少线索，需要人工查找投稿方式）

**社交分享链接过滤**：提取器会排除常见的分享/书签 URL（如 `b.hatena.ne.jp/entry/...`、Twitter/X intent、Facebook sharer、LINE share、Pinterest、LinkedIn share 等），避免把「分享本页」误判为投稿入口。

## 4. 人工闸门与红线保持不变

- 自动判定只影响机会的初筛字段和审核状态（有不确定项时为「需进一步调研」，全部确定时为「待审核」）；**永远不会把机会自动批准（`auto_approved=false`）**。
- 业务硬约束不变：只接受免费外链、拒绝互链/付费/垃圾站、不自动注册、不绕过验证码/反爬、不自动群发、所有外部提交必须人工确认、不虚构 ShikakuCheck 信息。
- 人工审核仍是最终闸门：审核人需查看「自动判定结果与依据」，确认依据成立后点击「审核通过」；如依据不足或判断有误，可在「人工复核 / 修正判定（可选）」中改选并填写复核说明（写入审计日志）。
- 申请准出要求：机会已审核通过、非硬性拦截、非黑名单、免费状态为 `free`、互链为 `no_exchange`、自动化政策不是 `prohibited`、提交入口/主题/正文齐全，并且四项政策均有人工核实记录（核实人、时间、证据 URL、证据摘录/说明非空且值与当前一致）；纯机器推断不能进入 `ready`。提交待批准时需逐项确认免费、无需互链、当前人工提交方式。申请批准与「已提交」登记仍需要人工确认与证据。
- 自动推断不是站点授权，也不等于发布成功；外链发布后仍由外链验证流程检查实际链接是否存在、是否 nofollow/sponsored、是否被 noindex 等。

## 5. 本地真实页面复评示例（2026-12-16）

对用户在后台创建的 4 条 seed 机会执行强制重新抓取与评估（通过内部 API，未触碰生产）：

| 页面 | 类型 | 免费 | 互链 | 自动化 | 申请方式 | 评分 | 页面证据摘要 |
|---|---|---|---|---|---|---|---|
| https://dokugaku-guide.com/...（お役立ちリンク集｜資格試験・独学の公式情報） | resource_page | free（自动推断） | no_exchange（自动推断） | manual_only（系统策略） | editorial | 81 | 页面为链接集；存在 /contact/ 联系入口；分享链接已过滤 |
| https://www.tech.eng.osaka-u.ac.jp/link | resource_page | free | no_exchange | manual_only | manual | 67 | 仅搜索表单，无投稿/联系线索，需人工查找投稿方式 |
| https://www.fukushi-work.jp/toukei/index_7.html | resource_page | free | no_exchange | manual_only | manual | 58 | リンク集页面，无表单/邮箱/投稿入口 |
| https://law.meijigakuin.ac.jp/kokutai/link | resource_page | free | no_exchange | manual_only | editorial | 78 | 首次因 robots.txt 超时失败，重试后评估成功；存在联系入口 |

> 说明：以上 4 条仅为「自动初判」，后台审核状态均为「待审核」，仍需你人工看一下判定依据后决定是否审核通过。评分与字段来自本地数据库实际结果；生产环境仍保持未部署状态。

## 6. 如何重新评估

- 后台方式：在「发现任务」重新提交该页面（种子 URL/CSV/RSS），或由 Worker 重新抓取；系统会在抓取评估时重新推断。
- 本地开发方式：调用内部端点（需要 `.env` 中的 `INTERNAL_API_TOKEN`，仅限本机/内部网络，不要暴露到公网）：

```powershell
# 在项目根目录执行；$id 为机会 UUID
$token = (Get-Content -Encoding UTF8 .env | Where-Object { $_ -match '^INTERNAL_API_TOKEN=' } | Select-Object -First 1) -replace '^INTERNAL_API_TOKEN=',''
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8101/api/v1/internal/opportunities/<机会UUID>/evaluate" `
  -Headers @{ 'X-Internal-Token' = $token } `
  -ContentType 'application/json' `
  -Body (@{ force_fetch = $true } | ConvertTo-Json)
```

- 评估结果写入 `opportunities` 与 `score_breakdown.policy_assessment`，不会修改 `audit_logs`；人工复核和审核动作会写审计。

## 7. 已知限制与注意事项

1. **推断基于规则与页面证据，不是站点正式授权**。公共机构域名/资源页在未发现收费信号时会被推断为免费、无需互链，但审核人仍应核对页面；发现页面收费、要求互链或禁止自动化时，应人工修正或直接加入黑名单。
2. **无任何线索的页面不会被强行判定**：普通商业页面或未提供联系方式/表单的页面会保留「未确认」并进入「需进一步调研」，这是有意保留的安全边界。
3. **仅解析服务端返回的 HTML**：JavaScript 动态渲染的表单/链接无法识别，可能需要人工查看页面后修正判定。
4. **联系/投稿链接不等同于表单**：系统只抓取机会页面本身，不会自动打开联系页；因此「人工编辑投稿」仍需要人工打开入口并按站点说明操作。
5. **robots.txt/网络超时会导致评估失败**：保留页面已有结论不变，可在网络恢复后重试；不会绕过 robots 或验证码。
6. **硬性规则优先**：若页面命中付费收录、互链、垃圾/诈骗、外链出售或禁止自动化，仍直接拒绝，不会因为自动推断而放行。
7. **AI 评估默认关闭**：本自动判定完全由本地规则与页面结构完成，不需要付费 API、不产生外部费用。
