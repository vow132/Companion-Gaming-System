# 历史资金只读核对

升级至包含 `101_finance_marketing_guards` 的数据库结构后，在后端目录或后端镜像内运行：

```sh
python -m scripts.audit_historical_finance --output historical-finance.csv
```

推荐通过环境变量 `AUDIT_DATABASE_URL` 配置独立的、仅有 `SELECT` 权限的 MySQL 账号。未设置时使用 `DB_READ_URL`，再回退至 `DB_URL`。脚本强制开启一致快照的 `READ ONLY` 事务，结束时回滚，不提供写库选项。

可按订单或 UTC 时间缩小范围：

```sh
python -m scripts.audit_historical_finance --order-id 123 --output order-123.csv
python -m scripts.audit_historical_finance --before 2026-12-06T00:00:00Z --output earlier-finance.csv
```

默认使用主键分页，避免全量加载。CSV 不覆盖已有文件，使用 UTF-8 BOM，并防止表格软件把内容解释为公式。报告仅包含数字标识、金额、状态、时间与固定说明；不查询或输出订单标题、昵称、邮箱、账号密码、联系方式、备注或密钥。

报告需要人工核对：

- `POSSIBLE_PARTIAL_AWARD_FEE`：实际服务费与订单费率快照不同。可能涉及旧部分净额裁定，也可能涉及当时有效的分成档位，不能仅凭差额判断。
- `MISSING_ORDER_INCOME`、`INCONSISTENT_SETTLEMENT_LEDGER`、`MISSING_OR_INVALID_FEE_SNAPSHOT`：账本或原费率信息不完整，不能据此推算退款金额。
- `UNALLOCATED_ESCROW_UNDETERMINED`：已完成订单仍有账本可见的未分配托管，不能把这个余额直接视为平台服务费或退款。
- `MISSING_INVITE_COUPON_LINK`、`INCOMPLETE_INVITE_COUPON_LINK`：旧邀请奖励缺少可靠的返利券关联。不能按用户名、时间或金额猜测并绑定券。

所有记录的 `certainty` 均为 `UNDETERMINED`。费率一致也不能证明当时是否明确裁定了净打款金额；需要全面核对时增加 `--include-consistent`。新脚本不生成“应退款金额”或“调账计划”。

确认原审核裁定、当时分成档位与双边流水后，由有权限的管理员手工处理，并填写原因保留审计记录。

旧入口 `python -m scripts.repair_service_fee_residue` 现在仅提供相同的只读 CSV 核对。其 `--apply` 已停用，退出码为 `2`，在连接数据库前终止，避免把应退本金自动结转为平台服务费。
