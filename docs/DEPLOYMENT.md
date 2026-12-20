# 部署、运维与开发说明

> 本文档说明已获书面授权后的部署、自动发布、加密备份与本地开发测试步骤。产品功能与界面示例请返回 [README.md](../README.md)。

**使用本项目源码，须事先取得 vow132 的书面授权。** 下载后用于个人学习、内部测试、二次开发、部署运营或转售，均须申请。请在本仓库说明用途和使用范围，商务细节可私下沟通。[申请源码授权](https://github.com/vow132/Companion-Gaming-System/issues/new?template=license-request.md) · [完整授权条款](LICENSE)

## 三个角色怎样完成一单

| 角色 | 常用入口 | 在一笔订单中可以做什么 |
| --- | --- | --- |
| 老板 | 商城 `/`、我的订单 `/me/orders` | 挑选服务和规格，按需指定达人、使用优惠券，确认实付金额。交付后查看凭证、验收、评价或申请售后。 |
| 打手 | 订单大厅 `/hall`、钱包 `/wallet` | 查看可接订单与多人单剩余名额，接单后通过订单聊天沟通，提交交付凭证，在钱包查看结算、保证金和提现进度。 |
| 管理员 | 管理后台 `/admin` | 配置商品、接单权限和服务费，处理改派与争议。财务人员可汇总提现申请、导出打款批次，再导入渠道回执逐笔核对。 |

## 授权后的部署

首次部署需要 Docker Compose v2、Bash 和 Python 3。下列命令从仓库根目录运行，Windows 用户可以在已连接 Docker 的 WSL 环境中执行。

后端采用 Python 3.13、FastAPI、异步 SQLAlchemy 和 Alembic。前端采用 Vue 3、Pinia 和 Vite。生产栈使用 MySQL 8.4、Redis 和 Nginx。文件支持本地卷与腾讯云 COS。AI 需求分析、邮件验证码、Web Push 和支付网关按需配置。

### 首次配置

```bash
./scripts/init-env.sh
```

脚本会生成权限为 600 的 `.env` 并显示初始管理员密码。设置 `DEFAULT_ADMIN_EMAIL` 为可用邮箱，`BACKEND_CORS_ORIGINS` 为浏览器实际访问的地址，包含协议和非默认端口。本机试用可设 `FRONTEND_PORT=8080`、`BACKEND_CORS_ORIGINS=http://127.0.0.1:8080`。单独备份 `.env`，已有数据的站点需要保留原有 `DATA_ENCRYPTION_KEYS`。以下两种启动方式任选其一。

### 使用已发布的镜像

| 包说明 | 部署变量 | GHCR 镜像地址 |
| --- | --- | --- |
| Companion Gaming System-前端 | `FRONTEND_IMAGE` | `ghcr.io/vow132/companion-gaming-system-frontend` |
| Companion Gaming System-后端 | `BACKEND_IMAGE` | `ghcr.io/vow132/companion-gaming-system-backend` |

已有部署如果在 `.env` 或服务器环境变量中指定了旧镜像地址，请在下次拉取前替换为上表的地址，并选用新包已发布的标签。

1. 在 `.env` 中设置 `BACKEND_IMAGE` 和 `FRONTEND_IMAGE`。两个地址都追加同一次发布的 `:sha-<完整提交号>` 标签。已获得包读取权限的账号可先运行 `docker login ghcr.io`。
2. 执行 `docker compose pull && docker compose up -d --wait`。后端启动时执行数据库迁移。按上述本机端口配置打开[俱乐部首页](http://127.0.0.1:8080)，使用初始化信息登录管理员账户。
3. 执行 `docker compose ps` 查看服务状态，或用 `docker compose logs --tail=100 backend scheduler frontend` 查看启动日志。后端容器的 `/health` 会探测数据库，前端的 `/nginx-health` 检查 Nginx。

### 从源码构建镜像

```bash
docker build --target production -t gbp-backend:local ./backend
docker build --target production -t gbp-frontend:local ./frontend
export BACKEND_IMAGE=gbp-backend:local FRONTEND_IMAGE=gbp-frontend:local
docker compose pull db redis
docker compose up -d --pull never --wait
docker compose ps
```

用浏览器打开同一个[俱乐部首页](http://127.0.0.1:8080)。再次使用本地镜像启动时，保留 `--pull never`，并确保这两个镜像名仍在当前终端或 `.env` 中生效。

### 对外服务与升级

- **站点和支付。** 前端端口绑定在宿主机回环地址。使用支持 WebSocket 的 HTTPS 反向代理提供公网访问。支付回调从 `BACKEND_CORS_ORIGINS` 选择可信来源，未匹配时取首个具体地址。将外网 HTTPS 站点放在首位，并与支付网关配置核对。
- **文件与备份。** 媒体桶保持私有，为历史公开素材配置 CDN 时限制可读取的对象前缀。数据库备份使用独立私有桶，通过 `BACKUP_COS_BUCKET`、`BACKUP_COS_REGION`、`BACKUP_COS_SECRET_ID`、`BACKUP_COS_SECRET_KEY` 配置。恢复历史备份需要保留原媒体桶及其读取权限。
- **COS 暂存清理。** 媒体凭据需允许读取桶版本控制状态、列出 `staging/` 对象及其版本，并删除该前缀下的对象版本。版本控制已启用或暂停、或无法确认状态时，图片上传自动使用服务端校验路径。清理任务逐个删除过期暂存版本和删除标记，失败会重试，清空前保留对应暂存配额。迁移 `099` 会保存版本清单的双游标。
- **邮件。** 使用内部 SMTP 中继时，可在部署环境中显式设置 `SMTP_INTERNAL_RELAY=主机名:端口`。

升级前先保存数据库备份、上传卷和加密密钥，记录当前两个镜像标签。升级后核验 `docker compose exec backend alembic current`、登录、订单详情和钱包流水。已有负余额的钱包会阻断资金约束迁移，应先按流水对账。旧提现批次缺少历史导出标记，升级后按已导出处理，仍可导入回执。数据库迁移与镜像版本需配套回滚。

```bash
# 在维护容器中验证最近一次成功的 COS 备份
docker compose --profile restore-drill run --rm restore-drill python -m scripts.verify_backup_restore
# 启用 Prometheus（宿主机回环端口默认 9090）
docker compose --profile monitoring up -d prometheus
```

恢复演练属于可选 `restore-drill` profile，默认启动仅包含生产 MySQL、Redis、Web、独立 scheduler 和前端。显式启用该 profile 后才会建立只读备份核对账号与独立的 MySQL 演练实例。演练库仅使用容器间共享的 Unix 套接字，每次导入单独的临时库。任务失败计入错误指标，最近通过时间由 `backup_restore_last_success_timestamp_seconds` 暴露。

完整的审查对应关系及旧钱包、提现批次、备份的处理方式见[审查修复与升级说明](docs/AUDIT.md)。

### 后台任务与资源预算

Compose 中 Web 固定 `ENABLE_BACKGROUND_TASKS=false`，独立 `scheduler` 通过 `python -m scripts.scheduler_worker` 执行定时任务；不通过 Compose 的单进程部署保留 `ENABLE_BACKGROUND_TASKS=true` 默认兼容模式。每个任务仍使用 MySQL `run_exclusive` 分布式锁，SIGTERM 会先取消所有任务、释放锁并关闭 Redis 和连接池。scheduler 使用单独的 5+5 小连接池；其 15 秒心跳用于容器健康检查。后台任务指标由仅内网的 `scheduler:9102/metrics` 提供，并沿用 `METRICS_TOKEN` 校验；启用 Prometheus 时在 backend 和 scheduler 两个抓取任务配置相同的 Bearer 凭据。发布前备份及异地一致性快照会同时停止或暂停 Web 与 scheduler。

无人接单提醒仍每 60 秒检查；近 30 天用户异常率由独立慢周期任务计算，`RISK_METRICS_SCAN_INTERVAL_SECONDS=600` 默认每 10 分钟扫描。两类扫描只对自身类别的提醒做恢复判断，避免轻量扫描误清理用户风险。配置 `DB_READ_URL` 后，风险聚合走只读副本，阈值一致性检查、预警写入和资金操作仍走主库。

| 同机起始档位 | MySQL Buffer Pool | Web workers | 每个 Web 池/overflow | Redis上限 |
| --- | --- | --- | --- | --- |
| 4C8G | 3G | 2 | 10 / 5 | 256mb |
| 8C16G | 6G | 4 | 15 / 5 | 512mb |

上述是调优起点，需预留容器、操作系统、备份和文件缓存空间；小内存与 CI 的 256M 默认值保持兼容。主库连接预算为 `WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + SCHEDULER_CONCURRENCY × (SCHEDULER_DB_POOL_SIZE + SCHEDULER_DB_MAX_OVERFLOW)`。只读池使用 `max(2, pool_size // 2) + max_overflow`，独立数据库服务器按 `DB_READ_MAX_CONNECTIONS` 分别预算；读写 URL 指向同一服务器时合并预算。多台后端须累加所有实例的池容量，留至少 20% 的运维余量。启动日志在估算容量达到上限的 80% 时告警，`MYSQL_MAX_CONNECTIONS` 应与实际数据库参数一致。

### GitHub 自动部署

当前已接入的服务器用于演示，尚未正式投入商业运营。GitHub 环境名 `production` 和变量 `PRODUCTION_DEPLOY_ENABLED` 是现有 CD 的配置名称；Actions 使用该环境内已有的部署 Secrets 更新演示站，无需为每次部署重新提供 SSH 信息。

推送到 `main` 后，GitHub Actions 先运行测试并发布前后端私有镜像，再用这次发布的两个镜像摘要更新服务器。部署完成前，工作流会检查容器健康状态，并通过前端访问游戏目录，确认数据库查询可以返回。

本轮引入独立 scheduler，合并或推送到会触发自动部署的 `main` 前，必须先将新版 `scripts/deploy-production.sh` 安装到服务器的 `/usr/local/sbin/companion-deploy`，并将新版 `scripts/offsite-backup.sh` 安装到 `/usr/local/libexec/companion-offsite-backup`，两者均保持 root 属主与 `700` 权限。GitHub 工作流调用服务器已安装的脚本，不会自动替换它们。旧部署入口只启动 Web 与前端，而新版 Web 已关闭定时任务，遗漏 scheduler 会使后台任务停摆；旧备份入口也不会暂停 scheduler，不能保证数据库和本地附件快照一致。

先更新服务器脚本并核对版本，再合并本轮代码；部署完成后确认 `docker compose ps scheduler` 健康，检查其任务日志。`BACKUP_RESTORE_ENABLED=false` 时，部署入口会按固定 Compose 项目停止旧的恢复演练容器及其 MySQL 并禁用自动重启，保留恢复卷；`warm` 预热模式不停止任何服务。服务器脚本尚未更新时，可先提交功能分支或草稿 PR，待升级完成后再进入自动部署分支。

首次接入服务器时，安装 Docker Engine、Compose 插件、Bash、curl 和 Python 3。以 root 创建 `/opt/companion-gaming-system`，将已初始化的生产 `.env` 放在该目录下，设置权限为 `600`。已有站点应先核对原 Compose 项目名和数据卷。CD 使用的项目名为 `companion-gaming-system`。

1. 将本仓库的 `scripts/deploy-production.sh` 安装到服务器的 `/usr/local/sbin/companion-deploy`，属主为 root，权限为 `700`。为 GitHub 单独生成 SSH 密钥。在 root 的 `authorized_keys` 中，仅给这把公钥添加前缀 `restrict,command="/usr/local/sbin/companion-deploy"`。部署入口脚本变更时，需同步更新服务器上的副本。
2. 在仓库的 GitHub 环境 `production` 中仅允许 `main` 部署。将 `DEPLOY_HOST`、`DEPLOY_PORT`、`DEPLOY_USER`、`DEPLOY_SSH_KEY` 和 `DEPLOY_KNOWN_HOSTS` 写入该环境的 Secrets。最后一项使用经云控制台核对的 SSH 主机公钥记录；SSH 私钥仅用于触发受限的发布命令。拉取私有镜像使用当次工作流的短期令牌。
3. 服务器准备就绪后，将仓库 Actions 变量 `PRODUCTION_DEPLOY_ENABLED` 设为 `true`。在 Actions 的 **Deploy production** 作业查看结果。重跑当前 `main` 的失败作业可以重试发布。

服务器直连 GHCR 较慢时，可将 `scripts/warm-production-layers.py` 安装为 root 拥有的 `/usr/local/libexec/companion-warm-layers`，权限设为 `700`，再将仓库变量 `PRODUCTION_STREAM_LAYERS` 设为 `true`。使用 containerd 镜像存储的 Linux amd64 服务器可通过同一条部署 SSH 连接接收缺失的镜像层。两端根据 GHCR 发布清单核对摘要和字节数，已缓存的层会跳过。

服务器上的 `/opt/companion-gaming-system/current` 指向最近开始迁移的版本。进入该目录运行 `docker compose ps` 可查看服务状态。每次发布的日志保存在同级 `logs/`。升级已有实例前会将数据库、上传文件和生产配置保存到 `backups/`，请将重要备份另外保存到受限的异地存储。

自动部署入口默认 `BACKUP_RESTORE_ENABLED=false`，停用常驻恢复演练程序及其独立 MySQL；部署前的备份仍会执行。需要定期恢复演练时，将此值改为 `true` 并重新部署，或在独立备份机启用 `restore-drill` profile。已显式设置为 `true` 的现有环境会保留该选择。

### 加密异地备份

`Encrypted offsite backup` 工作流每天北京时间 03:30 运行，也支持在 Actions 手动触发。它通过受限 SSH 命令 `backup` 获取 OpenPGP 加密的数据库、上传文件、生产配置和版本清单。复制数据库和文件期间会短暂暂停应用，随后立即恢复，以保持两者一致。此流程要求本地媒体模式；切到 COS 前需配置对象存储独立复制或备份，工作流在 COS 模式下会报错。工作流验证解密、数据库校验和及压缩文件完整性后，将加密文件保留 14 天。定时任务可能受 GitHub 调度延迟、Actions 用量和仓库停用影响，请关注失败通知并定期检查成功记录。

接入时，将 `scripts/offsite-backup.sh` 安装为 root 拥有、权限 `700` 的 `/usr/local/libexec/companion-offsite-backup`，并同步安装新版部署入口。服务器需有 GnuPG。只将备份公钥导入 `/opt/companion-gaming-system/backup-keyring`（root、`700`），将完整公钥指纹写入同目录的 `backup-recipient` 文件（root、`600`）。将可导出的备份私钥写入 GitHub 的 `production` 环境 Secret `BACKUP_GPG_PRIVATE_KEY`，另行保管离线副本，再启用仓库变量 `OFFSITE_BACKUP_ENABLED=true`。工作流沿用部署用 SSH Secrets，服务器仅持有加密公钥。

恢复时下载对应 Actions 的加密备份及 `SHA256SUMS`，核对校验和，使用备份私钥解密，并先在独立环境恢复数据库和上传文件。生产配置含数据解密密钥，应与数据库一起受限保存。工作流的解密校验覆盖文件完整性，完整数据库恢复演练仍需单独执行。

## 开发与测试

本轮扩容改造、配置与验证结果见 [高并发整改交付记录](operations/capacity-remediation.md)。托管 MySQL 物理快照、PITR、历史数据归档和游标分页的后续部署方案见 [扩容与归档方案](operations/capacity-and-archival.md)。

前端使用 Node.js 22。在 `frontend/` 运行 `npm ci`、`npm test` 和 `npm run build`。需要联调时，按上面的源码方式构建本地后端镜像，准备好独立的开发环境配置，再在根目录运行以下命令。Vite 默认在宿主机回环地址的 3000 端口提供热更新，调试文档位于 `/api/v1/docs`，开发数据库使用回环地址的 3306 端口。

```bash
export BACKEND_IMAGE=gbp-backend:local
docker compose -f docker-compose.yml -f docker-compose.dev.yml pull db redis frontend-dev
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --pull never frontend-dev
```

后端在 `backend/` 安装 `requirements-dev.txt`。为测试进程设置 `SECRET_KEY`，并将 `DB_URL` 指向独立的 MySQL 实例。迁移和索引检查针对 `DB_URL` 中指定的库，pytest 在同一实例的 `game_boosting_test` 中建表、重置数据并在结束时删表。可预建测试库并授予测试账号所需权限，或提供测试实例的 `MYSQL_ROOT_PASSWORD` 供测试程序建库授权。要按 CI 的 Redis 模式运行整套测试，请设置 `TEST_SHARED_STATE=redis`，并将 `TEST_REDIS_URL` 指向可清空的专用 Redis 测试库。

```bash
python -m ruff check app scripts --select E9,F
python -m alembic upgrade head
python -m scripts.check_schema_indexes
python -m pytest -q
```

GitHub Actions 检查后端、迁移、前端及 Compose 端到端流程。三角色浏览器测试覆盖老板下单、打手接单与交付、老板验收、打手申请提现及管理员查看打款批次。只有 `main` 推送的检查全部通过，才会发布 GHCR 镜像。[工作流](.github/workflows/ci.yml) · [三角色测试脚本](scripts/e2e_role_browser.py)

## 仓库导航

| 路径 | 用途 |
| --- | --- |
| [backend/app](backend/app) | API、数据模型和业务服务 |
| [backend/alembic](backend/alembic) | 数据库结构迁移 |
| [frontend/src](frontend/src) | 老板端、大厅与管理端 |
| [部署配置示例](.env.example) | 环境变量和密钥轮换说明 |
| [docker/monitoring](docker/monitoring) | 监控抓取和告警规则 |
| [设计说明](docs/DESIGN.md) · [路线图](docs/ROADMAP.md) · [界面截图](docs/listing-assets/README.md) | 产品设计与界面资料 |
| [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md) | 提交变更与报告问题 |
| [源码授权条款](LICENSE) · [在本仓库申请授权](https://github.com/vow132/Companion-Gaming-System/issues/new?template=license-request.md) | 申请学习、测试、部署、二次开发或商业使用权限 |
