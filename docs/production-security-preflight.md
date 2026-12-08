# 生产安全只读核验

GitHub 部署成功仅证明当前镜像发布与部署步骤成功。SSH 强制命令位于 checkout 外，更新仓库不会自动替换它。以下核验不更新服务器文件、不运行备份、不暂停容器、不吊销或轮换 COS 凭据。

1. 在已经审查的 checkout 生成脚本校验清单：`python scripts/production-preflight.py --manifest .`。保存 JSON 和对应 Git 提交。不能以服务器自身的脚本作为预期 hash。
2. 通过已授权的运维连接只读查看部署 SSH key 的 `authorized_keys` 中 `command=`，确定真正执行的文件路径。不要猜测路径，也不要使用仅允许 `deploy` / `backup` 的 CI key 请求任意 shell。若现有连接只允许这些动作，核验状态保持未知，使用已有获授权的运维连接。
3. 在临时目录放置检查脚本与步骤 1 的 manifest，使用实际路径运行：`sudo python3 production-preflight.py --deploy-command ACTUAL_FORCED_COMMAND --expected-manifest expected.json --expected-backup-fingerprint CONFIRMED_FINGERPRINT --legacy-cos-report signatures.json --cos-inventory cam-keys.json`。检查脚本仅在临时目录复制公钥环供 GPG 读取；不会在生产 keyring 创建 trustdb 或锁文件。
4. 必须检查实际强制命令、异地备份与 warm helper 的 SHA256、root 属主及不可被组/其他人写入；`backup-recipient` 必须为 root:600，`backup-keyring` 为 root:700。指纹应与备份持有人离线保存的私钥身份一致。服务器仅保存公钥；存在私钥材料即失败。未取得独立确认的指纹，报告为 `UNKNOWN`，不能把 recipient 文件与自身匹配当作身份验证。
5. 从实际 backend 容器读取已知签名元数据：`docker exec -i ACTUAL_BACKEND_CONTAINER python - < scripts/cos-signature-preflight.py > signatures.json`。代码使用只读事务，输出 SecretId 的 SHA256、数量与最晚到期时间，不输出完整签名 URL、SecretKey、数据库连接信息或对象路径。它只覆盖签名缓存中仍有记录的能力，不能证明未记录链接已经失效。
6. 使用 Tencent Cloud CAM 控制台 / 已授权的 `ListAccessKeys` 只读查询，取得当前凭据状态。`cam-keys.json` 格式为 `{"observed_at":"UTC_TIMESTAMP","keys":[{"secret_id":"PUBLIC_SECRET_ID","status":"Active|Inactive"}],"old_key_id_hashes":["CONFIRMED_OLD_SECRET_ID_SHA256"]}`。只使用最近一小时的查询结果；这是人工提供的云端证据，不是检查脚本自行认证的云端响应。已删除且查询中缺失的旧 key 需要另外取得明确的删除证据，缺失不能自动视作已禁用。
7. 有旧长期签名且对应 key 仍 Active，标记失败；缺少云端证据标记未知。新代码的五分钟有效期不会撤销此前已发出的七天签名。凭据轮换与服务器强制脚本覆盖属于单独的运维变更，应在取得实际 hash、指纹、旧 key 状态后制定可核对的变更方案，不能由此只读检查自动执行。

检查退出码为 0 表示提供的全部核验项通过，2 表示失败或证据不完整。报告中的 `UNKNOWN` 必须原样保留。核验不能读取或打印 `.env` 内容、SecretKey、签名 URL 或 SSH 私钥。

WebSocket 不再按每条连接周期查询 User 与 UserSession。握手校验会话与 JWT，连接在两者最早截止时间通过本地单次定时器结束；重登、登出、改密、管理员停用和岗位变化通过 Redis 广播撤销连接。每个 worker 另以 30 秒一轮、每批最多 500 个不同 SID 的一次联合查询核验已验证连接身份，兜住单侧发布失败等丢事件情形；空连接不查库，心跳和本地到期定时器不查库。SQL 核验失败关闭本 worker 连接。Redis 订阅或在线心跳失效时，当前 worker 拆除连接，订阅恢复后重新握手。未配置 Redis 的模式仅适用于单 worker；所有模式都保留严格到期上限。详见 [WebSocket 校验契约](operations/websocket-session-validation.md)。
