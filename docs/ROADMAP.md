# 老板端 + 前端重构 · 路线图与交接文档

> 这份文件既是大纲，也是交接文档。任何接手的 agent 先完整读完本文件，再按「七、实施清单」领任务。
> **每完成一项必须更新本文件**：勾选清单，并在文末「进度日志」追加记录（规则见「〇、给执行 agent 的说明」）。

---

## 〇、给执行 agent 的说明

### 项目一句话
游戏代练 / 陪玩接单平台。原来只有**管理端**和**打手端**（发单者把订单发进大厅，打手抢单）。这次要加入**老板点单端**：老板浏览商品和达人、下单付款、确认完成。同时把前端重构成高质感的新设计。

### 技术栈
- 后端：FastAPI + SQLAlchemy 2（async）+ aiomysql + Alembic，Python 3.12，代码在 `backend/app/`
- 前端：Vue 3 + Vite + Pinia + Vue Router + Tailwind CSS 3，代码在 `frontend/src/`
- 数据库：MySQL 8（测试也跑在 MySQL 上，不是 SQLite）

### 本地运行（Windows，本机已配好）
- 独立 MySQL：端口 `3307`，数据目录 `D:\study\game-boosting-platform-main\mysql-dev\`，root 无密码；应用账号 `boosting_user` / `boost_dev_123`（有全库权限，测试可以自建 `game_boosting_test` 库）
  - 启动：`"D:/java/MySQL/bin/mysqld.exe" --defaults-file="D:/study/game-boosting-platform-main/mysql-dev/my.ini" --console`
- 后端：虚拟环境 `backend/.venv`（Python 3.12），配置文件 `backend/.env`（已在 `.gitignore`）
  - 迁移：在 `backend` 目录运行 `.venv/Scripts/alembic.exe upgrade head`
  - 启动：在 `backend` 目录运行 `.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
  - 测试：在 `backend` 目录运行 `.venv/Scripts/python.exe -m pytest tests/ -q`（conftest 会自动建 `game_boosting_test` 库）
  - 测试依赖还没装：先运行 `.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`
- 前端：在 `frontend` 目录运行 `npm run dev`（http://localhost:3000，`/api` 代理到 8000）；测试用 `npm test`，构建用 `npm run build`
- 本地管理员：`admin@gameboost.com` / `Admin@123456`
- 接口文档：http://localhost:8000/api/v1/docs
- CI（`.github/workflows/`）跑的是：`alembic upgrade head` → `pytest tests/` → `npm ci && npm run build && npm test`。交付前这几步都要能通过。

### 代码约定
- 注释和面向用户的文案用中文。代码里大量注释写了「为什么」，改动时保持这个风格，不要删掉已有的业务说明注释。
- **Alembic 迁移**：文件名 `NNN_slug.py`，`revision` 字符串等于文件名去掉 `.py`（例如 `080_database_backup`）。当前最新是 `080_database_backup`，新迁移从 `081_` 开始，`down_revision` 指向上一个。
- 接口路由在 `backend/app/api/endpoints/`，在 `backend/app/api/router.py` 注册；业务逻辑放 `backend/app/services/`；请求响应模型放 `backend/app/schemas/`；ORM 模型放 `backend/app/models/`，并在 `models/__init__.py` 导出。
- 鉴权依赖在 `backend/app/api/deps.py`：`CurrentUser`、`DatabaseSession`、`require_role(...)`、`get_current_admin`。
- 前端请求统一走 `frontend/src/utils/api.js`；状态放 `frontend/src/stores/`；路由和守卫在 `frontend/src/router/index.js`。
- 金额一律用 `Decimal` / `Numeric(10,2)`，不要用 float。
- 不改无关代码，不做顺手重构。

### 关键代码位置（角色逻辑现在散落在这些地方）
| 位置 | 现状 | 要改成 |
|---|---|---|
| `backend/app/models/user.py` → `User.display_role` | `USER` 一律显示成 `BOOSTER` | 原样返回真实角色 |
| `backend/app/schemas/user.py` → `serialize_role` / `serialize_display_role` | 序列化时把非管理员都变成 `BOOSTER` | 原样输出 |
| `backend/app/services/order_service.py` → `accept_order`（约 1476 行） | 只拦管理员，任何非管理员都能接单 | 只允许 `BOOSTER` |
| `backend/app/services/order_service.py` → `create_service_order`（约 527 行） | 只有管理员能从服务卡下单 | 老板和打手都能下单（不能下自己的） |
| `backend/app/api/notification_utils.py`（约 148 行） | 新单通知发给所有非管理员 | 只发给 `BOOSTER` |
| `backend/app/api/endpoints/order_hall.py` | 大厅对所有登录用户可见 | 只对 `BOOSTER`（和管理员）可见 |
| `backend/app/services/designation_service.py` | 指定打手候选包含普通用户 | 只包含 `BOOSTER` |
| `backend/app/services/user_service.py` → `review_booster_application`（约 604 行） | 审核通过改成 `BOOSTER`，已有逻辑 | 保留，补前端 |
| `backend/app/api/endpoints/users.py` → `/users/booster-application` | 申请入驻接口已存在 | 保留，补前端 |
| `frontend/src/stores/auth.js`（约 70 行） | `isBooster = role !== 'ADMIN'` | `role === 'BOOSTER'`，新增 `isBoss` |
| 用到 `isBooster` 的前端文件 | `AfterSaleStatusModal.vue`、`utils/order.js`、`OrderDetail.vue`、`ServiceDetailView.vue`、`ServiceListView.vue`，以及 `views/__tests__/` 下 3 个测试 | 逐个检查语义 |

> 已知影响：大量后端测试默认「注册用户就能接单」，角色修正后要在测试里把接单方设为 `BOOSTER`。改测试时只调整角色前置条件，不要削弱断言。

### 进度记录规则
1. 开工前，在清单对应项后面标注 `（进行中：<agent 名或日期>）`，避免多人重复做。
2. 完成后把 `[ ]` 改成 `[x]`，去掉「进行中」标注。
3. 在文末「进度日志」按日期追加一条，写清：
   - 完成了哪几项（写清单编号）
   - 改了 / 新增了哪些文件
   - 新增的接口、表、迁移编号
   - 怎么验证的（跑了哪些测试、结果如何，或截图检查了什么）
   - 遗留问题和需要下一位注意的地方
4. 做法和本文件不一致时（比如发现某个方案行不通），先在「进度日志」写明原因，再改正文对应章节，不要静默偏离。
5. 不要擅自修改「已确认的决策」。「暂定项」如果用户给了新答复，更新表格并在日志里注明。

---

## 已确认的决策（2026-11-29）

