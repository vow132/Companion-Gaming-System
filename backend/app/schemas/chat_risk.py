from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.schemas.serializers import serialize_datetime_utc


class ChatRiskConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    reminder_enabled: bool = True
    contact_terms: list[str] = Field(default_factory=lambda: ["微信", "wechat", "wx", "v信", "qq", "电话", "手机号"], max_length=40)
    steering_terms: list[str] = Field(default_factory=lambda: ["私下", "绕过平台", "线下交易", "私单", "不走平台", "加我", "加v", "加微", "加q", "微信转账", "支付宝转账", "转我"], max_length=40)

    @field_validator("contact_terms", "steering_terms")
    @classmethod
    def validate_terms(cls, terms):
        cleaned = list(dict.fromkeys(term.strip() for term in terms))
        if any(not term or len(term) > 40 for term in cleaned):
            raise ValueError("每条规则词须为1–40个字符")
        return cleaned


class ChatRiskReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(pattern=r"^(ALLOWED|CONFIRMED)$")
    reason: str = Field(min_length=1, max_length=500)
    expected_revision: int = Field(ge=1)

    @field_validator("reason")
    @classmethod
    def reason_required(cls, value):
        if not value.strip():
            raise ValueError("请填写处理原因")
        return value.strip()


class ChatRiskEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    message_id: int | None
    conversation_id: int | None
    order_id: int | None
    sender_id: int | None
    content_snapshot: str
    matched_rules: list[str]
    status: str
    revision: int
    created_at: datetime

    @field_serializer("created_at")
    def serialize_date(self, value):
        return serialize_datetime_utc(value)
