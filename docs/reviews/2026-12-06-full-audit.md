# 全栈代码安全审查与三角色产品审计报告

- **审查仓库**：`vow132/Companion-Gaming-System`（`https://github.com/vow132/Companion-Gaming-System.git`）
- **审查基准提交**：`0cec9b1`（`Fix role workflow edge cases and versioned staging cleanup`，本地与 GitHub 远端 `HEAD` 一致）
- **审查日期**：2026-12-06
- **审查范围**：`backend/app/`（API 路由、鉴权、订单/资金/营销/售后/聊天/备份/AI/上传）、`frontend/src/`（路由守卫、Store、老板端、打手端、管理端）、以及 `frontend/nginx.conf`、`backend/Dockerfile`、`frontend/Dockerfile`、`scripts/`

---

## 一、已验证的资金与业务逻辑 Bug

### 1. 资金与账务高危缺陷

1. **优惠券订单走「全额售后」时，打手净赚平台补贴（存在刷券套现漏洞）**
   - **位置**：`backend/app/services/after_sale_service.py`（`after_sale_limits` L436–L464；`_platform_fee_share` / `settle_approved_funds` L884–L999）
   - **问题原因**：`after_sale_limits()` 将售后申请上限卡在老板实付本金（例如 ¥100 订单使用 ¥20 平台补贴券，老板实付 ¥80，售后上限为 ¥80），但 `_platform_fee_share()` 仍按订单原服务费率（如 10%）分摊给平台承担 `80 × 10% = ¥8`，打手实际只需退回 `¥72`。
   - **风险影响**：打手结单实收 ¥90，全额售后退 ¥72 后仍净赚 **¥18**；老板拿回全额 ¥80，**平台净亏 ¥18**。由于打手可调用「同意退款」一键自动结案（无需管理员审阅），配合新人券/满减券即可无风险将平台补贴洗成可提现现金。

2. **管理员「部分打款」结单时，差额被全部记为平台服务费而非退回老板**
   - **位置**：`backend/app/services/orders/settlement.py`（`_settle_booster_funds` L296–L319）
   - **问题原因**：管理员审核或干预传入自定义 `payout_amount`（例如老板托管 ¥100，管理员裁定只给打手打款 ¥40）时，`fee = price - payout`（¥60）直接走 `settle_service_fee()` 结转并计入 `platform_income`（按 60% 费率记账），**剩余 ¥60 不会退还给老板**。
   - **连锁错账**：若老板后续再对这笔订单发起售后，`after_sale_service.py:920` 以 `fee_withheld = max(price - ORDER_INCOME, 0)` 倒推平台已收服务费，会把非服务费差额一并算作平台承担份额。

3. **邀请返利缺少最低实付门槛与反作弊风控**
   - **位置**：`backend/app/services/marketing_service.py`（`on_user_registered` / `on_order_completed` L165–L216）
   - **问题原因**：`on_order_completed()` 仅校验 `paid_by_publisher > 0` 即向邀请人发放返利券，无最低订单实付金额门槛，无同设备/IP/关联账号风控，且被邀请人首单后续全额售后退款也不会追回返利券。

4. **个人服务卡直锁下单跳过保证金校验且接口漏签图片 URL**
   - **位置**：`backend/app/services/orders/creation.py`（`create_service_order` L387–L569）、`backend/app/api/endpoints/services.py`（`list_services` / `order_from_service` / `get_service` L132–L270）
   - **问题原因**：从个人服务卡下单直接创建 `LOCKED` 订单锁定打手名额且不可拒单，跳过保证金档位限制；同时 `services.py` 各返回接口均未调用 `sign_urls_in_payload()`，COS 模式下服务卡封面图无法正确签名。

5. **自定义指定单未校验打手「休息中」状态**
   - **位置**：`backend/app/services/orders/creation.py`（L221–L263）
   - **问题原因**：平台商品下单会拒绝 `work_status == "RESTING"` 的打手，但自定义订单指定打手时未校验 `work_status`，处于休息中的打手仍会被直接派单。