| 问题 | 决定 |
|---|---|
| 商品由谁上架 | **两种都要**：平台统一商品为主（管理员上架商品和规格，打手勾选可接），同时允许打手发个人服务卡 |
| 原「发单权限 + 自定义发单进大厅」 | **保留**：老板除了买商品，也能发自定义需求进大厅，发单权限开关继续有效 |
| 存量账号 | **现有 `USER` 全部当老板**，不做数据迁移，打手重新申请入驻 |
| 推进顺序 | **分阶段**：第一阶段做设计规范、角色拆分、商品目录和老板端；第二阶段把打手端和管理端换成新设计 |
| 注册默认身份 | 老板（`USER`），打手需管理员审核或手动升级为 `BOOSTER` |

## 暂定项（用户回复前按建议执行，可随时修改）

| # | 问题 | 暂定方案 |
|---|---|---|
| 1 | 支付方式 | 第一阶段只做**余额支付**：先充值（复用现有易支付）再下单，余额不足时跳转充值 |
| 2 | 平台商品订单没指定达人时 | **进大厅**，只有勾选了该商品、等级满足规格要求的打手能看到并抢单 |
| 3 | 登录方式 | 第一阶段保持**邮箱**登录 |
| 4 | 商品订单抽成 | 沿用现有服务费比例 |
| 5 | 打手等级 | 先做**普通 / 王牌**两档 |

## 参考

- 老板端功能参考：https://dl.anaaa.cn/h5/32.html#/pages/index/index（uni-app H5）
  - 底部导航：首页 / 分类 / 达人 / 消息 / 我的
  - 首页：搜索框、入口卡片（陪玩入驻、陪玩榜、客户点单榜、游戏专区）、公告条、轮播图、商品双列流（封面、标题、`¥30 元/单`、已售数量）
  - 商品详情：轮播图、价格、已售数量、标签（如「体验单」「每日限购 3 次」）、规格（普通打手 / 王牌打手 / 不卡保底）、选择服务、服务详情、底部「客服」和「立即预约」；选择服务需要先登录
  - 达人列表：搜索昵称或 ID；状态筛选（全部 / 可接单 / 忙碌中 / 已休息）；分类筛选（PC 大神 / PC 娱乐 / 手游大神 / 手游娱乐 / 电竞导师…）；卡片显示性别、状态、昵称、简介、「下单」按钮、提供的服务（数量、前 4 项、价格、销量、查看更多）
- 视觉参考：https://www.unicorn.studio/ ——近黑底色、大号细衬线标题、WebGL 流体渐变主视觉、颗粒质感、极简导航、浅色主按钮

---

## 一、范围

| 阶段 | 内容 |
|---|---|
| **第一阶段** | 设计规范、角色拆分、平台商品与个人服务卡、老板端全部页面、申请入驻、管理端新增的商品和审核页面 |
| **第二阶段** | 打手端（大厅、我的接单、钱包、保证金）和管理端换成新设计，功能不变 |

## 二、角色与权限

| 能力 | 老板 `USER` | 打手 `BOOSTER` | 管理员 `ADMIN` |
|---|---|---|---|
| 浏览商品和达人、下单、付款、确认完成、评价 | ✅ | ✅（也能当老板下单） | — |
| 自定义发单进大厅 | ✅ 需发单权限 | ✅ 需发单权限 | ✅ |
| 看订单大厅、抢单接单、交付 | ❌ | ✅ 需 `can_accept` | ❌（走派单） |
| 发个人服务卡、勾选可接的平台商品、设置接单状态 | ❌ | ✅ | — |
| 申请入驻 | ✅ | — | 审核：通过后改成 `BOOSTER` |
| 商品、分类、规格管理，打手升降级 | — | — | ✅ |

## 三、数据模型

**新增表**
- `product_categories`：分类（PC 大神、手游大神……）。名称、图标、排序、所属游戏（可空）、是否上架。
- `products`：平台商品。标题、封面图组、简介、详情（富文本，需走现有 `html_sanitizer`）、分类、游戏、标签、已售数量、每日限购（可空）、是否上架、排序。
- `product_skus`：规格（普通打手 / 王牌打手……）。名称、价格、要求的打手等级（可空 = 不限）、是否上架、排序。
- `booster_products`：打手可接的平台商品（多对多，唯一约束 `booster_id + product_id`）。

**修改**
- `users`：加打手资料。头像、性别、简介、等级（`NORMAL` / `ACE`）、接单状态（`AVAILABLE` / `BUSY` / `RESTING`）。
- `booster_services`（个人服务卡）：加计价单位（按单 / 按小时）、封面图；开放给老板下单。
- `orders`：加 `order_source`（`PRODUCT` / `SERVICE` / `CUSTOM`，存量数据默认 `CUSTOM`）、`product_id`、`sku_id`、`sku_snapshot`（JSON，下单时的商品标题、规格名、单价快照）。

## 四、后端接口

- **商品（公开，免登录）**：分类列表；商品列表（按分类、游戏、关键词筛选，按综合 / 销量 / 价格排序，分页）；商品详情（含规格、可接这个商品的达人）。
- **达人（公开，免登录）**：达人列表（按状态、分类、等级、关键词筛选，分页）；达人主页（资料、可接平台商品、个人服务卡、评价）。响应不得包含邮箱等隐私字段。
- **老板下单**：`POST /products/{id}/order`，参数为 `sku_id`、可选 `designated_booster_id`、游戏信息（账号、区服、备注）。
  - 校验：商品和规格已上架；每日限购；指定达人必须是 `BOOSTER`、`can_accept`、可接此商品、等级满足规格要求。
  - 下单时从余额扣款托管，复用现有托管逻辑（参考 `order_service.create_order` 和 `wallet_service`），余额不足返回明确错误码，前端据此跳转充值。
  - 指定达人则直接派单并建立会话；否则进大厅。
  - 商品已售数量在订单完成时 +1。
- **打手**：修改资料和接单状态、勾选可接商品、管理个人服务卡（接口 `/services/*` 已存在，补计价单位和封面）。
- **管理**：分类 / 商品 / 规格增删改查；入驻审核（已有接口，补前端）；手动升降级（`admin_users.py` 已允许设为 `BOOSTER`，确认能降回 `USER`）；设置打手等级。
- **排行榜**：在现有陪玩榜（`leaderboard.py`）之外加客户点单榜（按完成订单消费额），昵称需脱敏。
- **权限修正**：接单、大厅、新单通知、指定打手候选只对 `BOOSTER` 开放（见「关键代码位置」）。

## 五、老板端页面（手机优先，兼容桌面）

底部导航：**首页 · 分类 · 达人 · 消息 · 我的**

1. 首页：搜索、入口卡片（申请入驻、陪玩榜、客户点单榜、游戏专区）、公告条（复用公告接口）、轮播图、商品双列流
2. 分类：左侧分类、右侧商品
3. 达人：状态和分类筛选；达人卡片（头像、等级、状态、可接服务前几项、下单按钮）
4. 达人主页：资料、服务列表、评价
5. 商品详情：轮播图、价格、已售数量、限购、规格选择（底部弹层）、服务详情、立即预约
6. 下单确认：规格、可选指定达人、游戏账号 / 区服 / 备注、余额支付（余额不足跳转充值）
7. 我的订单（老板视角）：待接单、进行中、待确认、已完成、售后；可确认完成和评价（复用现有订单详情和售后流程）
8. 消息：复用现有聊天和通知
9. 我的：余额和充值、订单统计、申请入驻、设置；打手身份额外显示「打手工作台」入口
10. 登录和注册：重做视觉，逻辑不变

