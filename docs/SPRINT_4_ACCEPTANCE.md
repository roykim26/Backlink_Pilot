# BacklinkPilot V1.0 Sprint 4 验收说明

日期：2026-12-15

> 范围：人工审核后台与申请管理（机会列表/详情/筛选、审核动作与审计、黑名单/白名单、日语/英语申请模板、邮件草稿与表单字段准备、人工确认、提交证据记录、第三方反馈）。**未触碰生产服务器，未启用任何付费 API，系统不会自动发送邮件或提交网页表单。**

## 1. 本 Sprint 交付内容

- 后端审核动作 `apps/api/app/routers/opportunity_reviews.py`：`POST /api/v1/opportunities/{id}/approve`、`/reject`（必填说明）、`/needs-research`、`/verify`（人工核验免费/互链/自动化政策/申请方式）、`/block-domain`、`/whitelist-domain`；全部写审计；硬拦机会与有效黑名单不能批准；白名单仅标记不绕过硬规则。
- 申请模块 `apps/api/app/submissions/`：
  - `templates/ja.json`、`templates/en.json`：日语/英语申请模板（`ja-v1`/`en-v1`，`model_version=template-only-v1`），只使用 ShikakuCheck 已知信息；
  - `template_registry.py`：模板加载、列表与草稿渲染；
  - `service.py`：申请状态集合、黑/白名单查询、`evaluate_ready_gate` 门禁（未批准、硬拦、黑名单、页面 blocked、非免费、需互链、禁止自动化、自动提交方式、缺目标入口/主题/正文均拦截）；
- 申请 API `apps/api/app/routers/submissions.py`：列表/创建草稿/详情/编辑（保存修订）/`ready`（三项人工确认）/`approve`（人工批准确认）/`mark-submitted`（必须已批准 + 人工确认 + 证据 URL 或执行说明）/`record-response`（replied/needs_info→pending，accepted→accepted，rejected→rejected）；每次状态变化写审计；`submission_method=api` 被门禁禁止。
- 模板接口 `GET /api/v1/submission-templates`（需登录）；申请响应返回 `template_version`、`model_version`、`form_fields`。
- 数据库迁移 `database/migrations/versions/c4f8a2d6e910_sprint4_submission_templates.py`：`submissions` 新增 `template_version`、`model_version`、`form_fields JSONB NOT NULL DEFAULT '[]'`。
- 管理后台页面（Next.js App Router）：
  - 受保护布局与顶部导航 `ProtectedNav.tsx`；
  - `/dashboard` 运营后台快捷入口；
  - `/opportunities` 机会列表筛选与分页；`/opportunities/[id]` 机会详情、人工审核、人工核验、拉黑/白名单、创建申请草稿；
  - `/submissions` 申请列表与从机会创建草稿；`/submissions/[id]` 编辑、待批准确认、人工批准、记录人工提交与证据、记录第三方反馈、表单字段与修订历史；
  - `/domains` 黑/白名单管理；`/audit` 审计日志（仅管理员）；
  - `labels.ts` 中文标签与时间格式化、`client-api.ts` 错误 blockers 展示、`types.ts` 类型。
- 文档：`docs/OPERATIONS_MANUAL.md`（人工操作手册）、本验收说明；更新 `README.md`、`docs/DATABASE.md`。

## 2. 自动化测试结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端测试 | `cd apps\api; .\.venv\Scripts\python.exe -m pytest -q` | **115 passed**（其中 `tests/test_sprint4_api.py` 10 passed；含新增迁移列测试） |
| Worker 测试 | `cd workers\backlink_worker; .\.venv\Scripts\python.exe -m unittest discover -s tests -v` | **Ran 11 tests OK** |
| 全部检查 | `.\scripts\check.ps1` | 退出码 0，「全部检查通过。」（pytest 115 + worker 11 + 前端 typecheck + vitest 10 passed + next build 成功） |
| 迁移回环 | 临时空库 `alembic upgrade head` → `downgrade base` → `upgrade head` | 成功，`c4f8a2d6e910 (head)`；临时库已删除 |
| 容器 | `docker compose ps` | postgres / api / worker / web 全部 healthy（api、web 已用新镜像重建） |
| 本地端到端 | 临时验证脚本（已删除） | `SPRINT4_E2E_OK` |

