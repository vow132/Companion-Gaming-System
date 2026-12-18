"""联系方式与引流语境组合检测；命中只提醒，人工决定是否违规。"""
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert

from app.models.chat import Conversation
from app.models.chat_risk import ChatRiskEvent, ChatRiskSettings
from app.schemas.chat_risk import ChatRiskConfiguration

RISK_REMINDER = "请通过平台完成交易，勿向陌生人转账。此消息已交运营核查。"


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in value
                   if not char.isspace() and unicodedata.category(char) != "Cf"
                   and unicodedata.category(char)[0] not in {"P", "S"})


def match_text_risk(content: str, config: ChatRiskConfiguration) -> list[str]:
    if not config.enabled:
        return []
    text = normalize_text(content)
    contact = [term for term in config.contact_terms if (normalized := normalize_text(term)) and normalized in text]
    if re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", text):
        contact.append("手机号格式")
    steering = [term for term in config.steering_terms if (normalized := normalize_text(term)) and normalized in text]
    # 单独的号码、游戏 ID 或履约联系方式不足以判定引流。
    if not contact or not steering:
        return []
    return [f"联系方式:{term}" for term in contact] + [f"引流语境:{term}" for term in steering]


async def get_risk_configuration(db) -> ChatRiskSettings:
    row = await db.get(ChatRiskSettings, 1)
    if row is None:
        defaults = ChatRiskConfiguration().model_dump()
        statement = insert(ChatRiskSettings).values(id=1, **defaults)
        await db.execute(statement.on_duplicate_key_update(id=statement.inserted.id))
        row = await db.get(ChatRiskSettings, 1, populate_existing=True)
    return row


async def record_message_risk(db, message) -> None:
    settings = await get_risk_configuration(db)
    config = ChatRiskConfiguration.model_validate(settings, from_attributes=True)
    matches = match_text_risk(message.content, config)
    if not matches:
        return
    order_id = await db.scalar(select(Conversation.order_id).where(Conversation.id == message.conversation_id))
    event = ChatRiskEvent(message_id=message.id, conversation_id=message.conversation_id,
                          sender_id=message.sender_id, order_id=order_id,
                          content_snapshot=message.content, matched_rules=matches)
    db.add(event)
    await db.flush()
    if config.reminder_enabled:
        message.meta_json = {**(message.meta_json or {}), "risk_reminder": RISK_REMINDER}
        await db.flush()