**路由原则**：老板端用新布局；打手端（大厅等）和管理端第一阶段保持现有页面，只加角色守卫——老板访问大厅时引导去申请入驻。

## 六、设计规范（参考 Unicorn Studio）

- **色彩**：近黑底色加一个强调色，克制使用；同时提供浅色主题（项目已有 `ThemeToggle.vue`，沿用其切换机制）
- **字体**：标题用细衬线大字号，正文用无衬线，价格数字用等宽数字（`font-variant-numeric: tabular-nums`）；中文字体要有合理回退
- **质感**：首页主视觉用 WebGL 或 CSS 流体渐变，叠一层颗粒噪点；卡片用细描边，不用厚阴影
- **动效**：滚动渐显、悬停微交互，并支持系统的「减少动态效果」设置（`prefers-reduced-motion`）
- **落地**：先建设计令牌（Tailwind 主题 + CSS 变量）和基础组件（按钮、卡片、标签、底部导航、底部弹层、空状态、骨架屏），放在 `frontend/src/components/ui/`，老板端全部使用；第二阶段打手端和管理端也换过来
- **性能**：WebGL 背景要在不可见时暂停、在低端设备和减少动态时降级为静态渐变；不要引入大型 3D 库

## 七、实施清单

### 第一阶段 · 后端
- [x] 1.1 角色修正：去掉 `display_role` 和序列化的角色映射；接单 / 大厅 / 新单通知 / 指定打手候选限定 `BOOSTER`
- [x] 1.2 `users` 加打手资料字段（迁移）
- [x] 1.3 新增 `product_categories` / `products` / `product_skus` / `booster_products`（模型 + 迁移）
- [x] 1.4 `orders` 加 `order_source` / `product_id` / `sku_id` / `sku_snapshot`（迁移）
- [x] 1.5 商品、分类公开接口
- [x] 1.6 达人列表、达人主页接口
- [x] 1.7 老板商品下单接口（余额托管、限购、指定达人派单 / 进大厅）
- [x] 1.8 个人服务卡开放给老板下单，补计价单位和封面
- [x] 1.9 打手资料、接单状态、可接商品接口
- [x] 1.10 管理端接口：分类 / 商品 / 规格管理、手动升降级、打手等级
- [x] 1.11 客户点单榜
- [ ] 1.12 补测试（新接口每个至少覆盖正常路径和权限拒绝），并跑通全部现有测试

### 第一阶段 · 前端
- [x] 2.1 设计令牌和基础组件（实际放在 `assets/boss.css` 与 `components/boss/`，见日志）
- [x] 2.2 老板端布局（底部导航、顶栏）和路由、角色守卫（`isBoss` / `isBooster`）
- [x] 2.3 首页
- [x] 2.4 分类页
- [x] 2.5 达人列表、达人主页
- [x] 2.6 商品详情、下单确认
- [x] 2.7 老板视角的我的订单
- [x] 2.8 我的（含申请入驻表单）
- [x] 2.9 登录、注册视觉重做
- [x] 2.10 管理端：商品 / 分类 / 规格管理页、入驻审核页、打手升降级与等级
- [x] 2.11 打手端：资料与接单状态、可接商品设置
- [x] 2.12 `npm run build` 和 `npm test` 通过

### 第一阶段 · 验收
- [x] 3.1 本地跑通完整链路：注册老板 → 充值（或管理员调余额）→ 下单 → 另一账号申请入驻 → 管理员审核 → 打手接单、交付 → 老板确认、评价
- [x] 3.2 手机（375 宽）和桌面（1280 宽）两种尺寸、深浅两种主题截图检查
- [x] 3.3 老板账号访问大厅、接单接口均被拒绝；打手账号可正常接单

### 第二阶段
- [ ] 4.1 打手端（大厅、我的接单、钱包、保证金）换新设计
- [ ] 4.2 管理端换新设计

### 建议的任务拆分（可并行交给不同 agent）
- **A：后端角色**（1.1、1.12 中的存量测试修正）——最先做，其他后端任务依赖它
- **B：后端商品与下单**（1.2–1.11）——依赖 A
- **C：前端设计系统**（2.1、2.9）——不依赖后端，可与 A、B 并行
- **D：老板端页面**（2.2–2.8）——依赖 B 的接口和 C 的组件；接口没好之前可以先按本文件第四节的约定做假数据
- **E：管理端与打手端页面**（2.10、2.11）——依赖 B、C
- **F：验收**（2.12、3.x）——最后

---

## 进度日志

### 2026-11-29
- 分析参考站（dl.anaaa.cn 老板端 H5、unicorn.studio 视觉）和现有代码，确定大纲和决策（见上）。
- 本地开发环境已配好（独立 MySQL 3307、后端虚拟环境、前端依赖、`backend/.env`），迁移已跑到 `080_database_backup`，前后端可正常启动。
- 改造前源码已打包备份：会话临时目录下的 `scratchpad/baseline.tgz`（不含 `node_modules`、`.venv`、`uploads`）。项目目前**不是 git 仓库**，建议接手前先 `git init` 并提交一次基线，方便审查每个 agent 的改动。
- 清单各项均未开始。

### 2026-11-29（第一阶段实施，执行者：Claude）
**完成项**：1.1–1.11、2.1–2.12、3.1–3.3。1.12：新增测试已通过、旧测试已修正，全量回归结果见本节「验证」最后一条。

**后端**
- 角色拆分（1.1）：
  - `User.display_role` 与 `UserResponse` 原样返回真实角色。
  - `get_current_booster`（`app/api/deps.py`）和 `OrderService.accept_order` 只放行 `BOOSTER`。
  - 新增 `ensure_hall_access`：`GET /orders/`（非 mine_published）、`/orders/hall-digest`、`/orders/recent-claims` 对老板返回 403。
  - 新单通知（`notification_utils.py`）和指定打手候选（`designation_service.py`）只包含 `BOOSTER`；`create_order` 的指定目标必须是打手；发布服务卡（`services.py`）只允许打手。
  - 提示文案常量 `BOOSTER_ONLY_DETAIL` / `HALL_FORBIDDEN_DETAIL` 放在 `app/models/user.py`（放在 deps 会循环导入）。
- 迁移 `081_boss_side_catalog`（1.2–1.4）：
  - 新表 `product_categories` / `products` / `product_skus` / `booster_products`，模型在 `app/models/product.py`。
  - `users` 加 `gender`、`booster_level`（NORMAL/ACE）、`work_status`（AVAILABLE/BUSY/RESTING）。
  - `orders` 加 `order_source`、`product_id`、`sku_id`、`sku_snapshot`。
  - `booster_services` 加 `price_unit`、`cover_url`。
  - 枚举字段用 String 存储、Python 侧校验，避免 MySQL ENUM 迁移麻烦。
