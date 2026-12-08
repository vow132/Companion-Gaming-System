# 生产脚本、备份公钥与 COS 只读预检

本流程提供可核对的实际 hash、权限与公钥身份，并导出已知旧 COS 签名的身份哈希和最晚到期时间。它不部署、不运行备份、不暂停容器、不导入密钥、不修改生产文件、不轮换或吊销 CAM 密钥。唯一的临时文件操作是把公钥环复制到自动清理的临时目录，避免 GPG 在生产 keyring 写 trustdb 或锁文件。

## 本地准备

在经过审查的 checkout 生成 SHA256 清单，并保存该 checkout 的 Git 提交与是否含未提交改动。清单必须来自审查者的文件，不能取生产服务器的文件作为预期值。

```sh
python scripts/production-preflight.py --manifest . > expected.json
```

清单格式固定为：

```json
{
  "version": 1,
  "algorithm": "sha256",
  "scripts": {
    "deploy-production.sh": "64位小写十六进制SHA256",
    "offsite-backup.sh": "64位小写十六进制SHA256",
    "warm-production-layers.py": "64位小写十六进制SHA256"
  }
}
```

SHA256 比较的是完整文件字节，包括换行。审查后不要重新格式化待安装脚本；若安装过程转换换行，应先审查其转换后的字节并重新生成清单。

确认有获授权的服务器运维连接。只读查看实际部署 SSH key 对应的 `authorized_keys` 中 `command=` 路径，不在报告中复制完整 SSH key。部署 CI key 仅允许 `deploy` / `warm` / `backup`，不能用它请求任意 shell，也不能通过触发部署或备份来冒充只读核验。未提供运维连接时，生产核验状态为 `UNKNOWN`。

独立联系备份私钥持有人核对完整 OpenPGP 指纹。现有 `offsite-backup.sh` 使用 GPG，`backup-recipient` 保存 40 位大写十六进制主密钥 fingerprint；它不是 age recipient 文本的哈希。不能仅根据服务器 recipient 与服务器 keyring 互相匹配就确认备份身份。

## 主机预检接口

主机检查需要 POSIX（Linux）权限语义与 Python 3.10 或更新版本。代码和 JSON 证据可放在本次检查的临时工作目录；不覆盖 `/usr/local/libexec` 或 `/opt` 下的实际文件。预检脚本在该目录读取证据，检查以下固定部署契约：

| 检查对象 | 预期条件 |
| --- | --- |
| `--deploy-command` | 从实际 SSH 配置确认的强制命令绝对路径；对应 `deploy-production.sh` 的审查 hash |
| `/usr/local/libexec/companion-offsite-backup` | 对应 `offsite-backup.sh` 的审查 hash |
| `/usr/local/libexec/companion-warm-layers` | 对应 `warm-production-layers.py` 的审查 hash |
| `/opt/companion-gaming-system` | root 所有的普通目录，不允许组或其他用户写入 |
| `backup-recipient` | 普通文件，root 所有，权限恰为 `600`，完整 GPG fingerprint 与独立确认值匹配 |
| `backup-keyring` | 普通目录，root 所有，权限恰为 `700`，包含对应可用加密公钥，且无私钥材料 |

三个已安装脚本及其父目录必须 root 所有、不允许组或其他用户写入且不是符号链接。公钥检查仅复制 `pubring.kbx` / `pubring.gpg`，使用 root 所有的 `/usr/bin/gpg` 和 `--no-options --no-autostart --list-keys`，拒绝已撤销、已过期、缺少可用加密能力的密钥。`private-keys-v1.d` 中存在条目或 `secring.gpg` 中存在内容即失败。

```sh
sudo python3 production-preflight.py \
  --deploy-command ACTUAL_FORCED_COMMAND_ABSOLUTE_PATH \
  --expected-manifest expected.json \
  --expected-backup-fingerprint CONFIRMED_40_HEX_GPG_FINGERPRINT \
  --legacy-cos-report signatures.json \
  --cos-inventory cam-keys.json
```

`--base` 仅用于本地隔离验证或经确认的不同生产目录；默认值为 `/opt/companion-gaming-system`。脚本不能自行发现运维 SSH 身份，也不会连接服务器。

## COS 签名与 CAM 证据

在确认的 backend 容器执行：

```sh
docker exec -i ACTUAL_BACKEND_CONTAINER python - < scripts/cos-signature-preflight.py > signatures.json
```

导出器先执行 `SET SESSION TRANSACTION READ ONLY`，随后仅查询 `site_settings` 的存储模式与 SecretId，以及 `signed_url_cache` 的对象 key 与 URL。它不查询 SecretKey。它流式检查仍保留的缓存行，以 URL 的 `q-sign-time` 实际签名结束时间为准；即便缓存 `expire_at` 后来缩短，仍会识别已签发的长有效期链接。

JSON `status=OBSERVED` 只表示读取成功。输出包括 `current_key_id_hash` 和每个身份的 `key_id_hash`（SecretId 的 SHA256）、`known_private_capabilities`、`legacy_long_lived`（检查时有效期仍超过五分钟的数量）、`max_expires_at`（Unix 秒）及 `max_expires_at_utc`。不输出完整 URL、对象路径、签名、SecretId 明文、SecretKey 或数据库地址。无法解析的私有签名计入 `unparsed_private_records`；证据不完整时不能给旧凭据判定通过。

从 Tencent Cloud CAM 控制台或获授权的 `ListAccessKeys` 只读查询获取当前状态，使用以下人工提供的证据格式：

```json
{
  "observed_at": "2026-12-06T01:00:00+00:00",
  "keys": [{"secret_id": "PUBLIC_SECRET_ID", "status": "Active"}],
  "old_key_id_hashes": ["独立确认的旧SecretId的64位SHA256"]
}
```

两份 COS 证据都必须在最近一小时内采集，并使用带时区的时间。`old_key_id_hashes` 必须明确提供；即便签名缓存已清空，也应核对独立确认的历史凭据。旧身份仍 Active 为 `FAIL`，明确 Inactive 可通过该项；缺失的旧身份、冲突或不认识的状态、过期证据均为 `UNKNOWN`。已删除身份在列表中缺失不能自动视作已撤销，需要单独取得删除证据。此 JSON 是操作人员提供的云端查询结果，预检脚本不把它当作自行认证的 CAM 响应。

## 输出与后续动作

主机报告含 `version=1`、`observed_at`、总体 `status` 与逐项 `checks`。hash 项包含 `installed_path`、`expected_sha256`、安全可读时的 `actual_sha256`。退出码 `0` 仅表示提供的所有检查项通过，`2` 表示失败或证据不足。保留 `UNKNOWN`，不能将其改写为“已轮换”“已撤销”或“服务器已更新”。

预检不读取或打印 `.env`、SSH 私钥或备份私钥。五分钟的新签名 TTL 不会撤销以前签发的七天 URL。需要替换已安装脚本或轮换凭据时，先据本报告制定具体变更与恢复方案，再按单独授权执行。

本地测试无需连接 MySQL，也不会加载测试数据库重置 fixture：

```sh
cd backend
python -m pytest --noconftest tests/test_production_preflight.py -q
```
