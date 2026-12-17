# P2 代码复审报告

- 当前状态同步（2026-12-17 二轮审计整改后）：本报告是 P2-01~P2-04 复审的历史记录，其中测试计数（192/194 passed 等）为当时仓库本地运行结果；二轮审计新增的 P1-05、P1-06、P2-05~P2-09 已完成本地实现与自动化验证，见 `P1_2ND_FIX_CHANGELOG.md`、`P1_2ND_FIX_TEST_REPORT.md`。代码基线：`main` @ `69c0cae` + 未提交工作树；**未创建 git 提交、未部署、未做生产验证**。其中 M3 的“未知预留成本按供应商规则（DeepSeek 归零）”已被二轮 P2-06 取代：超时未知预留不再归零，保留单位成本占用并须人工对账（见 `docs/DATABASE.md` 5.10）。
- 复审日期：2026-12-17
- 复审范围：P2-01 ~ P2-04 当前工作区改动（未提交），对应 `P1_FIX_CHANGELOG.md` 中的 P2 整改项与审计文档要求
- 复审依据：源码、测试、P2 实施记录与相关文档
- 自动化验证（M3 整改后）：`pytest -q tests/test_p2_discovery_budget.py tests/test_workflow_scheduler.py tests/test_sprint5_verification.py` → 32 passed
- 本轮只做复审，未修改业务代码、未创建 git 提交、未部署

## 一、复审结论

**复审阻断项与低优先级口径项均已处理，可提交。**（截至 2026-12-17 复审整改：M1、M2、M3 已修复并补测试；L1、L2 已完成整改并通过全量检查。）

P2-01 文档归档与链接检查、P2-02 文档口径统一、P2-03 大部分 canonical 风险逻辑、P2-04 预算预留与计费主流程基本落地；复审发现 **2 项需要修复后再提交的问题**：

1. P2-03 canonical 风险比较基准用了来源 URL，而不是 HTTP 最终 URL（重定向场景会误报/漏报）；
2. P2-04 搜索成功后若后续处理抛异常，运行记录中的计费摘要会被按失败重算，与已经成功计费的 `ExternalApiUsage` 记录不一致。

另有 1 项中等风险（崩溃后 `reserved` 计费预留无法自动回收，已修复）和若干低优先级测试/口径确认项。

## 二、问题清单

### M1（中高，P2-03 阻断）canonical 比较基准错误（已修复，2026-12-17）

- 证据：
  - `apps/api/app/verification/service.py:266`：
    `canonical_mismatch = is_canonical_mismatch(backlink.referring_page_url, page.canonical_url)`
  - 同文件 `:269` 才计算 `redirected = normalize_link_target(final_url) != normalize_link_target(backlink.referring_page_url)`
  - 同文件 `:79` 附近 `is_canonical_mismatch` 注释口径为“HTTP 最终 URL/来源 URL 与页面声明的 canonical 不同即标记风险”，但调用处只传了 `backlink.referring_page_url`（来源 URL）
  - 现有测试缺口：`apps/api/tests/test_sprint5_verification.py::test_verify_backlink_redirected_uncertain_and_inaccessible` 覆盖重定向但不含 canonical；`test_canonical_mismatch_is_independent_risk_and_deduplicated` 等 canonical 测试不含重定向
- 场景：
  - 来源 URL `https://example.com/old` 302 跳转到 `https://example.com/new`，最终页面声明 `<link rel="canonical" href="https://example.com/new">`；当前代码用 `/old` 与 `/new` 比较，会误报 `canonical_mismatch` / 写入 `risk_flags` 并发送风险通知；
  - 反向场景：最终页 `B` 的 canonical 指向来源 `A`（常见规范化指向首页或旧地址），当前代码比较 `A` 与 `A` 得到相同，漏报最终 URL 与 canonical 不一致。
- 建议修法：
  1. 改为 `canonical_mismatch = is_canonical_mismatch(final_url, page.canonical_url)`（`page` 已用 `extract_html(response.text, final_url)` 解析，canonical 相对地址按最终 URL 解析）；
  2. 补回归测试：重定向 + canonical 等于最终 URL 不报风险；重定向 + canonical 等于来源 URL/其他 URL 报风险；
  3. 顺带确认 `normalize_link_target` 忽略 scheme/www 是否适用于 canonical 业务口径（HTTP→HTTPS 或 www→非 www 的 canonical 变体目前视为相同，属于需要产品确认的口径点，至少应写进文档/测试预期）。
