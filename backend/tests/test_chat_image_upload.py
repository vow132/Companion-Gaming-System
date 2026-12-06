"""聊天图片上传回归：确保 send_image_message 使用存储门面且不再 NameError。"""

from io import BytesIO

from httpx import AsyncClient
from PIL import Image
from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus

from tests.conftest import auth_header


def _png_bytes() -> bytes:
    out = BytesIO()
    Image.new("RGB", (2, 2), "red").save(out, format="PNG")
    return out.getvalue()


async def test_chat_image_upload_uses_storage_service(
    client: AsyncClient,
    registered_user: dict,
    booster_user: dict,
    db_session,
):
    """发布人与打手建会话后发图：应 201，消息内容为 /uploads/chat/...。"""
    order = Order(user_id=registered_user["user"]["id"], booster_id=booster_user["user"]["id"],
                  game_name="测试游戏", current_rank="一", target_rank="二", price=100,
                  status=OrderStatus.COMPLETED, claimed_count=1, claim_status=ClaimStatus.FULL)
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=booster_user["user"]["id"], status=ClaimLifecycleStatus.SETTLED))
    await db_session.commit()
    created = await client.post(
        "/chat/conversations",
        headers=auth_header(registered_user),
        json={"target_user_id": booster_user["user"]["id"], "order_id": order.id},
    )
    assert created.status_code in (200, 201), created.text
    conversation_id = created.json()["id"]

    resp = await client.post(
        f"/chat/conversations/{conversation_id}/upload",
        headers=auth_header(registered_user),
        files={"file": ("probe.png", _png_bytes(), "image/png")},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["message_type"] == "IMAGE"
    assert body["content"].startswith("/uploads/chat/")
