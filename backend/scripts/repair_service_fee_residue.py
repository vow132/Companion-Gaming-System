"""Deprecated entry point: historical finance is now exported for manual review.

The old price-minus-payment inference could mistake unawarded buyer principal
for platform fees. Automatic repair has been removed. Default execution is a
read-only CSV export compatible with --order-id; --apply fails before opening
any database connection. Use scripts.audit_historical_finance for new runs.
"""

import argparse
import asyncio
import sys

from scripts.audit_historical_finance import _utc_datetime, export


async def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="旧服务费修复入口仅提供只读对账，不再猜测或调账")
    parser.add_argument("--apply", action="store_true", help="已停用；不会连接数据库或修改任何资金")
    parser.add_argument("--order-id", type=int, default=None, help="仅核对指定订单")
    parser.add_argument("--output", default="-", help="新CSV文件路径，默认标准输出")
    parser.add_argument("--before", type=_utc_datetime, help="仅核对该UTC时间之前的记录")
    parser.add_argument("--include-consistent", action="store_true", help="也列出费率一致但原裁定类型不明的记录")
    args = parser.parse_args(argv)
    if args.apply:
        print("--apply 自动修复已停用：price-payment-fee 无法区分服务费与应退本金。"
              "请执行 python -m scripts.audit_historical_finance --output historical-finance.csv，"
              "核对原裁定后由管理员手工处理；本次未连接数据库、未修改账本。", file=sys.stderr)
        return 2
    args.page_size = 200
    print("旧入口已转为只读CSV对账；所有差额均须核对原裁定，禁止直接据此调账。", file=sys.stderr)
    try:
        count = await export(args)
    except Exception as exc:
        print(f"历史对账未完成（{type(exc).__name__}）；未修改账本。", file=sys.stderr)
        return 1
    print(f"只读对账完成：{count}条待复核记录；未修改账本。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