- 新文件：`app/schemas/product.py`、`app/services/product_service.py`、`app/api/endpoints/products.py`、`app/api/endpoints/admin_products.py`（已在 `router.py` 注册）。
- 接口（1.5–1.11）：
  - 公开：`GET /products/categories`、`GET /products`（category_id / game_id / q / featured / sort / 分页）、`GET /products/{id}`、`GET /products/leaderboard/customers`、`GET /boosters`（work_status / level / category_id / product_id / q）、`GET /boosters/{id}`
  - 需登录：`POST /products/{id}/order`（sku_id、quantity、designated_booster_id、boss_contact（必填）、server、game_account / game_password、notes）。商品和服务卡下单都需提交 `checkout`，其中 `intent_id` 为本次购买的 UUID，`unit_price` 为看到的单价，`payable` 为券后确认支付金额（元）。同一次提交重试须复用 UUID。报价变更返回 409，需刷新并重新确认。
  - 打手：`PUT /boosters/me/profile`、`GET|PUT /boosters/me/products`
  - 管理：`/admin/product-categories` 增删改查、`/admin/products` 增删改查（DELETE 只下架）、`PUT /admin/boosters/{user_id}`（role 可设 USER / BOOSTER，另可设 booster_level）
- 商品下单复用 `create_order`，新增关键字参数 `enforce_publish_permission`、`source_fields`；托管扣款、指定打手校验、服务费、标题替换都走同一路径。额外校验：规格已上架、每日限购、指定达人勾选了该商品且等级满足、达人不在休息。「已售」在下单时 +1，取消不回退。
- 大厅可见范围：新增 `_product_hall_scope`。商品单只对勾选了该商品、且等级满足规格的打手可见（ACE 规格只给王牌）；接单时按同一口径校验。新单通知同样按商品和等级过滤（`NewOrderBroadcast.product_id` / `requires_ace`）。
- 服务卡下单（1.8）：老板和打手都能下单。非管理员下单时价格由服务端计算（按单 = 1 单，按小时 = 单价 × 预估时长），并托管扣款；`order_source=SERVICE`。
- `orders.py` 抽出 `broadcast_new_order`，自定义发单和商品下单共用。
- 网页从 `POST /orders/create` 发布自定义订单时也提交 `checkout`。单价以每个名额计算，实付为全部名额的券后托管金额，管理员填 0。同次提交重试使用原 `intent_id`，服务端返回已有订单。历史客户端仍可省略 `checkout`；响应丢失时应先查询“我的派单”，再决定是否重新发布。
- `admin_users.py` 允许把角色改回 `USER`。
- 演示数据：`backend/scripts/seed_boss_demo.py`（可重复执行）。密码都是 `Demo@123456`：老板 `boss01@gameboost.com`；打手 `ace01@gameboost.com`（王牌）、`pro01@gameboost.com`、`pro02@gameboost.com`（休息中）。另有本地链路测试账号 `apply01@gameboost.com`（已审核成为打手）。注意：`.test` 域名的邮箱通不过 `EmailStr` 校验。

**前端**
- 设计层（2.1）：
  - `src/assets/boss.css`：`.bx` 作用域下的 token 和组件类（亮色 = `.bx`，暗色 = `html.dark .bx`）。
  - 展示字体用 `@fontsource/instrument-serif`，本地打包。
  - **boss.css 必须在 main.css 之前引入**（见 `main.js`），否则 `.bx-btn` 等组件类会压过 Tailwind 的 `hidden` / `md:flex`。
  - 组件在 `src/components/boss/`：`BossShell`（顶栏 + 手机底部五栏）、`FluidHero`（WebGL 流体 + 颗粒，离开视口暂停；减少动态或无 WebGL 时降级）、`ProductCard`、`BoosterCard`、`BottomSheet`、`EmptyState`、`BxIcon`。
  - `src/composables/useReveal.js` 提供 v-reveal 渐显；接口封装在 `src/api/boss.js`。
- 路由（2.2）：
  - `/` 改为老板端首页；原大厅移到 `/hall`（meta `boosterOnly`，老板访问会跳到 `/apply`）。
  - 新增 `/category`、`/boosters`、`/boosters/:id`、`/products/:id`、`/checkout/:id`、`/me`、`/me/orders`、`/apply`、`/rank`、`/booster-desk`。
  - `meta.layout === 'boss'` 时 `App.vue` 隐藏旧顶栏、页脚、底栏。
  - `auth.js`：`isBooster = role === 'BOOSTER'`，新增 `isBoss`；打手登录后默认进 `/hall`。
- 页面（2.3–2.9）：`src/views/boss/` 下共 11 个页面。登录 / 注册换成新的 `AuthShell`，表单逻辑没改，只用作用域样式统一控件。
- 管理端（2.10）：新增「商品管理」标签（`AdminProducts.vue`）和「入驻审核」标签（`AdminBoosterApplications.vue`，含打手等级设置和降级）；`AdminUserList` 能显示和设置「老板」。
- 打手端（2.11）：`/booster-desk` 可设置接单状态、性别、简介、可接商品。
- 测试（2.12）：`npm run build` 通过，`npm test` 716 个全部通过。`publishPermissionUi.test.js` 里的「返回大厅」改为「查看我的订单」，因为无权限卡片现在引导去我的订单。

**第二阶段（已开始）**
- 4.1 / 4.2 第一步：把 `main.css` 的旧设计 token 改成和老板端一致的暖纸色 / 近黑 + 珊瑚橘，打手端和管理端整体换色，组件结构没动。旧顶栏的「我的」改进新版 `/me`，打手和管理员多了一个「商城」入口。
- 大厅：顶部加了衬线标题「订单大厅」，打手可见「达人资料与可接服务」入口；卡片价格改成衬线字体，悬停时上浮。只改了 CSS 和一个 header，没动卡片结构，因为有 10 个测试文件锁定了大厅模板。
- 旧页面套进老板端外壳：路由加了 `meta.bossShell`（值就是标题），老板和游客访问时由 `App.vue` 包进 `BossShell`，打手和管理员仍走工作台外壳。覆盖的页面：订单详情、售后申请、消息中心、钱包、设置、个人资料、旧版我的订单、自定义发单、发单权限、游戏专区、服务卡列表和详情、搜索。这样老板从下单到订单详情、点底部「消息」时都不会突然跳回旧版外观。`BossShell` 的底部 tab 高亮也覆盖了这些页面。
- 商品封面上传：
  - 新增 `POST /admin/products/upload-image`（仅管理员），图片存到 `/uploads/products/`。
  - 管理端编辑商品时可以上传多张图，显示缩略图，可删除、可设为封面；手动填写 URL 收进了「手动填写图片地址」。
  - 已在本地验证：上传 → 设为封面 → 公开列表返回封面 → 图片可访问；未登录上传返回 401。