- 整改结果：已修复 `apps/api/app/verification/service.py:266` 改用 `final_url`；同步修复 `apps/api/app/routers/backlinks.py` 序列化风险标记（读取最近一次成功检查的 `final_url`，详情/列表接口一致）；新增 `test_canonical_mismatch_uses_final_url_after_redirect`，覆盖重定向 canonical 一致不误报、后续失败检查不覆盖最终 URL、canonical 指向来源地址时正确报风险；`apps/api/tests/test_sprint5_verification.py` 定向 11 passed。M2/M3 后续均已整改（见下）。

### M2（中高，P2-04）搜索已成功计费后，后续异常会把 run metadata 计费摘要重算为失败（已修复，2026-12-17）

- 证据：
  - `apps/api/app/discovery/service.py:534-542`：`provider.search` 返回后立即以 `success=True` 调用 `finalize_search_usage`，并置 `usage_finalized = True`；DeepSeek 为 `success_only`，此时 usage 行已落账 `cost_usd=0.00075`、`success=True`、`billed_request_count=1`
  - 同文件 `:690-707`：正常成功路径才在最后写 `metadata["billing"] = _billing_summary(..., success=True, ...)`
  - 同文件 `:759-779`：外层 `except Exception` 在 `usage_finalized=True` 时跳过 `finalize_search_usage`（正确），但随后若 `run.status != "success"` 仍用 `_billing_summary(provider_detail, success=False, external_requests=search_external_requests, ...)` 覆盖 `run.run_metadata["billing"]`
  - 触发窗口：`provider.search` 成功后，候选入库/去重/`DiscoveryRunItem` 写入/事务提交等后续步骤抛异常；此时 `run.status` 尚未提交为 `success`，异常分支会把运行记录改成 failed 且 billing 按失败计算
- 影响：
  - DeepSeek：`ExternalApiUsage` 已按成功请求扣费 `0.00075`（billed=1），但 `DiscoveryRun.run_metadata["billing"]` 会被写成 `billed_request_count=0`、`cost_usd=0`，运行页/API 与用量账不一致，审计“实际计费请求/成本可追溯”被破坏；
  - Brave：`per_request` 规则下仍会记为 billed，但 `successful_request_count` 会被写成 0，和实际已成功的供应商响应不符。
- 现有测试缺口：`test_execute_search_run_records_external_request_and_billing` 只覆盖成功到底；`test_execute_failed_search_run_records_billing_rule_and_request_count` 只覆盖 provider 直接失败，没有覆盖“provider 成功 + 后续处理异常”。
- 建议修法：
  1. 增加独立标志（如 `search_succeeded` / `search_billing_finalized`），记录 `provider.search` 成功和 finalized 时的 usage 计费结果；
  2. 外层异常分支生成 run billing 时，若搜索请求已成功 finalized，应按“搜索请求成功”的摘要填写（或直接复用 finalized usage 的 `billed_request_count`/`cost_usd`），不能根据 run 整体 `success=False` 重算；
  3. 补回归测试：mock provider 返回正常结果后，在候选处理/入库阶段注入异常，断言 `ExternalApiUsage.success is True`、`cost_usd` 为成功计费，且 `DiscoveryRun.run_metadata["billing"]` 与实际 usage 一致（DeepSeek 尤其要断言 billed=1/cost=0.00075）。
- 整改结果：`apps/api/app/discovery/service.py` 新增 `search_request_succeeded` 标志，在 `provider.search` 成功返回后置为 `True`；`except ProviderError` 与 `except Exception` 分支的计费收尾与 `metadata["billing"]` 摘要均按该标志取 `success=True`，不再因后续候选入库/事务异常把已成功的搜索计费重算为失败；未 finalize 时的异常收尾也按搜索实际成功状态 finalize。新增 `test_search_success_then_post_processing_failure_preserves_success_billing`（Brave/DeepSeek 两参数），在 provider 返回成功后于 `enqueue_evaluate_job` 注入异常，断言运行记录为 failed 但 `ExternalApiUsage.success is True`、billing 摘要的 `successful_request_count=1`、`billed_request_count=1`、成本与 usage 一致（DeepSeek 0.00075、Brave 0.005）。`test_p2_discovery_budget.py` 定向 8 passed（M3 整改后该文件共 11 passed）；全量 `scripts/check.ps1` 通过（M3 整改后 pytest 192 passed）。