## 3. 本地端到端验证（真实 HTTP 经 Web 代理 + PostgreSQL）

验证流程与结果：

1. 未登录访问 `/opportunities` 307 → `/login`；未登录 `GET /api/v1/opportunities` 401。
2. 临时管理员经 Web 代理登录 200；`/dashboard`、`/opportunities`、`/submissions`、`/domains`、`/audit` 均返回 200。
3. 未批准机会创建申请返回 409（未批准机会不能进入申请）。
4. 机会 `approve` 200 → `verify` 200（免费/无需互链/仅人工/表单）；模板接口返回 `ja`、`en`。
5. 创建申请草稿 201：`submission_status=draft`、`template_version=ja-v1`、`model_version=template-only-v1`、`form_fields` 非空、主题含 ShikakuCheck；编辑主题 200 并生成新修订版本。
6. 草稿直接标记已提交被拒；`ready` 缺少任一确认返回 400，三项确认齐全后 200 `ready`。
7. 未人工批准标记已提交返回 409；`approve` 缺少 `confirm_rules` 返回 400，确认后 200 并记录 `approved_by/at`。
8. 标记已提交缺少人工确认返回 400、缺少证据返回 400；勾选确认并填写执行说明 + 证据 URL 后 200 `submitted`，记录 `submitted_by/at`。
9. 记录第三方反馈 `accepted` 200 → `response_status=accepted`、`submission_status=accepted`。
10. 申请详情含 ≥2 条修订历史；审计日志包含 `opportunity.approved`、`opportunity.verified`、`submission.created/updated/marked_ready/approved/marked_submitted/response_recorded`。
11. 临时用户、域名、机会、申请与修订已清理（审计日志按只增不改原则保留，临时用户删除后其审计 `actor_id` 置空、`actor_label` 保留）。

## 4. 测试过程中发现并修复

- 模板目录 `templates/__init__.py` 与同名模块 `templates.py` 冲突导致导入失败：模块改名 `template_registry.py`，所有引用同步更新（模板 JSON 在 `templates/` 下，保持为数据目录）。
- 申请批准幂等短路原先放在门禁检查前，可能放行 `submission_method=api`：改为先校验状态、`confirm_rules` 与门禁，再幂等返回。
- `schemas.py` 等响应序列化字段补齐（审核人/时间/备注、模板元数据、表单字段）。

## 5. 文件变更清单（相对上一提交 `d3123e5`）

修改文件：

- `apps/api/app/main.py`：注册 `opportunity_reviews`、`submissions`、`submission_templates` 路由。
- `apps/api/app/models/__init__.py`：`Submission` 增加 `template_version`、`model_version`、`form_fields`。
- `apps/api/app/routers/opportunities.py`：机会响应补充 `reviewer_id`、`reviewed_at`、`review_note`。
- `apps/api/app/schemas.py`：Sprint 4 请求/响应模型与字段。
- `apps/api/tests/test_migrations.py`：新增 Sprint 4 列与默认值迁移测试。
- `apps/web/src/app/(protected)/layout.tsx`：服务端鉴权后渲染导航布局。
- `apps/web/src/app/(protected)/dashboard/page.tsx`：去自有 header，改为运营后台快捷入口。
- `apps/web/src/lib/client-api.ts`：`ApiRequestError` 支持 `details` 与 blockers 拼接。
- `apps/web/src/lib/types.ts`：Sprint 4 类型定义。
- `README.md`、`docs/DATABASE.md`：状态、文档导航、迁移与 Sprint 4 说明。

新增文件：