6. **老板（`USER`）可误向「打手保证金」转入资金并被锁定冷却期**
   - **位置**：`backend/app/api/endpoints/deposit.py`（`_reject_admin` L18–L98）、`frontend/src/router/index.js`（L246–L250）、`frontend/src/views/ProfileView.vue`（L168–L175）
   - **问题原因**：后端仅拦截 `ADMIN` 未拦截 `USER`，前端 `/deposit` 缺少 `boosterOnly` 守卫且个人中心对全员展示「保证金权益」入口。老板无法接单，但可以把可用余额转入保证金并触发 7 天冷却期锁死。

### 2. 已验证的前后端功能 Bug

1. **首页公告条永远不显示后台发布的公告**
   - **位置**：`frontend/src/views/boss/BossHomeView.vue`（L34）、`backend/app/models/site_setting.py`（L17–L169）
   - **原因**：`BossHomeView.vue` 读取 `siteStore.settings.announcement`，但 `SiteSetting` 模型中并不存在 `announcement` 字段；真正的公告系统位于 `/api/v1/announcements`，首页从未请求该接口，导致公告条永久显示默认兜底文案 `'下单资金由平台托管，验收后结算'`。

2. **附件与二维码上传接口返回未签名的私有路径**
   - **位置**：`backend/app/api/endpoints/orders.py`（`upload_order_attachment` L931–L962、`upload_deliver_attachment` L988–L1032）、`backend/app/api/endpoints/wallet.py`（`upload_withdrawal_qrcode` L84–L126）
   - **原因**：`orders/`、`deliveries/`、`withdrawals/` 均属于受保护私有前缀（`backend/app/services/media_access.py:13-16`），但上传接口直接返回裸 `/uploads/...` 路径而未经过 `sign_urls_in_payload()`，上传后立即预览会 404。

3. **前端接口错误对象解包不匹配**
   - **位置**：`frontend/src/views/boss/BossRankView.vue`（L59）、`frontend/src/api/boss.js`（L15），对比 `frontend/src/utils/api.js`（L250–L257）
   - **原因**：`api.js` 拦截器抛出的错误对象结构为 `{ status, message, errors, retryAfter, original }`，没有 `.response`。`BossRankView.vue:59` 判断 `error?.response?.status === 401` 恒为 `false`，401 时无法展示登录引导；`boss.js:15` 的 `error?.response?.data?.detail` 同样无效（仅靠回退到 `error.message` 生效）。

4. **达人列表 `?product=` 隐藏筛选无法清除且搜索不同步 URL**
   - **位置**：`frontend/src/views/boss/BossBoostersView.vue`（L68, L85–L96, L118）
   - **原因**：从商品详情页进入 `/boosters?product=<id>` 后，页面未渲染当前商品筛选标签，切换分类也不会清除 `product` 参数；搜索框提交时未将 `q` 同步至 `route.query`。

5. **管理员角色错位渲染**
   - **位置**：`frontend/src/views/boss/BossHomeView.vue`（L42–L44）、`frontend/src/views/boss/BossMeView.vue`（L30–L32）、`frontend/src/router/index.js`（L87–L91, L342–L351）、`frontend/src/views/boss/BoosterDeskView.vue`（L100）
   - **原因**：首页与「我的」页仅判断 `authStore.isBooster`，导致 `ADMIN` 看到「申请入驻」；同时 `/booster-desk` 路由守卫放行 `ADMIN`，点「预览主页」会跳去 404 的 `/boosters/{adminId}` 并调用仅限 `BOOSTER` 的接口报 403。

6. **其他已验证前端缺陷**
   - **服务卡硬编码“每小时”**：`frontend/src/views/ServiceListView.vue:339`、`frontend/src/views/GameZoneView.vue:334`、`frontend/src/views/SearchResultView.vue:338` 未区分 `price_unit === 'ORDER'`。
   - **打手被前端拦截不能买其他打手的服务卡**：`frontend/src/views/ServiceDetailView.vue:55` 禁止 `isBooster` 下单，与后端和 `BossBoosterView.vue:187` 逻辑矛盾。
   - **全局免打扰开关有逻辑无 UI**：`frontend/src/views/SettingsView.vue:37, 74, 92` 读写了 `global_dnd`，模板中缺少对应开关；且 `clearAllLocalData()` 调用 `localStorage.clear()`（L132–L146），会误删主题设置与跨标签登录提示位。
   - **钱包请求失败静默显示 `¥0`**：`frontend/src/views/boss/BossMeView.vue:56, 98` 吞掉接口异常显示 `¥0`，缺少错误提示与重试。
   - **商品页移动端「客服」按钮未建会话**：`frontend/src/views/boss/BossProductView.vue:174-176` 仅跳转到空消息中心，未调用 `startAdminConversation()`；桌面端缺少客服入口。
   - **入驻页内存泄漏与异常吞没**：`frontend/src/views/boss/BossApplyView.vue:31-36, 57-63` 的 `URL.createObjectURL` 未释放，且 `onMounted` 无 `catch`。
   - **页面标题被覆盖 & 后台切 Tab 串参**：`frontend/src/App.vue:239-243` 会把路由设置的 `页面名 - 站名` 覆盖为裸站名；`frontend/src/views/AdminView.vue:85` 切换模块时展开 `...route.query` 会把旧模块参数带入新模块。

