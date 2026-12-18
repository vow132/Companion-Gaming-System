import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.models.chat import Conversation, ConversationParticipant, ConversationType, Message
from app.models.chat_risk import ChatRiskDecision, ChatRiskEvent
from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus
from app.models.user import User
from app.schemas.chat_risk import ChatRiskConfiguration
from app.services.chat_risk_service import match_text_risk
from tests.conftest import auth_header


@pytest.mark.parametrize("text, risky", [
    ("我的游戏ID是13812345678", False),
    ("微信区，今晚一起打排位", False),
    ("履约联系方式微信abc，请按订单时间上线", False),
    ("加我游戏好友，ID12345", False),
    ("私下交易，加我微信abc", True),
    ("不走平台，电话13812345678", True),
    ("加我ＷＸ：abc", True),
    ("加我微\u200b信 abc", True),
    ("不走平台，电话138-1234-5678", True),
    ("加.微.信 abc", True),
    ("微/信 abc，私_下_转_我", True),
    ("加*微*信 abc", True),
    ("微·信 abc，私-下-交-易", True),
])
def test_contact_and_steering_required(text, risky):
    assert bool(match_text_risk(text, ChatRiskConfiguration())) is risky


async def conversation(db_session, first, second):
    order = Order(user_id=first["user"]["id"], booster_id=second["user"]["id"],
                  game_name="测试游戏", current_rank="一", target_rank="二", price=100,
                  status=OrderStatus.COMPLETED, claimed_count=1, claim_status=ClaimStatus.FULL)
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=second["user"]["id"], status=ClaimLifecycleStatus.SETTLED))
    row = Conversation(type=ConversationType.ORDER, order_id=order.id, counterpart_user_id=second["user"]["id"])
    db_session.add(row)
    await db_session.flush()
    for user in (first, second):
        db_session.add(ConversationParticipant(conversation_id=row.id, user_id=user["user"]["id"], role_snapshot=user["user"]["role"]))
    await db_session.commit()
    return row.id


async def test_risk_message_delivered_with_private_event_and_review_history(client, registered_user, booster_user, admin_user, db_session, monkeypatch):
    from app.services.connection_manager import get_connection_manager

    cid = await conversation(db_session, registered_user, booster_user)
    response = await client.post(f"/chat/conversations/{cid}/messages", json={"content": "加我微信abc，私下交易"}, headers=auth_header(registered_user))
    assert response.status_code == 201, response.text
    message = response.json()
    assert "勿向陌生人转账" in message["meta_json"]["risk_reminder"]
    assert "event_id" not in message["meta_json"]
    denied = await client.get("/admin/moderation/chat-risk/events", headers=auth_header(registered_user))
    assert denied.status_code == 403
    events = await client.get("/admin/moderation/chat-risk/events?status=PENDING", headers=auth_header(admin_user))
    assert events.status_code == 200, events.text
    event = events.json()["items"][0]
    assert event["message_id"] == message["id"] and event["sender_id"] == registered_user["user"]["id"]
    broadcast = AsyncMock()
    monkeypatch.setattr(get_connection_manager(), "send_to_conversation", broadcast)
    review = await client.patch(f"/admin/moderation/chat-risk/events/{event['id']}", json={"status": "ALLOWED", "reason": "正常履约信息", "expected_revision": 1}, headers=auth_header(admin_user))
    assert review.status_code == 200 and review.json()["revision"] == 2
    await asyncio.sleep(0)
    broadcast.assert_awaited_once_with(cid, {"event": "message_risk_updated", "data": {
        "conversation_id": cid, "message_id": message["id"], "risk_reminder": None, "risk_revision": 2,
    }})
    await db_session.rollback()
    stored = await db_session.get(Message, message["id"])
    assert "risk_reminder" not in (stored.meta_json or {})
    assert stored.meta_json["risk_revision"] == 2
    stored_event = await db_session.get(ChatRiskEvent, event["id"])
    assert stored_event.content_snapshot == "加我微信abc，私下交易"
    conflict = await client.patch(f"/admin/moderation/chat-risk/events/{event['id']}", json={"status": "CONFIRMED", "reason": "旧页面重试", "expected_revision": 1}, headers=auth_header(admin_user))
    assert conflict.status_code == 409
    history = await client.get(f"/admin/moderation/chat-risk/events/{event['id']}/decisions", headers=auth_header(admin_user))
    assert history.status_code == 200
    assert history.json()["items"][0]["reason"] == "正常履约信息"
    assert await db_session.scalar(select(func.count(ChatRiskDecision.id))) == 1


async def test_ordinary_content_and_nonparticipant_leave_no_risk_events(client, registered_user, booster_user, admin_user, db_session):
    cid = await conversation(db_session, registered_user, booster_user)
    sent = await client.post(f"/chat/conversations/{cid}/messages", json={"content": "微信区游戏ID13812345678，按订单完成"}, headers=auth_header(registered_user))
    assert sent.status_code == 201 and sent.json()["meta_json"] is None
    denied = await client.post(f"/chat/conversations/{cid}/messages", json={"content": "加我微信，私下交易"}, headers=auth_header(admin_user))
    assert denied.status_code == 403
    assert await db_session.scalar(select(func.count(ChatRiskEvent.id))) == 0


async def test_rule_updates_disable_detection_and_reminder_independently(client, registered_user, booster_user, admin_user, db_session):
    cid = await conversation(db_session, registered_user, booster_user)
    settings = ChatRiskConfiguration(reminder_enabled=False).model_dump()
    update = await client.put("/admin/moderation/chat-risk/settings", json=settings, headers=auth_header(admin_user))
    assert update.status_code == 200, update.text
    sent = await client.post(f"/chat/conversations/{cid}/messages", json={"content": "加我微信，私下交易"}, headers=auth_header(registered_user))
    assert sent.status_code == 201 and sent.json()["meta_json"] is None
    assert await db_session.scalar(select(func.count(ChatRiskEvent.id))) == 1
    settings["enabled"] = False
    assert (await client.put("/admin/moderation/chat-risk/settings", json=settings, headers=auth_header(admin_user))).status_code == 200
    assert (await client.post(f"/chat/conversations/{cid}/messages", json={"content": "加我微信，私下交易"}, headers=auth_header(registered_user))).status_code == 201
    assert await db_session.scalar(select(func.count(ChatRiskEvent.id))) == 1


async def test_finance_cannot_read_or_change_text_risk_records(client, admin_user, db_session):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "FINANCE"
    await db_session.commit()
    headers = auth_header(admin_user)
    assert (await client.get("/admin/moderation/chat-risk/events", headers=headers)).status_code == 403
    assert (await client.put("/admin/moderation/chat-risk/settings", json=ChatRiskConfiguration().model_dump(), headers=headers)).status_code == 403


@pytest.mark.parametrize("body", [
    {"contact_terms": [" "]}, {"steering_terms": ["x" * 41]}, {"contact_terms": [str(n) for n in range(41)]},
])
async def test_invalid_rule_sets_rejected(client, admin_user, body):
    response = await client.put("/admin/moderation/chat-risk/settings", json=body, headers=auth_header(admin_user))
    assert response.status_code == 422