- 余额不足去充值：确认下单页跳转 `wallet?recharge=1&amount=<差额>`，钱包页会自动打开充值弹层，并把差额（向上取整）预填为充值金额。之前传的参数钱包页不识别。
- 前端测试：`orderListAfterSaleButton.test.js`、`publishPermissionUi.test.js` 原本锁定了路由 meta 的完整字面量。现在改成允许末尾多一个 `bossShell`，`title`、`requiresAuth`、`requiresPublishPermission` 仍然逐项断言。
- 指定达人时的系统消息改成中性措辞「老板已购买平台商品，并指定由该达人接单」，因为老板在自己的会话里也会看到这条。
- 订单详情、钱包、管理端各页的页面级重排还没做，所以 4.1 / 4.2 暂不勾选。
- 已知问题：800px 左右宽度时，旧顶栏的导航项偏多，品牌名会折行。

**验证**
- 后端新增 `tests/test_boss_catalog.py`，共 10 个用例：角色拆分、目录与规格、达人、商品下单与托管、大厅可见范围、每日限购、指定校验、客户榜脱敏。全部通过。
- 旧测试按新规则修正，只调整角色前置条件，没有放宽断言。改造前的全量结果是 1024 通过、49 失败，失败全部来自「注册用户即可接单」这条旧前提：
  - `conftest.py` 新增两个工具：
    - `promote_to_booster(user_id)`：在测试里把用户升为打手。
    - `registered_users_are_boosters`：按需启用的 fixture，让注册接口直接创建打手。
  - 13 个只测资金 / 状态流转的旧文件，用 `pytestmark = pytest.mark.usefixtures("registered_users_are_boosters")` 保留旧前提：test_accept_captcha、test_after_sale_status_filter、test_claim_cancellation、test_escrow、test_hall_digest、test_hall_public_scope、test_hall_sort_mode、test_hall_stats、test_multi_claim、test_publisher_status_filter、test_recent_claims、test_service_fee_settlement_fix、test_wallet。
  - 直接断言旧角色规则的用例，改写成断言新规则：
    - `test_user_booster_flow.py`、`test_orders.py::test_accept_order_non_booster`：老板接单返回 403，升为打手后成功。
    - `test_admin_assign.py::test_assign_regular_user_as_booster`：老板不能被派单，升为打手后可以。这里同时修了后端：`assign_order` 现在也只允许派给 `BOOSTER`。
    - `test_orders.py` 两个新单通知用例：构造的收件人改成打手，并断言老板收不到。
    - `test_designation_candidates.py`：发单方升为打手，新增「老板不在候选里」的断言。
    - `test_designated_order_core.py`：老板身份的发布人访问大厅，断言 403。
  - `test_publisher_blacklist.py`、`test_designated_order_core.py`：注册的参与者升为打手。
  - 改造前全量里失败的 49 个用例，修正后全部通过。
- 本地完整链路（3.1）：申请入驻 → 管理员审核 → 打手勾选商品 → 老板下单 → 打手在大厅看到并接单 → 交付 → 老板确认 → 评价，全部成功。打手到账 ¥88，达人主页显示完成 1 单、评分 5.0。
- 截图检查（3.2）：桌面 1280 宽、手机 390 宽，深浅两种主题都看过。
- 全量回归：（待补，见下一条日志）

**仓库与 CI（2026-11-29）**
- 代码在私有仓库 `vow132/game-boosting-platform`，提交历史分两步：
  1. 基线提交：改造前的原始代码，用开工前的备份还原。
  2. 改造提交：本次老板端和第二阶段的全部改动。
  用 `git diff HEAD~1` 就能看到全部改动。
- `.github/workflows/ci.yml` 共 4 个 job：
  - `backend-checks`：ruff 只查会直接导致运行时错误的问题（E9 / F63 / F7 / F82）；`alembic upgrade head`，再 `downgrade -1` → `upgrade head` 验证最新迁移可回滚；检查 `import app.main`。
  - `backend-tests`：测试文件按轮转分成 4 片并行跑，每片有独立的 MySQL 服务容器。
  - `frontend`：`npm ci`、`npm run build`、`npm test`。
  - `publish-images`：仅在 main 分支全部通过后运行，把镜像推到 `ghcr.io/<仓库所有者>/game-boosting-platform-{backend,frontend}`（原来写死的是原作者的 `uskyu`，在新仓库里无权推送）。`docker-compose.yml` 和 `.env.example` 的默认镜像也改成了 `ghcr.io/vow132/...`。仓库是私有的，所以镜像也是私有包，服务器拉取前需要先 `docker login ghcr.io`。
- 加 CI 时顺带修了两处问题：
  - `chat.py` 第 516 行用了 `HTTPException` 却没导入，原始代码就有这个 bug。没有在线管理员时，这里会抛 NameError，而不是返回 404。
  - 3 个模型（service_fee / withdrawal_channel_settings / withdrawal_rule）的字符串类型注解缺少 `TYPE_CHECKING` 导入，补上了，运行时行为不变。

**遗留 / 注意**
- 跑测试：`conftest` 固定使用 `game_boosting_test` 库，同一个 MySQL 上不能同时跑两轮。本机另有一个测试用 MySQL（端口 3308，数据目录 `D:\study\game-boosting-platform-main\mysql-test2\`），命令前加 `DB_URL=mysql+aiomysql://boosting_user:boost_dev_123@127.0.0.1:3308/game_boosting` 即可在它上面并行跑一部分测试。全量约 40 分钟。
- `conftest` 自动建测试库时用 root + 应用密码登录，在本机会失败，需要先手动建好 `game_boosting_test`。
- 大厅的 WS 事件 `order_state_changed` 仍广播给所有连接（只含订单 id 和状态，没有敏感信息），没有按角色过滤。
- 订单详情、消息中心、钱包仍是旧的页面结构（已随 token 换色），是第二阶段的重点。
- 本地后端不要用 `--reload` 启动。在这台 Windows 机器上，WatchFiles 只检测到过一次变更，改了代码以后服务器还在跑旧代码。现在的启动方式是不带 reload，改完后端代码要手动重启。
- `components/auth/AnimatedCharacters.vue` 已不再使用，可以删除。

### 2026-11-29（全面检查与修复）

分支 `claude/wizardly-thompson-luk573`，共 5 个提交。