---

## 二、安全不到位的问题清单

### 高危（High）

| 编号 | 问题 | 精确位置 | 风险与修复建议 |
|---|---|---|---|
| **S-H1** | **私聊建联绕过权限与黑名单 + 用户 ID 枚举** | `backend/app/services/chat_service.py:64-165`<br>`backend/app/api/endpoints/chat.py:552-575` | `order_id: null` 创建 `PRIVATE` 会话时跳过一切订单资格与黑名单校验。任意登录用户可遍历 `target_user_id` 枚举全站活跃账号并向已拉黑自己的用户强发私信。<br>**修复**：`PRIVATE` 会话仅允许联系活跃管理员，或要求存在非拉黑历史订单/未拉黑关系。 |
| **S-H2** | **邮箱验证码并发撞码（TOCTOU）与发信频控竞态** | `backend/app/services/email_code_service.py:91-153, 230-254`<br>`backend/app/api/endpoints/auth.py:237-242, 386-400` | `verify()` 先比对哈希失败后才调 `_reserve_attempt()`，并发请求可在扣满 5 次前并行撞 6 位验证码；`issue()` 的 60 秒间隔与 10 封/小时上限无行锁/分布式锁，并发可绕过发信限制。<br>**修复**：先原子预占 attempt 再校验 `code_hash`；发码按 `(email, purpose)` 加锁。 |
| **S-H3** | **多处高成本接口缺少频控（聊天刷库/传图、AI 解析、WS 握手）** | `backend/app/api/endpoints/chat.py:315-355, 699-768, 859-896`<br>`backend/app/api/endpoints/orders.py:463-510`<br>`backend/app/api/endpoints/wallet.py:91-126` | `POST /orders/analyze` 无限流且不校验发单权限，可被刷光 DeepSeek API 额度；聊天发消息、传 10MB 图、搜索消息、邀请管理员、上传提现二维码均无限流；`/chat/ws` 未认证即 `accept()` 并挂起 5 秒，无 IP 限流。<br>**修复**：补齐 `enforce_user_limit` / IP 限流及未认证 WS 握手并发上限。 |
| **S-H4** | **名额取消/改派后仍保留订单聊天、私有附件及老板联系方式访问权** | `backend/app/services/chat_service.py:924-939, 1009-1010`<br>`backend/app/services/url_signing.py:514-563`<br>`backend/app/api/endpoints/orders.py:384-388` | 均未过滤 `OrderClaim.status != ClaimLifecycleStatus.CANCELLED`。退单或被移出的打手仍可查看 `boss_contact`、重签并读取订单私有附件及交付截图，甚至新建该单会话。<br>**修复**：排除 `CANCELLED` 名额（仅在该名额存在进行中的售后或争议时保留必要访问）。 |
| **S-H5** | **单一超级管理员无 RBAC 分权 + 审计日志缺关键上下文** | `backend/app/api/deps.py:144-149, 256`<br>`backend/app/api/endpoints/admin_users.py:240-488`<br>`backend/app/api/endpoints/admin.py:566-634` | 仅有单一 `ADMIN` 角色，客服/派单员与财务、运维共享下载全库备份、改支付/COS/SMTP 密钥、调账、提权他人为 `ADMIN` 的全部权限；`AdminAuditLog` 仅记 `method/path`，未记 IP、目标 ID、变更前后值及原因。<br>**修复**：拆分 `SUPER_ADMIN` / `FINANCE` / `OPERATOR` 角色并完善结构化审计日志。 |

