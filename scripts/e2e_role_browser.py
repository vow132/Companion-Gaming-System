"""Exercise a paid order and withdrawal with separate browsers on the disposable QA stack."""

import re
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import async_playwright, expect


async def check_role_journey(
    client, base, admin_headers, admin_account, boss_account, booster_account, *, admin_password=None,
):
    if urlsplit(base).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Role fixtures require a loopback test stack")
    api = base + "/api/v1"
    # Use the caller's existing device session: another login would rotate its
    # sid and invalidate both its WebSockets and sensitive-action authorization.
    verified = await client.post(
        api + "/admin/security/reauth", headers=admin_headers,
        json={"password": admin_password if admin_password is not None else admin_account[1]},
    )
    verified.raise_for_status()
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
            await boss.locator("#checkout-contact").fill("合成验收账号")
            async with boss.expect_response(
                lambda r: r.request.method == "POST"
                and urlsplit(r.url).path == f"/api/v1/products/{product.json()['id']}/order"
            ) as paid:
                await boss.get_by_role("button", name="确认支付", exact=True).click()
            paid_response = await paid.value
            assert paid_response.ok, f"Checkout returned {paid_response.status}"
            paid_order = await paid_response.json()
            # payment_status tracks payout to the booster. Before acceptance,
            # the buyer's payment is held in escrow and has its own ledger value.
            checkout_headers = await paid_response.request.all_headers()
            buyer_headers = {
                "Authorization": checkout_headers["authorization"],
            }
            order_response = await client.get(f"{api}/orders/{paid_order['id']}", headers=buyer_headers)
            order_response.raise_for_status()
            assert Decimal(str(order_response.json()["publisher_paid_amount"])) == Decimal("10.00")
            wallet_response = await client.get(api + "/wallet", headers=buyer_headers)
            wallet_response.raise_for_status()
            buyer_wallet = wallet_response.json()
            assert Decimal(str(buyer_wallet["available_balance"])) == Decimal("50.00")
            assert Decimal(str(buyer_wallet["frozen_balance"])) == Decimal("10.00")
            assert paid_order["status"] == "PENDING", paid_order.get("status")
            await boss.wait_for_url(lambda url: re.fullmatch(r"/orders/\d+", urlsplit(url).path) is not None)
            assert urlsplit(boss.url).path == f"/orders/{paid_order['id']}"
            order_url = base + urlsplit(boss.url).path
            print("PASS browser: boss checkout", flush=True)

            await booster.goto(base + "/booster-desk")
            # The catalog is now paginated; find the newly created service by
            # its server-side search instead of assuming it is on the first page.
            catalog_search = booster.get_by_role("search").filter(
                has=booster.get_by_role("searchbox", name="搜索可接服务", exact=True)
            )
            await catalog_search.get_by_role("searchbox", name="搜索可接服务", exact=True).fill(title)
            await catalog_search.get_by_role("button", name="搜索", exact=True).click()
            await booster.get_by_text(title, exact=True).click()
            await booster.get_by_role("button", name="保存可接服务").click()
            await expect(booster.get_by_text("可接服务已更新")).to_be_visible()
            await booster.goto(base + "/hall")
            await expect(booster.get_by_text(re.compile(title)).first).to_be_visible()
            print("PASS browser: booster hall", flush=True)
            await booster.goto(order_url)
            await booster.get_by_role("button", name="接手订单", exact=True).first.click()
            dialog = booster.get_by_role("dialog", name="接手订单")
            async with booster.expect_response(
                lambda r: r.request.method == "PUT" and r.url.endswith(f"/orders/{paid_order['id']}/accept")
            ) as accepted:
                await dialog.get_by_role("button", name="接手订单", exact=True).click()
            accepted_response = await accepted.value
            assert accepted_response.ok, f"Accept returned {accepted_response.status}"
            await expect(dialog).to_be_hidden()
            await booster.get_by_role("button", name="提交结单", exact=True).first.click()
            dialog = booster.get_by_role("dialog", name="提交结单")
            await dialog.locator("textarea").fill("合成测试服务已完成")
            async with booster.expect_response(
                lambda r: r.request.method == "PUT" and r.url.endswith(f"/orders/{paid_order['id']}/deliver")
            ) as delivered:
                await dialog.get_by_role("button", name="提交结单", exact=True).click()
            delivered_response = await delivered.value
            assert delivered_response.ok, f"Delivery returned {delivered_response.status}"
            await expect(dialog).to_be_hidden()

            print("PASS browser: booster delivery", flush=True)
            await boss.goto(order_url)
            await boss.get_by_role("button", name="通过审核", exact=True).first.click()
            dialog = boss.get_by_role("dialog", name="通过审核")
            async with boss.expect_response(
                lambda r: r.request.method == "PUT"
                and re.fullmatch(rf"/api/v1/orders/{paid_order['id']}/claims/\d+/review", urlsplit(r.url).path)
                is not None
            ) as reviewed:
                await dialog.get_by_role("button", name="确认通过审核", exact=True).click()
            reviewed_response = await reviewed.value
            assert reviewed_response.ok, f"Review returned {reviewed_response.status}"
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
            # Payout batches live under the withdrawal module's secondary tabs.
            await admin.get_by_role("combobox", name=re.compile("切换模块")).select_option("withdrawals")
            await admin.get_by_role("button", name="打款批次", exact=True).click()
            await expect(admin).to_have_url(re.compile(r"[?&]tab=payout-batches(?:&|$)"))
            await admin.reload()
            batch_id = batch.json()["id"]
            card = admin.get_by_role("article").filter(
                has=admin.get_by_role("heading", name=re.compile(rf"^#{batch_id}\s"))
            )
            await expect(card.get_by_text("待导出付款文件", exact=True)).to_be_visible()
            await card.get_by_role("button", name="导出付款文件").click()
            reauth_dialog = admin.get_by_role("dialog", name="验证管理员身份")
            await expect(reauth_dialog).to_be_visible()
            await reauth_dialog.locator("input[type=password]").fill(
                admin_password if admin_password is not None else admin_account[1]
            )
            async with admin.expect_download():
                await reauth_dialog.get_by_role("button", name="验证并继续", exact=True).click()
            await expect(reauth_dialog).to_be_hidden()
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