**Bug / 安全**
- 启动时不再把「邮箱等于 `DEFAULT_ADMIN_EMAIL` 的普通账号」自动提为管理员（注册不验邮箱，可被抢注提权）。
- `SECRET_KEY` 仍是占位默认值时拒绝启动（DEBUG 除外）；少于 32 字符记错误日志。
- 敏感字段加密改用独立、可轮换的 `DATA_ENCRYPTION_KEYS`（MultiFernet）；旧的 SECRET_KEY 派生密钥永远留在解密链末尾，老数据照常可解。轮换后执行 `python -m scripts.reencrypt_sensitive_fields`。
- 支付商户密钥（`payment_gateways.secret_key`、`payment_settings.epay_key`）改为落库加密（迁移 083 自动加密存量）。
- `IntegrityError` / `DataError` 不再被当成「数据库不可用」返回 503，改为 409 / 400。
- 商品已售数原子自增；达人列表王牌在前；新单通知文案不再写「管理员发布」；提交后的后台推送任务保留强引用。
- 服务卡按小时下单：至少 1 小时、0.5 小时步长、金额 > 0。
- 商品每日限购按**件数**计，并发安全（锁买家钱包行 + 锁定读计数）；结算页数量上限 = 今日剩余件数。
- 单行配置表（站点 / 保证金 / 支付 / 服务费 / 提现渠道 / 提现规则）并发首次创建不再撞主键；默认保证金档位不会被写两份。

**多进程 / 扩容**
- 新增可选 Redis（`REDIS_URL`）：验证码、两种限流、活跃用户登记表、WS 跨进程扇出与在线集合。未配置时回退进程内实现（测试默认走这条）。
- 定时任务（自动结算、充值补单、通知/会话清理、数据库备份）用 MySQL `GET_LOCK` 保证全局单实例。
- `docker-entrypoint.sh` 读 `WEB_CONCURRENCY` 启动多 worker；`WEB_CONCURRENCY>1` 且没有 `REDIS_URL` 时拒绝启动。compose 新增 redis 服务，默认 2 个 worker，连接池按 worker 计（25+15），MySQL `max_connections` 500、缓冲池可用 `MYSQL_INNODB_BUFFER_POOL_SIZE` 调。
- `innodb_flush_log_at_trx_commit` 改为 1（资金数据掉电不丢）。
- 自动结算按 500 条分页扫描；新单通知收件人查询 / 偏好 / 钱包按 1000 个一批；单用户 WS 连接数上限；正在输入事件节流并缓存会话权限。
- 大厅摘要改为全站共享 2 秒「可抢订单」快照 + 按人内存过滤（与 SQL 实现同口径，CI 用 `TEST_HALL_DIGEST_SNAPSHOT=1` 再跑一遍相关用例）。
- 排行榜 / 客户点单榜聚合结果缓存 30 秒（`AGGREGATE_CACHE_SECONDS`）。
- 数据库备份改为分片流式上传、下载流式返回，不再整份读进内存。
- 过期 / 撤销超过 30 天的登录会话定期清理。迁移 082 补清理与限购用的索引。

**依赖**
- python-jose → PyJWT，passlib → bcrypt（哈希格式不变），FastAPI 0.115 / Starlette、python-multipart 0.0.20、uvicorn 0.34、SQLAlchemy 2.0.40、Pydantic 2.10、pytest 8；镜像 Python 3.12、Node 22、nginx 1.27。

（上线清单与遗留项已由下一节「第二轮」取代。）


### 2026-11-29（第二轮：全面完善，尚未正式部署，按最优方案直接决策）

**部署与安全（破坏性默认值，趁未部署一次到位）**
- MySQL 升级到 8.4 LTS（compose 与 CI），去掉 `mysql_native_password`；custom.cnf 适配 8.4，开启 binlog 保留 7 天（可做时间点恢复）。
- `scripts/init-env.sh` 一键生成 `.env`（随机数据库密码、SECRET_KEY、DATA_ENCRYPTION_KEYS、管理员密码，按宿主机内存/CPU 设置缓冲池与 worker 数）；compose 不再有任何默认密码，缺失即拒绝启动。后端在非 DEBUG 下拒绝占位值、过短的 SECRET_KEY、缺失或无效的加密密钥。
- 后端镜像改为非 root 运行。
- 修复：迁移 082 与 051 重复建索引，导致全新库 `alembic upgrade head` 失败；任何 service 模块单独导入（脚本/后台任务）会循环导入失败；聊天推送等处在导入时绑定了会话工厂，测试替换无效（CI 里会连到空的生产库）。

**新单通知重构**
- 公开新单只写一行 `order_broadcasts`（迁移 085），通知中心按观看者动态筛选（打手、可接单、未被发单人拉黑、商品资格、王牌规格、通知偏好），以负数 ID 的虚拟通知并入列表；单条已读稀疏存储，「全部已读」用自增 ID 游标。
- 新单提醒 60 分钟内算未读，之后自动视为已读（离线打手回来不会被几百条旧提醒淹没，与旧版「只给在线的人写行」体验一致）。
- 实时推送按卡片变体分组发送，Redis 模式下一张新单只发布几条消息。
- 指定派单仍是一行个人通知。

**数据保留（决策）**
- 普通通知：已读保留 90 天，最长 365 天（迁移 084 加 created_at 索引）。
- 聊天消息：长期保留，作为售后与纠纷证据，不做自动清理。

**运维**
- `/metrics`（Prometheus，多进程汇总，nginx 不转发）：按路由模板的请求数与延迟、连接池占用、WebSocket 连接数、后台任务成败与耗时、新单推送人次。`docker compose --profile monitoring up -d prometheus` 启用，内置 6 条告警规则（`docker/monitoring/alerts.yml`）。
- 可选只读副本 `DB_READ_URL`：看板、发单分析、排行榜走副本；不配置时零额外开销。
- 备份恢复演练：`make verify-backup`（`scripts/verify_backup_restore.py`）把最近一次备份恢复到临时库并校验结构版本、表集合和资金表行数；CI 用真实镜像跑「迁移 → 备份 → 恢复校验」。
- 管理员下载备份改为 60 秒一次性签名链接，浏览器原生流式下载。
- 密钥轮换已端到端验证：`python -m scripts.reencrypt_sensitive_fields`。

**测试与 CI**
- CI 对所有分支推送运行；lint 门禁扩大到 pyflakes 全集。
- 整套后端用例另以 Redis 模式运行（`TEST_SHARED_STATE=redis`，CI 矩阵 memory × redis）。
- 后端测试矩阵、镜像冒烟、前端构建测试全部通过后才发布镜像。

**压测（本机 4 核：2 个 worker + MySQL 8.4 + Redis，2000 名打手、300 张可抢单，wrk 100 并发）**
| 场景 | 吞吐 | P99 |
|---|---|---|
| 大厅摘要，逐请求 SQL | 360 req/s | 446 ms |
| 大厅摘要，2 秒共享快照 | 511 req/s（+42%） | 347 ms |
| 轮询混合（摘要 + 未读数），快照关 / 开 | 463 / 541 req/s | 380 / 347 ms |

压测时两个 worker 都在 ~91% CPU，MySQL 约 55%：瓶颈已转到 Python 进程，加 worker / 副本即可线性扩容（这正是 Redis 共享状态解决的问题）。脚本见 `scripts/loadtest/`。

**代码结构**
- `order_service.py`（4900 行）机械拆分为 `app/services/orders/` 下 7 个按领域的 mixin（发单、查询、接单、名额、结算、取消、管理操作），方法体逐字未改（79 个方法源码比对一致），`order_service.py` 保留为对外入口，原有导入全部有效。

