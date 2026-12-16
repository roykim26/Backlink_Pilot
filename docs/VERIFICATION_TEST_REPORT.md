# Sprint 5 外链验证测试报告

> 日期：2026-12-15

## 1. 测试范围

- 外链台账登记/查询/筛选/分页与权限（登录、CSRF、角色）。
- 链接验证状态机与属性提取：`active` / `redirected` / `missing`（连续缺失阈值）/ `uncertain` / `inaccessible`。
- `link_checks` 只追加触发器与 `ix_backlinks_referring_page_url` 索引。
- 工作流 WF-01 ~ WF-06 的幂等、筛选与通知写入。
- 内部端点 `X-Internal-Token` 鉴权；Worker `check_link` 与调度器。
- 运营概览真实聚合、通知列表筛选、n8n JSON 结构/无明文密钥检查。

## 2. 自动化测试结果

### 2.1 后端（128 passed）

```text
cd apps\api
.\.venv\Scripts\python.exe -m pytest -q
# 128 passed, 1 warning (StarletteDeprecationWarning: httpx with starlette.testclient)
```

Sprint 5 新增用例：

- `tests/test_sprint5_verification.py`（8）：页面含目标链接且无 rel → `active`；`rel=nofollow sponsored` 与 `X-Robots-Tag: noindex` 属性提取；404/410 → `inaccessible`；403/429/超时/验证码 → `uncertain`；目标链接缺失连续次数达阈值才 `missing`，未达阈值 `uncertain`；目标跳转 → `redirected`；robots 不允许 → `uncertain` 且保留 `robots_allowed=false`；历史检查分页数量与顺序。
- `tests/test_sprint5_api.py`（11）：登记/列表/审计、重复 409、404/400 错误码、未登录 401、check 入队幂等、历史分页、通知接口、dashboard 聚合、内部鉴权 401、WF-01 幂等、WF-02 入队筛选、WF-03 站内通知幂等、WF-04 跟进提醒、WF-05 到期入队与去重、WF-06 周报与通知幂等、迁移索引与 append-only 触发器、6 个 n8n JSON 结构与无明文密钥、内部端点覆盖。

### 2.2 Worker（16 tests OK）

```text
cd workers\backlink_worker
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
# Ran 16 tests in ... OK
```

新增：`check_link` 类型、调度间隔校验（默认 3600 / 0 禁用 / 越界与非数字报 `ConfigError`）、内部验证调用（URL、令牌头、超时、业务错误/500/404 的重试判定）、工作流调用、`run_loop` 首次调度与异常隔离、`interval=0` 禁用。

### 2.3 前端（10 tests passed + typecheck + build）

```text
cd apps\web
pnpm typecheck   # 通过
pnpm test        # 2 files / 10 tests passed
pnpm build       # 成功，包含 /backlinks、/notifications 路由
```

## 3. 静态与配置验证

- `docker compose config -q` 通过；`docker compose --profile n8n config -q` 通过（默认 4 服务，n8n 仅 profile 启用）。
- n8n 6 个 JSON 均通过结构校验：`name/nodes/connections/settings/active=false`，节点引用有效，无硬编码令牌或密钥。

## 4. 视觉/人工验证建议

- 登录后台后访问 `/backlinks`：登记一条测试外链 → 点击验证 → 查看历史；访问 `/notifications` 与 `/dashboard` 查看统计卡片与快捷入口。
- 若需启用 n8n：按 `docs/N8N_WORKFLOW_GUIDE.md` 在本地或生产（需另行确认）执行 `scripts/init-n8n-db.*` 后启动，属于外部服务启用步骤，本次验证未执行。
