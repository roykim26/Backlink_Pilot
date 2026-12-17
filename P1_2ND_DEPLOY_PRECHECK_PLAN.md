# BacklinkPilot V1.0 部署前配置预检计划（P1-06 配套）

> 对应整改项：P1-06（生产部署脚本配置 fail-closed 校验）
> 基线：`main @ 69c0cae`
> 适用范围：`scripts/deploy-prod.sh` 的配置预检阶段与只读预检说明；本轮不执行真实部署（不运行构建、迁移、容器启动），不连接远程服务器。

## 一、目标

在执行任何 `docker build`、`docker compose pull/config` 之外的构建动作、数据库迁移、容器启动之前，对生产 `.env` 做 fail-closed 校验：任何不满足生产安全基线的配置都必须一次性汇总报错并非零退出，避免「告警后继续部署」导致生产以开发/弱配置运行。

## 二、必检项（全部为阻断级）

| 变量 | 生产要求 | 判定规则 | 不合格后果 |
|---|---|---|---|
| `APP_ENV` | `production` | 精确等于 `production` | 非生产环境跑生产脚本或缺失 |
| `COOKIE_SECURE` | `true` | 精确等于 `true`（大小写容差 `TRUE` 视为不合规或规范化后比较，按严格值判定） | Cookie 可被明文传输 |
| `BIND_ADDRESS` | `127.0.0.1` | 精确等于 `127.0.0.1` | API/Web 绑定公网暴露 |
| `AUTO_*`（全部已知自动开关） | `false` | 脚本内枚举所有 `AUTO_` 前缀变量（至少现有集合），任何未设置/非 `false` 视为不合格；新增自动开关也必须为 `false` | 未人工确认自动注册/自动发送等外部副作用 |
| `SEARCH_PROVIDER` | `none` | 精确等于 `none` | 未确认即触发付费搜索 |
| `AI_ENABLED` | `false` | 精确等于 `false` | 未确认即调用付费模型 |
| `DEEPSEEK_ENABLED` | `false` | 精确等于 `false` | 未确认即调用 DeepSeek |
| `BRAVE_SEARCH_ENABLED` | `false` | 精确等于 `false` | 未确认即调用 Brave |
| `N8N_ENABLED` | `false` | 精确等于 `false`；仅当显式传入 `--allow-n8n` 时允许为 `true`，且 `N8N_IMAGE` 必须是固定版本/摘要（不得 `:latest`） | 未确认启用 n8n 或使用浮动镜像 |
| `TRUSTED_PROXIES` | 必填且最小范围 | 非空；每个逗号分隔项必须为合法 IPv4/IPv6 地址或 CIDR；禁止 `0.0.0.0/0`、`::/0` 等全放通；建议/校验包含本链路 Web 容器地址/网段（无法静态确知容器 IP 时，至少强制非空、合法、非全放通，并在部署文档写明应等于 Web 在 `backlinkpilot_net` 的对端地址/网段） | 应用层无法正确解析客户端 IP 或信任所有来源 |

说明：`TRUSTED_PROXIES` 的「精确等于 Web 容器地址」在容器 IP 动态分配场景难以在脚本内静态验证，因此脚本层阻断空值、全放通、非法 CIDR；文档层（RUNBOOK/SECURITY）要求生产固定网络/静态 IP 或按实际网络填写最小网段，并在部署后验证。

## 三、执行顺序

1. 解析参数（`--confirm`、`--no-build`、`--skip-backup`、新增 `--precheck-only`、`--allow-n8n`）。
2. 加载 `.env`（可被 `ENV_FILE` 覆盖仅用于测试；默认仓库根 `.env`）。
3. 运行配置预检（纯 bash/awk，不调用 docker）：
   - 收集所有不合格项到错误列表；
   - 有任何错误：逐条打印 `PRECHECK_FAIL: ...`，最后打印汇总，`exit 1`；
   - 无错误：打印 `PRECHECK_OK`；若 `--precheck-only` 则 `exit 0`，否则继续原有部署流程。
4. 预检通过后才允许调用 `docker compose config -q`、端口检查、旧镜像标记、备份、构建/启动、迁移、健康检查。
5. 原有警告项（若仍保留）不得替代阻断项。

## 四、合法生产配置示例（仅示意，不含真实密钥）

```dotenv
APP_ENV=production
COOKIE_SECURE=true
BIND_ADDRESS=127.0.0.1
APP_BASE_URL=https://backlink.shikakucheck.com
AUTO_PUBLISH_ENABLED=false
AUTO_POSTING_ENABLED=false
AUTO_OUTREACH_ENABLED=false
SEARCH_PROVIDER=none
AI_ENABLED=false
DEEPSEEK_ENABLED=false
BRAVE_SEARCH_ENABLED=false
N8N_ENABLED=false
N8N_IMAGE=n8nio/n8n@sha256:<固定摘要>
TRUSTED_PROXIES=<Web 容器在 backlinkpilot_net 的地址或最小网段>
WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60
```

> `AUTO_*` 实际变量名以 `.env.example`/`config.py` 为准，脚本应以枚举/前缀规则覆盖现有全部自动开关，不得遗漏。

## 五、负控测试设计（fake docker）

- 测试目录放临时 `env` 文件与 fake `docker` 可执行文件（放在临时 `PATH` 最前），fake docker 把所有调用参数追加到日志文件并退出 0/预设码。
- 负控：对每个必检项构造一个非法 env，运行 `ENV_FILE=... bash scripts/deploy-prod.sh --confirm --no-build`，断言：
  - 退出码非 0；
  - 输出包含对应变量名/原因；
  - fake docker 日志不存在或为空（证明在任何 docker 构建/迁移/启动之前失败）。
- 正控：合法 env 运行 `ENV_FILE=... bash scripts/deploy-prod.sh --precheck-only`，退出码 0；再运行普通模式，fake docker 日志出现 `compose config` 等调用，且脚本不会触碰真实 docker（PATH 隔离）。
- 汇总负控：一次传多个非法项，断言错误输出包含全部问题。

## 六、边界与回滚

- 本轮只实现脚本预检与测试，不实际执行 `scripts/deploy-prod.sh --confirm`（除非仅 fake docker）。
- 不改动 `scripts/rollback.sh` 的语义（除非为保持兼容需要读取相同 env）。
- 已有部署流程（备份、镜像标记、迁移、健康检查）保持原行为；预检失败不产生任何副作用（不写日志文件以外的文件、不调用 docker）。
- RUNBOOK 部署关键项表与 4.2 节同步更新，写清预检失败时的处理方式（修正 `.env` 后重跑，不绕过检查）。