**仍需人工完成**
- 生产服务器上运行 `./scripts/init-env.sh`、妥善备份 `.env`（丢失 DATA_ENCRYPTION_KEYS 将无法解密历史敏感数据）。
- 配置告警推送渠道（Alertmanager 的邮件 / 企业微信 / 钉钉接收人，属于账号信息，无法代填）。
- 恢复演练已内置为每周自动执行（`BACKUP_RESTORE_VERIFY_INTERVAL_HOURS`，失败会触发 BackgroundJobErrors 告警）；需要时也可手动 `make verify-backup`。

### 2026-11-29（第三轮：全面复查 + 整套服务端到端实测）

做法：逐文件复查本分支全部改动；在本机用真实镜像 + compose 起完整服务（MySQL 8.4、Redis、3 个后端 worker、nginx），跑端到端场景和浏览器冒烟。

**端到端实测发现并修复**
- nginx 在关闭 IPv6 的服务器上启动即崩溃（原配置硬编码 `listen [::]:80`，原始代码就有）。
- 多 worker 同时启动时默认管理员引导互相冲突，并误报「迁移未执行」；改为全局锁排队执行。
- `DEFAULT_ADMIN_EMAIL` 用 `.local/.test` 等保留域名时，管理员能建出来但永远登录不上（登录接口校验更严）；启动时直接拒绝。
- 开发环境（`uvicorn --reload`）和 `docker compose run backend ...` 会因 Prometheus 多进程目录不存在而导入失败。

**复查发现并修复**
- 多个容器同时执行 `alembic upgrade head` 会并发跑 DDL；迁移改为 MySQL 命名锁串行（三路并发实测：一路执行全部 86 个迁移，另两路等待后直接退出）。
- Redis 订阅断线重连时没关旧连接（Redis 抖动期间泄漏连接）。
- 单用户 WebSocket 连接数上限触发后，被踢的标签页会立刻重连再踢掉另一个，形成循环；改为不自动重连，切回该标签页时恢复。
- 通知列表归并分页的读取量随页码线性增长；改为只在含广播的最近一段归并，深页直接按偏移读取个人通知。相同时间戳的排序改为确定性（原来翻页可能重复或漏项）。
- 新单广播写入改为幂等；`init-env.sh` 同时按内存与 CPU 计算缓冲池、worker 数和 Redis 上限（2G 小机器不再超配）。

**新增长期保障**
- `scripts/e2e_stack.py` 与 CI 任务「Full stack e2e」：每次推送都用真实镜像、`init-env.sh` 和 compose 起整套服务，检查跨 worker 的验证码、限流、WebSocket 推送与踢线、新单广播与通知中心、`/metrics` 不对外暴露（16 项）。

**实测结果**：端到端 16/16 通过；6 条连接确认分布在全部 3 个 worker 上；老板、打手、管理员三种角色浏览器登录后首页无控制台错误、无 5xx；重启后端时 3 个 worker 均正常收尾并恢复健康。

### 2026-11-29（SMTP 邮箱验证码 + 「N 天内免登录」）

**功能**
- 后台新增「邮件设置」页：SMTP 服务器 / 端口 / 加密方式（SSL、STARTTLS、不加密）/ 账号 / 授权码 / 发件人，内置 QQ、163、腾讯企业邮、阿里企业邮预设；授权码加密落库、只写不读。
- 注册邮箱验证码：填邮箱（开了图形验证码则先过图形码）→ 获取验证码 → 注册时提交；注册成功的账号标记为邮箱已验证。
- 登录邮箱验证码：密码正确后不直接发令牌，而是返回 10 分钟有效的挑战令牌并给账号邮箱发码，输入验证码后才登录；可重发，60 秒内重复点登录会复用刚发出的那封邮件。
- 「N 天内免登录」（N = 后台「登录保持天数」，默认 7）：勾选时令牌存 localStorage，会话 N 天；不勾选时令牌只存在本标签页（关浏览器即退出），服务端会话最多 24 小时。新开标签页会向已登录的标签页借用登录态，不用重新登录。
- 刷新令牌不再比设备会话活得更久（续签、改密码返回的 refresh 都与会话同时到期）。

**安全规则**
- 验证码 6 位、10 分钟有效、一次性、库里只存 HMAC 摘要；每个码最多试 5 次（独立事务预占次数，并发撞码也挡得住）；同邮箱 60 秒一封、每小时 10 封；按 IP 另有限流。
- 新增登录撞库限流：同一 IP 60 次/分钟（照顾同一出口 IP 的工作室），同一账号 30 次/15 分钟。
- 登录挑战令牌绑定账号会话版本：期间改密码或账号被停用，挑战立即作废；挑战令牌不能当登录态使用。

**防止把自己锁在门外**
- 验证码只在「开关打开 **且** 测试邮件发送成功」后生效；改任何 SMTP 连接参数都要重新测试。测试邮件只发给当前管理员自己的邮箱。
- 后台显示「邮箱尚未验证过的账号数」（开启前注册的老账号）；用验证码登录成功一次即视为已验证。
- 应急：`docker compose exec backend python -m scripts.disable_email_codes` 关闭两个验证码开关（不删 SMTP 配置）。
- `reencrypt_sensitive_fields` 已包含 SMTP 授权码。

**验证**：新增后端用例 31 个（含对进程内真实 SMTP 服务器的收发测试），并改写 2 个会话有效期用例、前端用例 19 个；整套 compose 端到端新增 Mailpit 真实收信，覆盖后台配置 → 测试邮件 → 邮箱验证码注册 → 两步登录 → 应急关闭（CI 每次推送都跑）；浏览器实测：不勾选免登录时令牌只在 sessionStorage、新标签页保持登录、关闭浏览器后需重新登录；勾选后重启浏览器仍保持登录。

### 2026-11-29（老板端发单页重做）

背景：老板只发单、不接单。原「自定义发单」页是工作台风格的长表单，所有选项平铺，看不到余额和合计，余额不够要到点发布才报错，手机上约 2500px 长。

**改动（`frontend/src/views/OrderCreate.vue`，发布 / 重建 / 续单 / 指定接单逻辑不变）**
- 改用老板端设计语言（`.bx`），按「游戏 → 需求 → 价格与接单 → 联系方式」分区；到账时效、结单截图、炸单赔偿金、服务费、备注收进「更多设置」，折叠时一行摘要显示当前取值，相关字段校验失败时自动展开。
- 费用卡：每人价格 × 人数 = 托管合计、账户余额、扣服务费后达人实得；余额不足直接提示差额并给出「去充值」（带金额），切回页面自动刷新余额；发布按钮置灰时写明「还差：选择游戏、填写老板ID……」。桌面在右侧吸顶，手机吸底并抬到底部 Tab 上方。管理员发单不冻结余额，不显示余额。
- 游戏改成图标卡片：常用 8 个直接点，其余在「全部 N 款」弹层里搜索；去掉只读的「服务类型」框。
- 图片：可多次追加、缩略图预览、单张删除（原单带入的图片同样可删），离开页面释放本地预览。
- 老板ID 按账号记在本机，发布成功后记住，下次自动带出（重建 / 续单仍用原单的值）。
- 人数改为步进器；接单方式改成两张说明卡；模板改成一排快捷按钮 + 底部弹层管理 / 保存。
- 老板发布成功后进入新订单详情；打手 / 管理员仍回订单列表。面向用户的文案统一用「达人」。