### M3（中，P2-04 风险）`reserved` 计费预留在进程崩溃后不会自动回收（已修复，2026-12-17）

- 证据：`apps/api/app/discovery/service.py:225-282` 先 `db.add(ExternalApiUsage(... reserved=True, status="reserved", cost_usd=unit_cost))` 并 `db.commit()`，然后才发外部 HTTP 请求；若进程在请求前后/完成前崩溃、被 kill 或未执行 `finalize_search_usage`，该行永久保持 `reserved=True` 且 `cost_usd=unit_cost`。
- 影响：预算检查按 `ExternalApiUsage` 成本聚合，残留预留会持续占当日/当月预算直到人工清理，严重时导致发现任务被误判超预算；与“实际计费请求可追溯”可能出现永久 reserved 噪声。
- 建议：在启动/定时任务中按 `reserved=True` 且超过合理超时（例如数分钟/任务最大运行时长）回收或标记 `unknown/failed`，并按供应商规则保守处理成本；或至少实现告警与人工清理脚本，并在文档/测试中写明该口径。该项可结合 M2 一起设计，避免篡改已 finalized 记录。
- 整改结果（历史快照，后续被 P2-06 部分取代）：`apps/api/app/config.py` 新增 `SEARCH_RESERVATION_TIMEOUT_MINUTES`（默认 15，范围 1–1440，`.env.example` 同步）；`apps/api/app/discovery/service.py` 新增 `recover_stale_search_reservations()`，按 `occurred_at <= now - timeout` 且 `metadata.reserved is True`、`status == "reserved"` 锁定超时预留行，置 `success=False`、`reserved=False`、`status="unknown"`，按供应商规则计费（当时口径：DeepSeek `success_only` 成本归零/billed=0；Brave `per_request` 保守保留单次成本/billed=1），写入 `recovered_at`/`recovery_reason="reservation_lease_expired"`，不修改已 finalized 行；`apps/api/app/workflows/scheduler.py` 在 `execute_workflow` 定义校验后、槽位早退前调用回收（即使本 tick 返回 `ALREADY_EXECUTED`/`STALE_CYCLE` 也会回收），异常回滚并记录日志不阻塞工作流。`apps/api/tests/test_p2_discovery_budget.py` 新增 3 个测试覆盖供应商规则回收、超时/幂等、调度工作流回收。负控（临时令回收时 `billed=False`）两项测试失败（exit 1），恢复后定向 32 passed；全量 `scripts/check.ps1` 通过（pytest 192 passed）。**二轮 P2-06 变更**：超时未知预留（DeepSeek/Brave 均）保留单位成本为 `unknown_reserved`、`reconcile_required=true`，不再把 DeepSeek 成本归零；人工确认未计费后经 `reconcile_search_usage` 才释放预算。

### L1（低，P2-04 计费口径）`attempts` 固定为 1 及本地连接失败计费

- 证据：`apps/api/app/discovery/service.py:128` `_billing_summary` 返回 `"attempts": 1`，即使 search provider 在发外部请求前因配置/预算/ProviderError 返回，run metadata 仍是 attempts=1（external_request_count=0、billed=0）；`apps/api/app/discovery/providers/search.py:134` 在 `client.get` 前 `self.external_request_count += 1`，连接被拒/超时也会计入外发请求，Brave `per_request` 规则下会记 billed=1。
- 判断：当前无重试、每次 search 固定一次请求，主流程可解释；Brave 本地网络错误按保守策略计入账单是有意选择，但建议与供应商账单口径确认，并在告警/文档中区分“尝试请求”与“供应商确认计费请求”。如果未来加入重试，需要同步调整预算预留和计费摘要。
- 整改结果：`apps/api/app/discovery/service.py` 的 `_billing_summary`、`reserve_search_call`、`finalize_search_usage`、`recover_stale_search_reservations` 统一计费字段：`attempts = 1` 仅当搜索成功或 `external_request_count > 0`，否则为 0（preflight/配置/预算阻断=0，本地连接失败=1）；新增 `billed_basis`（`none` / `actual` / `conservative_attempt`）区分真实成功计费与保守尝试计费；预留行写入 `attempts=0`、`external_request_count=0`、`billed_basis="none"`；`docs/OPERATIONS_MANUAL.md`、`docs/DATABASE.md`、`docs/DISCOVERY_PROVIDER_GUIDE.md` 补充口径说明（Brave 本地连接失败的保守计费不等于供应商确认账单）。`apps/api/tests/test_p2_discovery_budget.py` 新增两项测试覆盖预算阻断 0 attempts 与 Brave 本地连接失败保守计费 1 attempt；负控（临时令 `attempts` 恒为 1）按预期失败（exit 1），恢复后定向该文件 13 passed。

