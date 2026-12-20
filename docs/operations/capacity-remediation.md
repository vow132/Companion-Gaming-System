# 高并发与扩容整改交付记录

基线：`ae991b8`，当前改动保留在本地工作区。所有源码、测试与验证产物均位于 `D:\study\game-boosting-platform-main`。未修改或提交 `docs/reviews/` 中的文件。

## 改造范围与设计

| 任务 | 主要文件 | 已落实行为 |
| --- | --- | --- |
| T1 | `frontend/src/App.vue`、`frontend/src/utils/notificationPolling.js`、`backend/app/services/connection_manager.py` | 通知请求完成后再调度，失败/429/慢请求从 2 秒退避至 30 秒，加入随机抖动，隐藏页面暂停。Redis 总线失联立即隔离鉴权连接的投递和新握手，8 秒内恢复时先从主库校验会话；持续失联分批关闭。 |
| T2 | `backend/app/main.py`、`backend/app/services/background_tasks.py`、`backend/scripts/scheduler_worker.py`、`backend/app/services/operational_alert_service.py` | Web 关闭内嵌定时任务，scheduler 独立运行并保留分布式锁、优雅停止、心跳及鉴权指标。无人接单每 60 秒检查，30 天风险聚合默认每 600 秒运行，可从副本读取，告警仍写主库。 |
| T3 | `docker-compose.yml`、`docker-compose.dev.yml`、两个 `.env.example`、`backend/app/core/config.py`、`backend/app/core/deployment.py`、`backend/app/db/session.py`、部署/备份脚本、CI、监控配置及 `docs/DEPLOYMENT.md` | 主库与副本连接预算分别告警，并计算 scheduler 池；环境模板给出 4C8G/8C16G 推荐配置。恢复演练三服务改为可选 profile，部署和异地备份同步停止或暂停 scheduler。scheduler 使用单进程指标，避免重启读取旧 PID 文件。 |
| T4 | `backend/app/core/ttl_cache.py`、`backend/app/core/transaction_cache.py`、`backend/app/services/wallet_summary_cache.py`、`wallet_service.py`、大厅与排行榜服务 | 本地缓存最多 1024 项，清理过期值和空闲锁；大厅/排行榜增加 Redis 共享和单飞，保留剩余 TTL，避免大厅 2 秒快照变成 4 秒。钱包缓存 120 秒，主库最新流水版本校验，相关流水真正提交后失效，保留原累计公式。 |
| T5 | `backend/app/services/claim_cache_service.py`、`backend/app/services/orders/acceptance.py`、`cancellation.py` | 已抢满提示在数据库锁前返回 409，Redis 故障直通原 MySQL 流程。接单/派单提交后设置，取消后清除，代次 CAS 防止旧回调覆盖新状态。原资金锁顺序和唯一约束保留。 |
| T6 | `backend/app/api/endpoints/search.py`、四个模型与 `111_capacity_read_indexes.py` | 搜索聚合和发现查询使用已有只读依赖，缺副本时复用主库；当前候选权限与签名仍在主库校验。增加精确筛选、钱包和风控覆盖索引；服务布尔条件改用可走索引的等值比较。 |
| T7 | `backend/app/services/connection_manager.py` | 定向消息按在线用户路由投递至 worker 专属频道；过滤死亡 worker，滚动升级遇到旧版本时回退全局频道。公告和会话撤销保留全局频道，保留 30 秒主库鉴权兜底。 |
| T8 | `backend/scripts/capacity_report.py`、`docs/operations/capacity-and-archival.md` | 提供基于数据库元数据的只读容量报告，以及物理快照/PITR、归档表、批次清单、恢复校验和游标分页设计。尚未创建云资源或删除历史业务数据。 |

现有 chat 重连已具备指数退避与随机抖动，`ReadDatabaseSession`、排行榜和部分统计接口已存在，因此没有重复建设。广播的 `(created_at)` 索引在 InnoDB 中隐含主键 id；已读表已有 `(user_id, broadcast_id)` 唯一键，黑名单已有 `(blocked_user_id, publisher_id)` 索引，未增加重复索引。用户商品选择仍从主库读取，保留即时资格变更语义。

