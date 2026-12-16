# 本地 CSV/RSS 发现源走查与后台体验完善报告

> 日期：2026-12-16  
> 范围：仅本地 Windows + Docker Desktop 环境；未触碰生产服务器、未改生产配置、未启用任何付费 API。

## 1. 本次目标

按用户确认的两项建议执行：

1. 在本地完成 CSV / RSS 发现源的全链路走查；
2. 模拟真实使用试用后台，收集并修复影响个人开发者日常使用的体验问题。

## 2. 本地 CSV / RSS 全链路走查

### 2.1 走查脚本

- 脚本：`scripts/local_csv_rss_walkthrough.py`（仅使用 Python 标准库，经 `http://127.0.0.1:8100` Web 代理调用 API）；
- 覆盖内容：
  - 空 CSV 负控（应被拒绝，不创建任务）；
  - 导入 `database/seeds/sample_candidates.csv`，并追加一条独立新 URL（验证规范化、同轮去重、非法协议/内网地址跳过、来源证据保留）；
  - 重复导入幂等性（不重复创建机会）；
  - RSS 缺少查询词负控（返回 `400 QUERY_REQUIRED`）；
  - 使用真实公开 RSS Feed（默认 `https://aws.amazon.com/blogs/training-and-certification/feed/`，也可用 `--rss-feed` 指定）验证抓取、关键词过滤、机会入库与来源追溯；
  - 审计日志包含 `discovery_run.create`。

### 2.2 实测结果（退出码 0，输出 `LOCAL_CSV_RSS_WALKTHROUGH_OK`）

| 检查项 | 结果 |
|---|---|
| 空 CSV 负控 | 400，未创建任务 |
| CSV 首次导入 | `found=7 new=1 duplicate=4 invalid=2 warnings=[]` |
| CSV 追加新 URL | 机会入库，`opportunity_type=resource_page`、`language=ja`；`source_url` 保留 utm，`normalized_url` 已去除跟踪参数 |
| CSV 重复导入 | `new=0 duplicate=5`，幂等 |
| RSS 无 query | 400 `QUERY_REQUIRED` |
| RSS 真实 Feed（AWS Training and Certification 官方博客） | `entries=10 matched=10 found=10 new=10 duplicate=0` |
| RSS 机会追溯 | 机会 `discovery_source=rss`、`discovery_query=certification`，来源证据含 `run_id` |
| 审计 | 存在 `discovery_run.create` 记录 |

说明：示例 CSV 中部分 URL 此前已被 seed 来源发现，因此走查对新行单独断言来源与字段；首次导入新增 1 条即追加的独立 URL。

### 2.3 外部 Feed 故障与重试验证

复跑过程中原默认 Feed `hnrss.org` 返回 HTTP 502（从宿主机与容器直接请求均确认是上游故障，不是本系统问题）：

- 发现任务按预期失败，run 的 `feeds[0].error_code=HTTP_ERROR`、错误信息为「目标站点返回 HTTP 502」，界面可展示失败原因，不会产生脏数据；
- Worker 按 `JOB_MAX_ATTEMPTS=3` 自动重试（jobs 表记录 `attempts=3`、`status=failed`），没有任务卡在 queued/running；
- 随后将走查脚本默认 Feed 切换为可稳定访问、主题相关的 AWS Training and Certification 官方博客 RSS，走查恢复通过（`LOCAL_CSV_RSS_WALKTHROUGH_OK`）；
- 已补充 `--rss-feed` 换源与 `--skip-rss` 离线跳过说明，并在 `docs/DISCOVERY_PROVIDER_GUIDE.md` 记录该行为。

## 3. 后台试用发现的问题与修复

### 3.1 主要问题

- 导航栏没有「关键词管理」入口，非技术用户无法在后台维护发现关键词；
- 没有「发现任务」页面，无法在界面上发起 seed / CSV / RSS 导入，也看不到任务执行结果、跳过原因与 RSS Feed 明细。

### 3.2 已交付的改进

| 页面/模块 | 改动 |
|---|---|
| 导航栏与概览快捷入口 | 新增「发现任务」「关键词」入口 |
| `/keywords` 关键词管理 | 关键词列表（搜索、启用状态筛选、分页）、新增、编辑、启用/停用、删除；字段含语言、国家、分类、运行频率、优先级、备注；支持从关键词直接跳到发现任务并自动带入条件 |
| `/discovery` 发现任务 | 种子 URL / CSV 导入 / RSS 订阅三种来源表单；CSV 文件选择（最大 2 MB）或粘贴；关键词联动；任务提交与校验；发现任务记录列表（来源/状态筛选、分页、自动轮询、发现/新增/重复/无效/截断统计、错误与 warnings、RSS Feed 明细） |
| 前端共用模块 | 新增 `discovery-form.ts` 表单解析/校验/请求体构建；补充类型与中文标签 |
| 测试 | 新增 `tests/discovery-form.test.ts`（4 条）、扩展 `tests/labels.test.ts`，前端 Vitest 共 15 条通过 |

## 4. 真浏览器验证（Chrome headless，经本地 8100 端口）

- 登录后访问 `/keywords`、`/discovery`：页面标题、表单、列表、发现任务入口均正常渲染，无 console error / 未捕获异常；
- RSS 页签切换正常；空 RSS 提交显示中文校验提示「请至少填写一个 RSS 地址（每行一个）」；
- 关键词 UI 全流程通过：新增 → 编辑备注 → 停用 → 删除（测试关键词已清理）；
- 发现任务 UI 全流程通过：CSV 粘贴提交 → Worker 自动执行 → 首条任务卡片自动刷新为「成功」，统计 `发现条目 1 / 新增机会 1 / 重复 0 / 无效 0`；
- 页面截图已人工检查，布局无重叠/遮挡。

## 5. 自动化检查

- 前端：`pnpm typecheck` 通过；`pnpm test` 15 passed；`pnpm build` 成功（新增 `/keywords`、`/discovery`，共 14 个路由）；
- 完整检查脚本 `scripts/check.ps1` 通过（退出码 0，输出「全部检查通过。」）：后端 pytest 134 passed、Worker unittest 16 OK、前端 Vitest 15 passed、typecheck 与 next build 成功；
- 本地 Docker 4 个容器（postgres/api/worker/web）保持 healthy；仅重建并重启本地 `backlinkpilot-web` 容器。

## 6. 本次变更文件清单

- 修改：`apps/web/src/lib/types.ts`、`apps/web/src/lib/labels.ts`、`apps/web/src/components/ProtectedNav.tsx`、`apps/web/src/app/(protected)/dashboard/page.tsx`、`apps/web/tests/labels.test.ts`、`README.md`
- 新增：`apps/web/src/lib/discovery-form.ts`、`apps/web/tests/discovery-form.test.ts`、`apps/web/src/app/(protected)/keywords/page.tsx`、`apps/web/src/app/(protected)/discovery/page.tsx`、`scripts/local_csv_rss_walkthrough.py`、本报告

## 7. 边界与限制

- 本次验证只在本地进行，未部署到生产；
- 本地走查使用测试管理员账号 `e2e-local@example.com`（仅本地库）；
- 搜索 API、AI 评估、n8n、邮件/飞书通知仍默认关闭，不产生费用；
- 生产部署（P1–P5）仍待用户确认后再执行。
