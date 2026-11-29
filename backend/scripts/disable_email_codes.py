"""应急：关闭注册 / 登录邮箱验证码（SMTP 失效导致管理员也登不进去时使用）。

    docker compose exec backend python -m scripts.disable_email_codes

只关两个开关并清空「SMTP 已测试」状态，不删除 SMTP 配置；登录后台修好
邮件设置、重新测试发信，再把开关打开即可。
"""

import asyncio

from sqlalchemy import update

from app.db.session import async_session_factory
from app.models.site_setting import SiteSetting


async def main() -> None:
    async with async_session_factory() as session:
        result = await session.execute(
            update(SiteSetting).values(
                register_email_code_enabled=False,
                login_email_code_enabled=False,
                smtp_verified_at=None,
            )
        )
        await session.commit()
    print(f"已关闭邮箱验证码（更新 {result.rowcount} 行站点设置）")


if __name__ == "__main__":
    asyncio.run(main())