**测试**：新增 `orderCreateBossUx.test.js`（8 项：编译、余额拦截与充值、缺项提示、老板ID记忆时机、更多设置自动展开、图片追加与释放、发布后去向、文案）；原有发单契约测试只调整了「打手→达人」的文案断言和无权限卡片的样式类。浏览器实测 25 项（选游戏与搜索、步进器、合计、缺项提示、指定接单、图片增删、更多设置报错展开、保存模板、真实发布后订单字段与附件、再次进入自动带出老板ID），亮 / 暗色、手机 / 桌面、管理员工作台外壳截图检查无横向滚动、无控制台错误。

### 2026-11-29（三视角巡检 + 营销 / 打手分成 / 财务报表）

用户采纳上一轮评分里的第 2、3、4 条（营销工具、打手分成体系、财务对账报表）；验证方式维持只用邮箱验证码。

**巡检发现并修复（打手 / 老板 / 管理员三视角，本机整套服务实测）**
- 订单、名额、聊天接口把交易对方的完整邮箱返回给另一方（老板能看到打手登录邮箱，可私下交易 / 钓鱼）：改为脱敏 `p***@example.com`，自己的资料和后台用户管理不变。
- 后台看板「打手」数和打手排行榜把老板（USER）也算进去：只统计 BOOSTER。
- 老板首页没有发需求入口（只藏在「我的」列表第 5 项）：首页入口卡第一位改为「发布需求」，「我的」列表置顶。
- 工作台顶栏在 1280–1535px 宽度下「搜索需求 / 标签」「退出登录」被挤成竖排：宽搜索框改到 2xl 才显示，按钮不换行。
- 订单进度第 4 步在名额制订单完成后仍显示「已结束 / 未结束」：没有订单级交付时间时显示「已交付」。
- 保证金功能关闭时，保证金页仍按档位显示「接单等待 30 秒」（后端实际不限制）：改为说明不受档位限制。
- 老板钱包页显示打手才有的「交付结算中的订单」「累计收入」：老板改为「可用余额 / 托管中 / 累计提现」；未配置在线充值时提示联系管理员。
- 发单页「更多设置」摘要把 0 天 0 小时写成「完结即到账」（后端会拒绝）：改为提示不能为 0。
- 后台 `?tab=products` / `?tab=boosterApplications` 直达链接回落到看板：补进 tab 白名单。

**打手分成体系（迁移 088）**
- 后台「服务费设置」新增档位：按统计窗口（默认近 30 天，0 = 累计）内结算单数、可选「仅王牌」，给出平台服务费费率。
- 只作用于按全局费率收费的订单（订单新增 `service_fee_source`：GLOBAL / CUSTOM / OFF）；发单人逐单自定义费率、开启前的历史订单按原费率。结算时判定档位，「审核后按时效结算」的单在审核时锁定。
- 打手：大厅订单卡显示「到手约 ¥x」（按自己的档位）；钱包页新增「收入与分成」：当前费率、距下一档还差几单、近 6 个月收入月报（结算单数 / 收入 / 服务费 / 赔偿扣划 / 净收入 / 提现）。接口 `GET /me/commission`、`GET /me/income-report`。

**财务对账报表**
- 后台新增「财务报表」：按北京时间按日 / 按月汇总充值、冲正、托管、托管退回、优惠券补贴与收回、打手结算收入、服务费、提现申请 / 驳回 / 打款、赔偿扣划、保证金进出、调账，以及平台服务费净收入和「平台经营净额 = 服务费净收入 - 优惠券净补贴」；顶部是当前余额快照（可用、冻结、保证金、待处理提现）。
- 打手收入月报（全部打手）。两张表都能导出带 BOM 的 CSV，Excel 直接打开。数据全部来自资金流水和平台收入，与钱包余额同源。接口 `GET /admin/finance/summary`、`GET /admin/finance/booster-income`。

**营销（迁移 089）**
- 优惠券模板：满减 / 无门槛立减、有效天数、适用范围（全部 / 平台商品 / 自定义发单）、总量、每人限领、领券中心是否展示、仅限首单；发放方式：领券中心、注册自动发（新人券 = 新人首单立减）、邀请返利（发给邀请人）、邀请注册（发给被邀请人）、后台手动发放。
- 资金口径：平台补贴，老板只冻结差价，优惠部分以 `COUPON_SUBSIDY` 补进同一单的托管（只加冻结），结算和打手收入与原价单完全一样；托管退回时先按「补贴 / 托管总额」比例收回补贴（`COUPON_SUBSIDY_REVERSAL`），补贴永远不会进老板可提现余额；一分钱没打出去就整单取消时券退还。
- 邀请：每个用户有 8 位邀请码，`/register?invite=CODE` 注册即绑定；被邀请人第一张完成的订单给邀请人发返利券，每个被邀请人只返一次。
- 老板端：「我的」新增「我的优惠券」（领券中心 + 可用 / 已使用 / 已过期）和「邀请好友」；商品下单页、发需求页都有选券（自动选最划算的可用券，可改选或不用），实付和余额校验按优惠后金额；订单详情给发单人显示平台补贴金额。达人服务卡下单暂不支持用券。
- 后台新增「营销管理」：概览（发券、用券、净补贴、邀请人数、返利次数）、模板新建 / 编辑 / 停用（含三个预设）、按用户 ID 或邮箱发券。

**后台导航**：27 个模块按「运营 / 达人 / 资金 / 营销与商品 / 系统」分组显示。

**验证**
- 后端新增用例：营销 8 个（补贴与结算、取消退回与退券、多名额按比例收回、使用规则、总量、新人首单 + 邀请返利、无效邀请码、权限）、分成与财务 5 个、巡检修复 2 个；迁移 088 / 089 在 MySQL 8.4 上升级 → 降级 → 升级 → 索引核对通过。
- 前端用例 760 个全部通过（新增新页面编译与关键契约 15 个）。
- 本机整套服务浏览器实测 15 项：邀请链接注册拿到新人券和好友券 → 发需求自动用券实付 85（托管仍 100）→ 打手大厅显示按「熟练」档 6% 的到手 ¥94 → 结算入账 94 → 收入面板显示档位 → 邀请人拿到返利券 → 后台财务报表、营销管理无报错、无横向滚动。
- 本机环境问题（与代码无关）：Docker 守护进程重启后，本机 MySQL 8.4 容器上 `test_redis_shared_state` 会卡住（上一个已推送提交同样卡住、在 MySQL 8.0 容器和 CI 上通过），本地全量测试改在 8.0 容器上跑。
