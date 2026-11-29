# 陪玩与游戏代练平台

面向老板、打手和运营管理员的中文订单平台。老板可以从商城选购服务，也可以发布自定义订单。打手在大厅接单、提交交付凭证，管理员处理派单、争议、售后和提现批次。

![接单大厅桌面端截图](docs/listing-assets/screenshots/03_hall_desktop.png)

| 角色 | 常用功能 |
| --- | --- |
| 老板 | 商品与规格、指定达人、优惠券、托管支付、订单确认、评价和售后 |
| 打手 | 大厅抢单、多人单名额、订单聊天、交付、保证金、钱包和提现 |
| 管理员 | 商品与用户管理、服务费和分成、财务报表、提现回执、存储、备份和审计 |

后端采用 Python 3.13、FastAPI、异步 SQLAlchemy 和 Alembic。前端采用 Vue 3、Pinia 和 Vite。生产栈使用 MySQL 8.4、Redis 和 Nginx。文件支持本地卷与腾讯云 COS。AI 需求分析、邮件验证码、Web Push 和支付网关按需配置。

## 从源码启动

以下命令在仓库根目录运行，需要 Docker Compose v2、Bash 和 Python 3。Windows 可以在 WSL 中运行这组命令。

```bash
./scripts/init-env.sh
```

脚本会生成权限为 600 的 `.env` 并显示初始管理员密码。设置 `DEFAULT_ADMIN_EMAIL` 为可用邮箱，`BACKEND_CORS_ORIGINS` 为浏览器实际访问的地址（包含协议和非默认端口）。本机试用可设 `FRONTEND_PORT=8080`、`BACKEND_CORS_ORIGINS=http://127.0.0.1:8080`。单独备份 `.env`，已有数据的站点需要保留原有 `DATA_ENCRYPTION_KEYS`。

```bash
docker build --target production -t gbp-backend:local ./backend
docker build --target production -t gbp-frontend:local ./frontend
export BACKEND_IMAGE=gbp-backend:local FRONTEND_IMAGE=gbp-frontend:local
docker compose up -d --wait
docker compose ps
```

按上述端口设置打开 [本机站点](http://127.0.0.1:8080)。后端启动时执行数据库迁移，用初始化信息登录管理员账户。若希望后续命令继续使用本地镜像，可把上述两个镜像名写入 `.env`。

## 使用已发布镜像部署

1. 从通过 CI 的同一提交选择前后端镜像，在 `.env` 中设置 `BACKEND_IMAGE` 和 `FRONTEND_IMAGE` 为对应的 `ghcr.io/vow132/game-boosting-platform-{backend,frontend}:sha-<完整提交号>`。私有包先使用有读取包权限的账户登录 GHCR。
2. 执行 `docker compose pull && docker compose up -d --wait`。前端端口绑定在宿主机回环地址。公网域名应通过支持 WebSocket 的 HTTPS 反向代理转发至该端口。
3. 通过 `docker compose logs --tail=100 backend frontend` 查看启动情况。后端容器内的 `/health` 探测数据库，前端的 `/nginx-health` 仅检查 Nginx。
4. 在后台配置业务项。支付回调使用 `BACKEND_CORS_ORIGINS` 中的可信来源，未匹配时选首个具体地址。请把外网 HTTPS 站点放在首位，并与网关签约配置核对。使用 COS 时保持桶私有，为历史公开素材配置 CDN 时限制可读取的对象前缀。在部署环境中配置独立私有备份桶的 `BACKUP_COS_BUCKET`、`BACKUP_COS_REGION`、`BACKUP_COS_SECRET_ID`、`BACKUP_COS_SECRET_KEY`。恢复历史备份时需要保留原媒体桶及其读取权限。内部邮件中继可在部署环境显式设置 `SMTP_INTERNAL_RELAY=主机名:端口`。

升级前先保存数据库备份、上传卷和加密密钥，记录当前两个镜像标签。升级后核验 `docker compose exec backend alembic current`、登录、订单详情和钱包流水。已有负余额的钱包会阻断资金约束迁移，应先按流水对账。旧提现批次缺少历史导出标记，升级后按已导出处理，仍可导入回执。数据库迁移与镜像版本需配套回滚。

```bash
# 在维护容器中验证最近一次成功的 COS 备份
docker compose run --rm restore-drill python -m scripts.verify_backup_restore
# 启用 Prometheus（宿主机回环端口默认 9090）
docker compose --profile monitoring up -d prometheus
```

部署会建立只读备份核对账号与独立的 MySQL 演练实例。演练库仅使用容器间共享的 Unix 套接字，每次导入单独的临时库。任务失败计入错误指标，最近通过时间由 `backup_restore_last_success_timestamp_seconds` 暴露。

完整的审查对应关系及旧钱包、提现批次、备份的处理方式见[审查修复与升级说明](docs/AUDIT.md)。

## 开发与测试

前端使用 Node.js 22。在 `frontend/` 运行 `npm ci`、`npm test` 和 `npm run build`。开发环境支持 `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build`，宿主机通过回环地址访问 Vite（3000）和开发数据库（3306）。调试模式下可经 Vite 代理访问 `/api/v1/docs`。

后端在 `backend/` 安装 `requirements-dev.txt`。给测试进程设置 `DB_URL` 和 `SECRET_KEY`，使用独立的 MySQL 实例。pytest 会创建、重置并清理 `game_boosting_test`，需要该库的建表及数据写入权限。Redis 集成测试另外设置 `TEST_REDIS_URL` 指向专用测试库。

```bash
python -m ruff check app scripts --select E9,F
python -m alembic upgrade head
python -m scripts.check_schema_indexes
python -m pytest -q
```

GitHub Actions 检查后端、迁移、前端以及 Compose 端到端流程。只有 `main` 推送的检查全部通过，才会发布 GHCR 镜像。[工作流](.github/workflows/ci.yml)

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