## 一致性与安全边界

Redis 只提供缓存或拒绝提示，成功抢单始终经过原 MySQL 锁与唯一约束。满额提示 600 秒过期，代次 token 1200 秒过期，每次变更使用独立 UUID，避免 Redis 淘汰或重启后复用整数代次、让旧回调恢复已清除的提示。缓存预检故障等待最多约 0.5 秒后直通数据库。当前实现降低抢满后的重复请求，首轮同时竞争仍进入原数据库流程。

退款取消的原逻辑同时减少 `max_claims`，清除提示不会重新开放已经退款、失去资金支持的名额。需要重新增加名额时仍必须按现有业务流程补足资金。

钱包缓存失效在实际外层 commit 后完成，Redis 异常不会把已提交资金操作改报失败。父 savepoint 回滚会移除其全部后代事务的缓存副作用，并保留原外层同键效果。待提交或回滚中的钱包读取直接执行原聚合，不向 Redis 发布未提交数值。

副本只承担允许复制延迟的发现/聚合查询。搜索返回页会在主库重新检查当前订单范围和服务隐藏状态，权限签名在主库执行。总数仍可能受复制延迟影响；筛选后页长可能小于 page_size。资金、会话失效、媒体能力和订单成功接单检查没有切至副本。

T6 采用任务书允许的短期复合筛选索引方案，保留中文子串、JSON 标签和通配符转义语义。真实 MySQL `EXPLAIN` 验证有游戏/状态筛选的订单与服务查询均不再以 `ALL` 访问主表；没有宣称所有无筛选的 `%keyword%` 查询均消除扫描。十万行以上的无筛选搜索仍应单独引入 ngram FULLTEXT 或外部搜索服务并验证召回口径。

## 配置与迁移

新增或明确传入的配置：`ENABLE_BACKGROUND_TASKS`（Python 默认 true，Compose Web 固定 false）、`RISK_METRICS_SCAN_INTERVAL_SECONDS=600`、`MYSQL_MAX_CONNECTIONS=500`、`DB_READ_MAX_CONNECTIONS=500`、`SCHEDULER_CONCURRENCY`、`SCHEDULER_DB_POOL_SIZE=5`、`SCHEDULER_DB_MAX_OVERFLOW=5`。已有 `DB_READ_URL` 现在由 Compose 传入。两个环境模板和部署说明已同步。

主库预算为 Web 实例数 × worker 数 × 主连接池上限，加 scheduler 池及其他应用；副本预算按其半尺寸池单独计算。主库/读库 URL 指向同一数据库服务器时合并预算。达到 max_connections 的 80% 时警告。MySQL 默认 256M 保留为小环境兼容值，生产必须按模板选择档位并结合实际可用内存调整。

迁移 `111_capacity_read_indexes` 新增 7 个索引：订单大厅筛选/时间、订单时间/状态、服务发现筛选/时间、钱包类型/金额、钱包最新流水、订单流水类型/打手、售后订单/时间。上线前在维护窗口运行 `alembic upgrade head`；大表建索引的耗时和磁盘空间应由实际部署环境评估。

独立调度命令为 `python -m scripts.scheduler_worker`。恢复演练使用 `--profile restore-drill`，CI 显式启用。scheduler 指标仅在 Compose 内网 `9102` 暴露，沿用 `METRICS_TOKEN`；Prometheus 两个抓取任务需要配置同一 Bearer 凭据。

合并至 main 之前，必须先同步服务器外部安装的 `/usr/local/sbin/companion-deploy` 与 `/usr/local/libexec/companion-offsite-backup`。GitHub 工作流通过 SSH forced command 调用这些入口，不会自动更新其服务器副本。旧部署入口不启动 scheduler，而新版 Web 已关闭后台循环；因此代码以独立分支和草稿 PR 交付，服务器入口升级后再触发自动部署。

## 验证证据

本次使用仓库内已有的隔离 MySQL 和 Redis，所有 pytest schema 都为独立 `game_boosting_test_*`，临时目录和日志位于 `.test_tmp/`。容量 CLI 的 JSON 来自测试库，不代表生产规模。