### 中危（Medium）

1. **WebSocket 会话失效与过期未断开**（`backend/app/services/user_session_service.py:192-203`、`backend/app/api/endpoints/chat.py:380-485`、`backend/app/services/user_service.py:526-563`）：同 `device_id` 重登覆盖 `sid` 时未将旧 `sid` 加入 `revoked_sids` 关闭旧连接；WS 建连后不再校验会话 `expires_at`，24h 临时会话靠心跳可一直在线。
2. **登录按邮箱限流可致针对性账号锁死**（`backend/app/api/endpoints/auth.py:334-339`）：对已知管理员或用户邮箱每 15 分钟发送 30 次错误密码即可导致目标账号被拒绝登录 15 分钟。
3. **Web Push 订阅无上限放大 DoS**（`backend/app/api/endpoints/push.py:29-50`、`backend/app/services/web_push.py:61-78`）：单用户可注册海量推送端点，触发通知时后端串行 10s 超时逐个外发，耗尽线程池。
4. **`avatar_url` 无协议/域名校验 + 更新用户名漏空白校验**（`backend/app/schemas/user.py:164-190`）：允许写入任意外部 URL（借头像探测访客和管理员真实 IP）及纯空格昵称。
5. **提现回执导入先全量读内存再判大小**（`backend/app/api/endpoints/admin_withdrawal_payout.py:207-209`）：`await file.read()` 未限制读取字节数，大文件会先打满内存。
6. **COS 私有图 7 天签名不可撤回 + 小图保留 EXIF + `/uploads` 缺 `nosniff`**（`backend/app/services/url_signing.py:48`、`backend/app/services/file_service.py:74-79`、`backend/app/middleware_uploads.py:75-89`）：撤回聊天图、封禁账号后 COS 预签名链接仍有效长达 7 天；`<=2MB` 图片原样透传保留 GPS/设备 EXIF。
7. **公告 `<style>` 允许全屏覆盖（UI Redressing）与外链 CSS `url()`**（`backend/app/services/html_sanitizer.py:120-229`、`frontend/src/utils/safeHtml.js:9-15`）：未禁止 `position: fixed; z-index: 999999` 和外部 `url(...)`，也未严格清洗 `@media` 头部。
8. **备份一次性下载令牌放 URL Query 且未绑定 `sid`/`token_version`**（`backend/app/api/endpoints/admin_backup.py:278-343`）：URL Query 中的 JWT 易落入代理日志，且管理员登出/改密后 60 秒内链接仍有效。
9. **AI 需求分析 Prompt 注入绕过风控与连接泄漏**（`backend/app/services/ai_service.py:23-143, 338-350`）：仅依赖 LLM 返回 `is_risky` 判断违禁词易被提示词注入绕过；每次请求新建 `AsyncOpenAI` 未关闭且未设超时（默认 600s）。
10. **`cos_cdn_domain` 缺主机名校验（开放重定向）与明文 SMTP 未限内网**（`backend/app/services/storage_service.py:199-207`、`backend/app/services/mail_service.py:106-114`）。

### 低危与运维加固（Low）

- **提现打款 `.xls` 导出未防公式注入**：`backend/app/services/withdrawal_payout_service.py:578-585` 未拦截/转义 `= + - @` 开头字段。
- **管理端部分搜索未转义 `LIKE` 通配符**：`backend/app/api/endpoints/admin_users.py:115-116`、`backend/app/api/endpoints/admin_deposit.py:218-227`。
- **内存限流与验证码字典无容量上限**：`backend/app/services/rate_limit_service.py:46`、`backend/app/services/captcha_service.py:45-61`。
- **Nginx 代理头遗漏**：`frontend/nginx.conf:96-113` 中 `/api/v1/chat/ws` 漏传 `X-Forwarded-For` / `X-Forwarded-Proto`，`/api/v1/admin/backup/download` 漏传客户端 IP 头。
- **部署脚本明文留存敏感备份 & `/metrics` 无鉴权**：`scripts/deploy-production.sh:216-245` 每次部署留存明文 `.env` 与未加密 SQL 备份且无清理；`backend/app/main.py:631-637` 的 `/metrics` 仅靠 Nginx 不转发隔离。
- **缺少自助找回密码**：`backend/app/api/endpoints/auth.py` 已有完整邮箱验证码能力，但无「忘记密码 / 邮箱重置密码」接口。