- `apps/api/app/routers/opportunity_reviews.py`、`submission_templates.py`、`submissions.py`
- `apps/api/app/submissions/__init__.py`、`service.py`、`template_registry.py`、`templates/ja.json`、`templates/en.json`
- `apps/api/tests/test_sprint4_api.py`
- `database/migrations/versions/c4f8a2d6e910_sprint4_submission_templates.py`
- `apps/web/src/components/ProtectedNav.tsx`
- `apps/web/src/lib/labels.ts`、`apps/web/tests/labels.test.ts`
- `apps/web/src/app/(protected)/opportunities/page.tsx`、`opportunities/[id]/page.tsx`
- `apps/web/src/app/(protected)/submissions/page.tsx`、`submissions/[id]/page.tsx`
- `apps/web/src/app/(protected)/domains/page.tsx`
- `apps/web/src/app/(protected)/audit/page.tsx`
- `docs/OPERATIONS_MANUAL.md`、`docs/SPRINT_4_ACCEPTANCE.md`

## 6. 验收标准对照

| 验收项 | 结果 | 证据 |
|---|---|---|
| 未批准机会不能进入 ready | ✅ | `evaluate_ready_gate` 返回 `OPPORTUNITY_NOT_APPROVED`；`test_sprint4_api.py`；E2E 未批准创建申请 409、未批准标记已提交 409 |
| 未人工确认不能标记 submitted | ✅ | `mark-submitted` 要求 `operator_confirmed=true` 且已批准 + 证据/执行说明；数据库 CHECK 约束；E2E 多次拒绝断言 |
| 系统不能自动发送邮件或最终提交网页表单 | ✅ | 无邮件/表单 HTTP 提交实现；`submission_method=api` 被门禁拒绝；`AUTO_SUBMIT_ENABLED`/`AUTO_REGISTER_ENABLED`/`AUTO_EMAIL_ENABLED` 为 true 时 API/Worker 拒绝启动；模板仅生成草稿 |
| 所有状态变化均有审计记录 | ✅ | 审核、核验、拉黑/白名单、申请创建/编辑/ready/批准/提交/反馈均有 `record_audit`；E2E 审计动作集合断言通过 |
| 机会列表、详情、筛选 | ✅ | `/opportunities`、`/opportunities/[id]` 页面 + API |
| 审核动作和审计日志 | ✅ | 审核动作 API + `/audit` 管理员页面 + 只增不改触发器 |
| 黑名单、白名单 | ✅ | API（Sprint 3 已有，Sprint 4 增加机会详情内一键拉黑/白名单）+ `/domains` 页面 |
| 申请资料模板（日文/英文） | ✅ | `templates/ja.json`、`templates/en.json`，模板接口与测试 |
| 邮件草稿和表单字段准备 | ✅ | 草稿主题/正文可编辑 + `form_fields` 展示；不自动发送 |
| 人工确认和提交证据记录 | ✅ | ready 三项确认、approve 确认、mark-submitted 确认 + 证据 URL/执行说明、修订历史 |
| 人工操作手册 | ✅ | `docs/OPERATIONS_MANUAL.md` |

## 7. 未包含 / 下一步（Sprint 5）

本 Sprint 不包含外链台账、定时链接验证、n8n 工作流与通知。Sprint 5 计划（待用户确认后开始）：

1. `backlinks` 台账：从已接受申请/人工登记创建外链记录，记录 referring page、target URL、anchor、rel、状态。
2. 定时链接验证：Worker 定时检查 HTTP 状态、链接是否存在、`rel` 属性、`noindex`、`canonical`，写入 `link_checks` 历史并更新 `backlinks.link_status/indexability`。
3. 失败重试、重复任务保护、失联告警阈值（连续失败 N 次）与站内通知记录。
4. n8n WF-01 至 WF-06 工作流 JSON 导出、导入与配置说明（默认关闭，不自动执行外部提交）。
5. 自动化测试与验收文档。

生产部署仍按计划留到 Sprint 6，并在每一步操作前单独说明风险、获得确认。