- 前端全量：111 个文件、956 项通过；生产构建通过。
- 后端最新核心集合：73 项通过，覆盖所有八项任务的本地行为，包含真实 Redis Lua、满额并发、总线恢复、两层 savepoint、实际 scheduler 停止和重启指标，以及 Redis 代次键淘汰和恢复 profile 迁移。
- 后端资金与抢单扩展集合：78 项通过；实时通信扩展集合：68 项通过。
- 后端全量四分片：458 / 389 / 491 / 476 项通过，合计 1814 项。首次全量运行后补充的用例与修复由最新 73 项核心集合再次覆盖。首轮唯一失败为健康检查仍连接默认数据库；测试已绑定真实专用测试库，并增加数据库故障返回 503 的测试，整个相关分片重跑通过。
- 迁移从空测试库升级至 head、模型索引一致性检查、最新迁移回滚后再次升级均通过。
- 三种真实 Compose 配置（生产、dev 合并、restore profile）、部署与备份脚本 Bash 语法、后端 Ruff E9/F、`git diff --check` 均通过。
- 容量评估 CLI 运行并输出有效 JSON；归档/物理备份交付为设计，没有运行历史数据清理或云切换。

新增/更新后端测试包括 `test_cache_claim_remediation.py`、`test_ttl_cache.py`、`test_ws_bus_recovery.py`、`test_ws_expiry_and_revocation.py`、`test_background_worker.py`、`test_connection_budget.py`、`test_scheduler_compose.py`、`test_capacity_search.py`、`test_capacity_report.py`、`test_health.py`；前端新增 `notificationPolling.test.js` 并复用 chat 重连测试。

本地证据文件：`.test_tmp/capacity-full0-final.log`、`capacity-full1.log`、`capacity-full2.log`、`capacity-full3.log`、`capacity-final.log`、`capacity-frontend-tests.log`、`capacity-frontend-build.log`、`capacity-migrations.log`。生产容量与千人并发指标需要在实际环境另行采集。

提交前补充验证：`.test_tmp/publish-backend-final.log` 为最新 73 项核心集合；`publish-frontend-tests.log` 与 `publish-frontend-build.log` 再次验证 956 项和构建。`uuidpublish-green.log` 为代次淘汰修复后的 78 项资金回归，`restorepublish-tests.log` 为 7 项 Compose/实际 Bash 迁移契约测试。原部署入口已包含停止两类恢复容器及禁用重启的逻辑，本次补测试确认而没有重复修改运行逻辑。

提交后的 GitHub 容器 E2E 首轮暴露 CI 本地镜像配置遗漏：新增 scheduler 继承 `pull_policy: always`，试图从远端拉取本地标签 `gbp-backend:ci`。工作流现对 scheduler 与 backend/frontend 一样使用 `pull_policy: never`，并同步 Mailpit 内部中继；新增测试直接读取工作流生成的 override 再执行真实 Compose 渲染，整个 Compose/部署契约文件 8 项通过，见 `.test_tmp/publish-ci-regression.log`。GitHub 容器 E2E 最终结果以 PR 的 CI 状态为准。

GitHub 在 `63e6435` 的两轮真实容器 E2E 已通过，迁移、镜像备份恢复和前端也通过。Redis 模式的两个测试分片暴露五处旧断言仍要求满额返回 400，而新的 Redis 提示路径按 T5 返回 409。`test_accept_order_race.py` 与 `test_accept_preflight.py` 现先检查真实满额提示，再分别精确验证 Redis 409 与数据库 400，并保留满额文案和无名额副作用断言；专门验证 MySQL 竞争的用例同步预检或关闭提示，避免缓存命中时序干扰。两个文件在 memory/redis 模式分别为 6/21 项全部通过，日志为 `.test_tmp/racefix-*.log` 与 `preflightfix-*.log`。

本地未运行 Docker 容器 E2E 或生产压力测试，Compose 验证使用无需 daemon 的真实 CLI；GitHub CI 会执行真实容器 E2E。因此当前交付验证功能、安全边界与配置兼容性，不构成千人并发吞吐保证。真实部署时按 T8 文档演练物理恢复，并按监控数据扩容。
