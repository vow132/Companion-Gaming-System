"""Exercise a paid order and withdrawal with separate browsers on the disposable QA stack."""

import re
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import async_playwright, expect


async def check_role_journey(client, base, admin_headers, admin_account, boss_account, booster_account):
    if urlsplit(base).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Role fixtures require a loopback test stack")
    api = base + "/api/v1"
    title = f"云端验收体验局 {uuid4().hex[:8]}"
    product = await client.post(
        api + "/admin/products", headers=admin_headers,
        json={"title": title, "skus": [{"name": "体验局", "price": "10.00"}]},
    )
    product.raise_for_status()
    for uid, _, _ in (boss_account, booster_account):
        funded = await client.post(
            f"{api}/admin/wallets/{uid}/adjust", headers=admin_headers,
            json={"amount": "60.00", "reason": "独立验收测试"},
        )
        funded.raise_for_status()

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            async def login(email, password, width):
                context = await browser.new_context(viewport={"width": width, "height": 870})
                async def local_only(route):
                    if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost", None}:
                        await route.continue_()
                    else:
                        await route.abort()

                await context.route("**/*", local_only)
                page = await context.new_page()
                await page.goto(base + "/login")
                await page.locator("input[type=email]").fill(email)
                await page.locator("input[type=password]").fill(password)
                await page.locator("button[type=submit]").click()
                await page.wait_for_url(lambda url: "/login" not in url)
                return page

            boss = await login(*boss_account[1:], 390)
            booster = await login(*booster_account[1:], 390)
            admin = await login(*admin_account, 1440)

            await boss.goto(f"{base}/checkout/{product.json()['id']}")
            await boss.get_by_placeholder(re.compile("游戏 ID")).fill("合成验收账号")
            await boss.get_by_role("button", name="确认支付", exact=True).click()
            await boss.wait_for_url(lambda url: re.fullmatch(r"/orders/\d+", urlsplit(url).path) is not None)
            order_url = base + urlsplit(boss.url).path
            print("PASS browser: boss checkout", flush=True)

            await booster.goto(base + "/booster-desk")
            await booster.get_by_text(title, exact=True).click()
            await booster.get_by_role("button", name="保存可接服务").click()
            await expect(booster.get_by_text("可接服务已更新")).to_be_visible()
            await booster.goto(base + "/hall")
            await expect(booster.get_by_text(re.compile(title)).first).to_be_visible()
            print("PASS browser: booster hall", flush=True)
            await booster.goto(order_url)
            await booster.get_by_role("button", name="接手订单", exact=True).first.click()
            dialog = booster.get_by_role("dialog", name="接手订单")
            await dialog.locator("button.btn-primary").click()
            await booster.get_by_role("button", name="提交结单", exact=True).first.click()
            dialog = booster.get_by_role("dialog", name="提交结单")
            await dialog.locator("textarea").fill("合成测试服务已完成")
            await dialog.get_by_role("button", name="提交结单", exact=True).click()
            await expect(dialog).to_be_hidden()

            print("PASS browser: booster delivery", flush=True)
            await boss.goto(order_url)
            await boss.get_by_role("button", name="通过审核", exact=True).first.click()
            dialog = boss.get_by_role("dialog", name="通过审核")
            await dialog.get_by_role("button", name="确认通过审核", exact=True).click()
            await expect(dialog).to_be_hidden()

            print("PASS browser: boss review", flush=True)
            await booster.goto(base + "/wallet")
            await booster.get_by_placeholder("最低 1 元，需为整数").fill("20")
            await booster.get_by_placeholder("请填写实名收款人").fill("验收打手")
            await booster.get_by_placeholder("支付宝 / 微信账号").fill("browser@example.test")
            async with booster.expect_response(
                lambda r: r.request.method == "POST" and r.url.endswith("/withdrawals")
            ) as submitted:
                await booster.get_by_role("button", name="提交申请", exact=True).click()
            withdrawal = await submitted.value
            assert withdrawal.ok, f"Withdrawal returned {withdrawal.status}"
            await admin.goto(base + "/admin?tab=withdrawals")
            await expect(admin.get_by_text("提现处理", exact=True).first).to_be_attached()
            batch = await client.post(
                api + "/admin/withdrawals/payout-batches", headers=admin_headers,
                json={"ids": [(await withdrawal.json())["id"]], "category": "ALIPAY", "remark": "合成打款批次"},
            )
            batch.raise_for_status()
            await admin.set_viewport_size({"width": 390, "height": 844})
            await admin.get_by_role("combobox", name="切换模块").select_option("payout-batches")
            await expect(admin).to_have_url(re.compile(r"[?&]tab=payout-batches(?:&|$)"))
            await admin.reload()
            batch_id = batch.json()["id"]
            card = admin.get_by_role("article").filter(
                has=admin.get_by_role("heading", name=re.compile(rf"^#{batch_id}\s"))
            )
            await expect(card.get_by_text("待导出付款文件", exact=True)).to_be_visible()
            async with admin.expect_download():
                await card.get_by_role("button", name="导出付款文件").click()
            await expect(card.get_by_text("待导入回执", exact=True)).to_be_visible()
            imports = []
            admin.on("request", lambda req: imports.append(req.url) if req.url.endswith("/import-receipt") else None)
            await card.locator('input[type="file"]').set_input_files({
                "name": "review.csv", "mimeType": "text/csv", "buffer": b"test",
            })
            await expect(card.get_by_role("button", name="确认导入并核销")).to_be_visible()
            await card.get_by_role("button", name="取消", exact=True).click()
            await expect(card.get_by_role("button", name="确认导入并核销")).to_be_hidden()
            assert not imports, "Selecting or cancelling a receipt must not import it"
            await admin.go_back()
            await expect(admin.get_by_role("heading", name="提现处理", exact=True)).to_be_visible()
        finally:
            await browser.close()