---

## 三、三角色视角审计（加什么 / 改什么 / 删什么）

### 角色一：老板（`USER`）

- **需要加什么（Add）**
  1. 自助「忘记密码 / 邮箱重置密码」流程。
  2. `BossShell.vue:50-53` 桌面端顶栏补齐「消息」入口与未读红点。
  3. `BossMeView.vue:28-40` 补齐**个人资料/改密码**、**我的售后**、**黑名单管理**、**发单权限状态**入口，订单数字卡补齐「售后中」计数。
  4. `BossProductView.vue` 桌面+手机端补齐真实的「联系客服」按钮（调用 `startAdminConversation()`）。
  5. 转化与复购功能：商品详情前置展示可领/可用优惠券、收藏/关注达人、订单列表搜索与卡片快捷操作（确认完成 / 去评价 / 再来一单）。
  6. 合规与设置补全：`BossShell.vue:135-143` 渲染 `siteFooterHtml`（ICP 备案号）；`SettingsView.vue` 补出 `global_dnd` 开关 UI；订单完成后自动脱敏/清理历史游戏密码。
- **需要改什么（Modify）**
  1. 修复首页公告条（`BossHomeView.vue:34`）改为拉取 `/api/v1/announcements`。
  2. 为 `/games/:id`、`/chat/:id`、`/blacklist`、`/my-order-analytics` 补齐 `meta.bossShell`，并修复 `ChatDetailView.vue:30-35` 高度计算。
  3. 将旧版 `BoosterProfileView.vue` 独有的**信誉分、完成率、平均响应时长、争议次数**合并到新版 `BossBoosterView.vue`。
  4. 修复 `BossMeView.vue` 钱包失败展示 `—` + 重试、点充值直开充值弹层、`BossBoostersView.vue` 展示并允许清除 `?product=` 筛选、`WalletView.vue` 对老板跳过打手专属查询。
- **需要删什么（Delete / 合并）**
  1. 后端与前端彻底禁止老板访问和转入「打手保证金」（`deposit.py`、`router/index.js:246-250`、`ProfileView.vue:168-175`）。
  2. 停止对老板跑 `App.vue:58` 的 2 秒高频 `/notifications` 轮询（仅保留给 `BOOSTER`）。
  3. 合并/下线重复页面：`/profile` 并入 `/me` + `/settings`；`/booster/:id` 重定向至 `/boosters/:id`；`/games` 与 `/games/:id` 并入 `/category`；删除死视图 `ChatListView.vue`、`NotificationListView.vue` 及废弃的 `AnimatedCharacters.vue`。

### 角色二：打手（`BOOSTER`）

- **需要加什么（Add）**
  1. `BoosterDeskView.vue` 补齐**头像上传**与完整的**个人服务卡管理**（含 `price_unit` 按单/按小时、封面上传、上下架），并建议增加语音介绍、擅长英雄/段位标签与常驻时段。
  2. `OrderHallView.vue` 顶部增加**一键切换接单状态（可接单/忙碌/休息）**与**今日接单配额 / 同时在途配额进度条**。
  3. `BossMeView.vue` 为打手补齐**我的接单 (`/orders?tab=claims`)、我的个人服务卡、我的保证金 (`/deposit`)、分成与收益月报 (`/wallet`)**直达入口。
  4. `BoosterDeskView.vue` 可接平台商品列表增加**分类筛选与关键词搜索**，替换当前的串行全量翻页加载。
  5. 增加**打手拒接/屏蔽恶意老板指定单**能力。
- **需要改什么（Modify）**
  1. 个人服务卡下单（`creation.py:519`）由「直接 `LOCKED` 强锁打手」改为「待接单确认或超时自动退单」，防止恶意低价单锁死打手配额。
  2. 修复自定义指定单未校验打手 `RESTING` 状态的问题；修复 `BoosterDeskView.vue:40` 切换状态时顺带提交未保存简介的问题。
  3. 允许打手购买其他打手的服务卡（`ServiceDetailView.vue:55`），并修复 3 处硬编码的「每小时」文案。
  4. 推进二期统一工作台架构，将 `OrderDetail.vue`（137KB）、`WalletView.vue`（55KB）、`OrderHallView.vue`（48KB）、`OrderList.vue`（41KB）拆分为子组件。