### L2（低，P2-01 范围说明）文档链接检查扫描范围

- `scripts/check_doc_links.py` 仅显式扫描 `README.md` 与 `docs/**/*.md`，不扫描根目录的 `P1_FIX_*.md` / 根目录任务书等 Markdown。当前计划要求主要是 `docs/` 与 README；若希望根目录交付/审计文档也持续校验，建议把根目录 Markdown 纳入扫描或明确该检查的覆盖边界，避免后续新增根目录文档链接失效无人发现。
- 整改结果：`scripts/check_doc_links.py::_doc_files()` 改为扫描根目录 `*.md` 并合并 `docs/**/*.md`（去重排序）；当前检查通过：`34` 个 Markdown 文件、`41` 个本地链接。

## 三、已确认符合预期的部分

- **P2-01**：`.gitignore` 调整后保留 `docs/账号密码.txt`、`secrets/` 等敏感忽略规则；`scripts/check_doc_links.py` 加入 `scripts/check.ps1` 首步检查；已检查的 34 个 Markdown 文档、41 个本地链接通过。
- **P2-02**：`README.md`、`docs/ARCHITECTURE.md`、`docs/KNOWN_ISSUES.md`、`docs/N8N_WORKFLOW_GUIDE.md`、`docs/OPERATIONS_MANUAL.md` 已统一为“API 已实现、Worker 默认自动调度 WF-01~06、n8n 仅为可选模板/未联调验证”的口径，未再发现旧矛盾表述。
- **P2-03**：跨域 canonical、不存在/内网 canonical 不抓取、canonical 风险独立标记与通知去重均有测试覆盖；风险标记与来源 URL 以外的现有行为大体正确。问题集中在重定向场景下比较基准（M1）。
- **P2-04**：搜索预算事务级 advisory lock 原子预留、并发消费串行化、DeepSeek 成功计费/Brave 失败保守计费、发现运行 API 返回 `external_request_count`/`billing` 双摘要、前端用量标签与成本展示、超时预留按供应商规则回收（M3）均已落地；`test_p2_discovery_budget.py` 覆盖原子预留、并发消费、成功/失败计费规则、搜索成功后异常摘要与预留回收。M1/M2/M3 问题均已整改。
- **测试**：L1/L2 整改后定向 `apps/api/tests/test_p2_discovery_budget.py` 13 passed；全量 `scripts/check.ps1` 通过（pytest 194 passed、Worker 16 OK、前端 16 passed、Next build 15 路由、文档链接 34 文件 / 41 链接）。

## 四、提交前最小整改清单

1. 修复 M1（canonical 使用 `final_url` 比较）并补重定向 + canonical 回归测试。
2. ~~修复 M2（成功 finalized 搜索的 run billing 摘要不被异常分支按失败重算）并补“搜索成功后处理异常”的回归测试。~~ **已完成，2026-12-17。**
3. ~~对 M3 给出明确处置：补预留回收/告警与测试~~ **已完成，2026-12-17：新增超时预留回收与测试。**
4. ~~确认 L1/L2 口径；然后重跑 `scripts/check.ps1` 全量检查~~ **已完成，2026-12-17：L1 计费口径与 L2 文档扫描范围均已整改，全量检查通过（194 passed / 34 文件 / 41 链接）。**

## 五、提交建议

M1、M2、M3 已修复并补回归测试，L1/L2 口径项也已整改并通过全量检查，**建议提交**。实际状态（二轮审计同步）：仓库仍基于 `main` @ `69c0cae` 的未提交工作树，**未创建 git 提交、未部署、未触碰生产**；二轮审计整改 P1-05、P1-06、P2-05~P2-09 见 `P1_2ND_FIX_CHANGELOG.md` 与 `P1_2ND_FIX_TEST_REPORT.md`。
