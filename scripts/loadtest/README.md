# 平台并发压测

`platform.k6.js` 提供三个独立场景：大厅/钱包只读查询、100 个打手同一轮抢单，以及 HTTP 发消息后验证另一账号收到真实 WebSocket `new_message` 推送。默认只启用 `read`，没有默认服务器地址。抢单和聊天只有同时设置 `ALLOW_WRITES=true`、`TARGET_ENV=test|staging` 才能运行；请使用隔离测试环境。

脚本未运行真实压测。`baseline.example.json` 的所有观测数值均为 `null`，只说明产物格式。默认 P95 < 1000ms、P99 < 2500ms 是可调的验收阈值，不代表平台已达到此性能。

## 准备

1. 在压测机准备 k6；本仓库没有安装新依赖。始终从仓库根目录执行，输出固定落在 `scripts/loadtest/results/`。
2. 在测试环境预建账号、完成登录，保存未过期的 access token 与真实 user ID。复制 `credentials.example.json` 为 `credentials.json` 后填写。文件已忽略，token 不进入报告。
3. `read` 账号必须有大厅访问资格（打手或管理员）；建议每个 VU 使用独立账号。钱包应预建。用户限流保持启用，逐步提高 VU 数量观察吞吐拐点。
4. `claim` 需要至少 100 个不同打手账号和不同 token；所有账号应满足该订单的等级、商品选择、接单时段、配额、保证金、黑名单和等待期要求。每轮新建一张已托管、有可用名额、`claimed_count=0`、`claim_status=OPEN` 的测试订单，等待接单窗口放行后设置 `CLAIM_ORDER_ID`。测试环境应关闭接单验证码；脚本不会绕过验证码或任何业务门禁，也不会自动充值。
5. `ws` 每个 VU 需要独立 sender/receiver 账号和双方已加入的会话，填入 `ws_pairs`。两端必须是不同用户、不同 token，账号和会话应仍具有当前访问资格。WebSocket 只接收推送，脚本通过真实 HTTP 接口发送文本，核对另一用户收到同一条文本和 sender ID。每轮结束后按测试环境策略清理消息和订单。

## Windows PowerShell 命令

以下示例在仓库根目录运行。`BASE_URL` 包含 `/api/v1`，请替换为测试环境地址。

```powershell
New-Item -ItemType Directory -Force scripts/loadtest/results | Out-Null
Copy-Item scripts/loadtest/credentials.example.json scripts/loadtest/credentials.json
# 编辑 credentials.json，填写测试环境预生成的 token、user ID 与会话 ID。
$env:TOKEN_FILE = (Resolve-Path scripts/loadtest/credentials.json).Path
$env:BASE_URL = 'http://127.0.0.1:8000/api/v1'
$env:SCENARIO = 'read'
$env:READ_VUS = '20'
$env:DURATION = '1m'
$env:RESULT_PREFIX = 'scripts/loadtest/results/read-20'
k6 run scripts/loadtest/platform.k6.js
```

按 20、50、100、200 等阶梯分别运行只读场景；提高 VU 前确认上一阶梯的错误率、P95/P99 与数据库连接预算。大厅每个账号约每 4 秒刷新一次，每页 25 条；钱包查询与大厅交替执行，避免把压测变成单账号限流测试。

```powershell
$env:SCENARIO = 'claim'
$env:ALLOW_WRITES = 'true'
$env:TARGET_ENV = 'staging'
$env:CLAIM_ORDER_ID = '123' # 每轮使用新的测试订单
$env:RESULT_PREFIX = 'scripts/loadtest/results/claim-123'
k6 run scripts/loadtest/platform.k6.js

$env:SCENARIO = 'ws'
$env:WS_VUS = '10'
$env:DURATION = '1m'
$env:RESULT_PREFIX = 'scripts/loadtest/results/ws-10'
k6 run scripts/loadtest/platform.k6.js

Remove-Item Env:ALLOW_WRITES, Env:TARGET_ENV
```

Linux 使用相同环境变量，例如 `BASE_URL=http://127.0.0.1:8000/api/v1 TOKEN_FILE="$PWD/scripts/loadtest/credentials.json" SCENARIO=read k6 run scripts/loadtest/platform.k6.js`。测试环境定期任务应先刷新登录 token、重建抢单订单/会话，再分别执行三个命令；请保留每次输出和同时间段的 MySQL/Redis/scheduler 指标，避免重复使用已抢满订单。

## 观测与验收

每次输出 `<RESULT_PREFIX>.baseline.json`（便于比较）与 `.k6.json`（完整 k6 指标、子指标和阈值结果）。终端同时打印实际 QPS、P95/P99、抢单成功/冲突/限流数量、WS 鉴权/投递成功率和投递延迟。没有样本的指标保留 `null`。

- HTTP 只读必须返回 200 且结构正确；抢单 200 为成功、409 为业务冲突、429 单独计为限流。400/401/403/5xx 都算非预期响应。预期 409/429 使用 k6 `responseCallback`，不会误算为网络故障。
- 抢单至少成功一次，并在全部 VU 结束后重新读取订单，验证 `0 < claimed_count <= max_claims`。最终状态失败会让阈值失败；需要结合后台订单名额/资金流水核对不能超卖、不能重复冻结。
- WS 必须升级成功、收到指定账号的 `auth_ok`、HTTP 返回消息持久化成功，并收到另一用户的准确文本推送。超时、认证失败、连接错误、错误事件均计失败，ping/pong 不计为聊天投递成功。
- 默认非预期 HTTP 比率 < 1%、check 成功率 > 99%；WS 鉴权与投递 > 99%、WS 错误数为 0。`MAX_P95_MS` / `MAX_P99_MS` 可调整延迟阈值。抢单限流比率要单独评估：快速 429 很多并不意味着可处理业务吞吐提高。
- 报告中的 HTTP QPS 包含准备与验收请求；在 `.k6.json` 的 `name=hall_refresh|wallet_query|claim_burst|chat_send` 子指标查看具体场景延迟。比较基线时同时记录版本、机器配置、数据量、worker/连接池、Redis 模式、负载阶梯和令牌有效期。

## 不联网的契约检查

```powershell
node --test scripts/loadtest/contracts.test.mjs
Get-Content -Raw scripts/loadtest/platform.k6.js | node --input-type=module --check
```

这些检查验证显式目标、写入开关、100 个独立打手、双账号聊天、输出路径和指标提取，不代表已执行 k6 或已取得真实并发基线。