- **需要删什么（Delete / 合并）**
  1. 合并 `/orders` 与 `/me/orders` 两套订单列表为统一的「订单中心」（按角色展示「我的接单」/「我下的单」Tab）。
  2. 下线独立的旧 `/services` 公开服务广场，将管理收进 `/booster-desk`、展示收进 `/boosters` 与达人主页。
  3. 删除重复的 `/booster/:id`（`BoosterProfileView.vue`）。

### 角色三：管理员（`ADMIN`）

- **需要加什么（Add）**
  1. **后台 RBAC 分权体系**（超级管理员 / 财务 / 运营客服），并针对提权、调账、下载备份等高危动作增加二次验证。
  2. **个人服务卡（`booster_services`）、公开评价、达人简介/头像的后台巡检与下架/隐藏能力**。
  3. **后台菜单实时待办红点**：在入驻审核、发单申请、售后管理、提现处理、待审核派单上直接展示待处理数。
  4. **完整结构化操作审计日志**与**营销反作弊门槛配置**（最低实付门槛、同源刷单预警）。
- **需要改什么（Modify）**
  1. 拆分并异步懒加载 `AdminView.vue`（110KB / 2,505 行）：抽离内联的 5 大模块，将 25+ 同步 `import` 改为 `defineAsyncComponent()`；修复第 85 行切 Tab 时 `...route.query` 串参问题。
  2. 修复管理员部分打款的资金分账语义（`settlement.py:296-319`），区分「平台服务费」与「退还老板的剩余本金」。
  3. 消除管理员在老板端/打手端的角色错位（隐藏「申请入驻」、禁止进入 `/booster-desk` 和 `/deposit`、关闭 2 秒通知轮询）。
  4. 收紧公告 HTML/CSS 安全策略（禁掉 `position: fixed`/`z-index`/外部 `url()`），并在系统管理中明确暴露数据库备份管理入口。
- **需要删什么（Delete / 合并）**
  1. 将 `adminModules.js` 中 26 个扁平一级菜单精简合并为 ~12–14 个带二级 Tab 的聚合模块（合并保证金管理与流水、提现与打款批次/规则/分类、支付与服务费、站点/音频/邮件/存储）。
  2. 清理 `adminModules.js:7-51` 中无效的 `adminOnly` 死代码（或替换为细粒度权限标识）。
  3. 压缩优化 `frontend/src/assets/images/games/` 中 1–3MB 的未压缩图片为 WebP。

---

## 四、建议修复优先级

- **P0（上线/运营前必改）**：
  1. 修复优惠券订单全额售后导致平台多赔、以及管理员部分打款吞掉老板退款的两处账务漏洞；
  2. 修复私聊 `PRIVATE` 绕过权限/黑名单、邮箱验证码 TOCTOU 并发撞码、以及取消名额后仍可访问 `boss_contact`/私密附件的权限漏洞；
  3. 给 `/orders/analyze`、聊天发消息/传图、二维码上传、WS 握手补齐限流，并禁止老板转入保证金；
  4. 修复首页公告条不生效、上传附件返回未签名 URL、`BossRankView`/客服按钮/管理员错位入口等高频可用性 Bug。
- **P1（核心运营与体验提升）**：
  1. 落地后台 RBAC 分权（超管/财务/运营）+ 完整结构化审计日志 + 评价/个人服务卡审核；
  2. 增加自助找回密码、打手头像与个人服务卡管理整合、桌面端消息入口、老板端「我的」账户/改密/售后直达；
  3. 补齐优惠券/邀请返利反刷门槛与服务卡接单确认机制。
- **P2（架构收敛与性能）**：
  1. 合并清理重复旧页面（`/orders` vs `/me/orders`、`/booster/:id` vs `/boosters/:id`、`/profile` vs `/me`、死视图文件）；
  2. 拆分 `AdminView.vue` / `OrderDetail.vue` / `WalletView.vue` 巨型组件并启用异步懒加载，精简后台 26 个菜单；
  3. 缩短敏感私有图 COS 签名有效期、清除上传图 EXIF、加密本地部署前备份 `.env`。
