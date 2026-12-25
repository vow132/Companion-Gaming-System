"""
Schemas for the boss-side catalog (老板端，2026-11-29):
platform products, SKUs, categories, booster (达人) profiles and product orders.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from app.schemas.serializers import AvatarUrl
from app.schemas.booster_profile import ProfilePreferences, PublicProfileDetails
from app.schemas.checkout import CheckoutConfirmation
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.services.media_access import is_public_key
from app.services.html_sanitizer import sanitize_announcement_html
from app.schemas.serializers import serialize_datetime_utc

BoosterLevelValue = Literal["NORMAL", "ACE"]
WorkStatusValue = Literal["AVAILABLE", "BUSY", "RESTING"]
GenderValue = Literal["MALE", "FEMALE"]


def _strip_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


# ── 分类 ─────────────────────────────────────────────────────────────────


class ProductCategoryBase(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    icon_url: str | None = Field(default=None, max_length=500)
    game_id: int | None = Field(default=None, ge=1)
    sort_order: int = 0
    is_active: bool = True


class ProductCategoryCreate(ProductCategoryBase):
    pass


class ProductCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    icon_url: str | None = Field(default=None, max_length=500)
    game_id: int | None = Field(default=None, ge=1)
    sort_order: int | None = None
    is_active: bool | None = None


class ProductCategoryResponse(ProductCategoryBase):
    id: int
    product_count: int = 0

    model_config = ConfigDict(from_attributes=True)


# ── 规格 ─────────────────────────────────────────────────────────────────


class ProductSkuInput(BaseModel):
    """管理端保存商品时一并提交规格；带 id 表示更新已有规格。"""

    id: int | None = Field(default=None, ge=1)
    name: str = Field(min_length=1, max_length=50)
    price: Decimal = Field(gt=0, le=100000, decimal_places=2)
    required_level: BoosterLevelValue | None = None
    is_active: bool = True
    sort_order: int = 0


class ProductSkuResponse(BaseModel):
    id: int
    name: str
    price: Decimal
    required_level: str | None
    is_active: bool
    sort_order: int

    model_config = ConfigDict(from_attributes=True)


# ── 商品 ─────────────────────────────────────────────────────────────────


def _stable_product_cover(url: str) -> str:
    """Recover historical COS signed product links saved by older admin clients."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    path = parsed.path.lstrip("/")
    if (parsed.scheme == "https" and (parsed.hostname or "").endswith(".myqcloud.com")
            and "q-signature" in parse_qs(parsed.query) and path.startswith("products/")
            and is_public_key(path)):
        return "/uploads/" + path
    return url


ProductCover = Annotated[str, AfterValidator(_stable_product_cover)]


class ProductBase(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    subtitle: str | None = Field(default=None, max_length=255)
    category_id: int | None = Field(default=None, ge=1)
    game_id: int | None = Field(default=None, ge=1)
    cover_images: list[ProductCover] = Field(default_factory=list, max_length=9)
    detail: str | None = Field(default=None, max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=10)
    sold_count: int = Field(default=0, ge=0)
    daily_limit: int | None = Field(default=None, ge=1, le=1000)
    is_featured: bool = False
    is_active: bool = True
    sort_order: int = 0

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str]) -> list[str]:
        cleaned = [tag.strip()[:20] for tag in value if tag and tag.strip()]
        return list(dict.fromkeys(cleaned))


class ProductCreate(ProductBase):
    skus: list[ProductSkuInput] = Field(min_length=1, max_length=20)


class ProductUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=150)
    subtitle: str | None = Field(default=None, max_length=255)
    category_id: int | None = Field(default=None, ge=1)
    game_id: int | None = Field(default=None, ge=1)
    cover_images: list[ProductCover] | None = Field(default=None, max_length=9)
    detail: str | None = Field(default=None, max_length=20000)
    tags: list[str] | None = Field(default=None, max_length=10)
    sold_count: int | None = Field(default=None, ge=0)
    daily_limit: int | None = Field(default=None, ge=1, le=1000)
    is_featured: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    # 传入则整体替换规格：带 id 的更新，不带 id 的新增，未出现的下架（不删除，
    # 历史订单的 sku_id 仍指向它）。
    skus: list[ProductSkuInput] | None = Field(default=None, min_length=1, max_length=20)


class ProductListItem(BaseModel):
    ace_only: bool = False
    id: int
    title: str
    subtitle: str | None
    category_id: int | None
    category_name: str | None = None
    game_id: int | None
    game_name: str | None = None
    cover_image: ProductCover | None = None
    tags: list[str] = Field(default_factory=list)
    min_price: Decimal | None = None
    sold_count: int
    daily_limit: int | None
    is_featured: bool
    is_active: bool


class ProductDetail(ProductListItem):
    cover_images: list[ProductCover] = Field(default_factory=list)
    detail: Annotated[str, AfterValidator(sanitize_announcement_html)] | None = None
    skus: list[ProductSkuResponse] = Field(default_factory=list)
    sort_order: int = 0
    booster_count: int = 0
    # 当前登录老板今天已下单次数（未登录为 null），用于前端提示每日限购
    today_ordered: int | None = None


class ProductListResponse(BaseModel):
    items: list[ProductListItem]
    total: int
    page: int
    page_size: int
    pages: int


# ── 达人（打手公开资料）────────────────────────────────────────────────


class BoosterServiceBrief(BaseModel):
    """达人卡片上展示的服务（平台商品或个人服务卡）。"""

    kind: Literal["PRODUCT", "SERVICE"]
    id: int
    title: str
    price: Decimal | None
    price_unit: str = "ORDER"
    sold_count: int = 0
    cover_image: ProductCover | None = None


class BoosterCard(PublicProfileDetails):
    id: int
    username: str
    avatar_url: AvatarUrl
    gender: str | None
    bio: str | None
    booster_level: str
    work_status: str
    completed_orders: int = 0
    rating_avg: float | None = None
    rating_count: int = 0
    service_count: int = 0
    services: list[BoosterServiceBrief] = Field(default_factory=list)


class BoosterListResponse(BaseModel):
    items: list[BoosterCard]
    total: int
    page: int
    page_size: int
    pages: int


class BoosterReviewItem(BaseModel):
    id: int
    rating: int
    content: str | None
    reviewer_name: str
    created_at: datetime

    @field_serializer("created_at")
    def _ser_dt(self, value: datetime) -> str | None:
        return serialize_datetime_utc(value)


class BoosterProfileDetail(BoosterCard):
    created_at: datetime
    reviews: list[BoosterReviewItem] = Field(default_factory=list)

    @field_serializer("created_at")
    def _ser_dt(self, value: datetime) -> str | None:
        return serialize_datetime_utc(value)


class BoosterSelfProfileUpdate(ProfilePreferences):
    """打手修改自己的达人资料。"""

    gender: GenderValue | None = None
    bio: str | None = Field(default=None, max_length=500)
    avatar_url: str | None = Field(default=None, max_length=500)
    work_status: WorkStatusValue | None = None

    @field_validator("avatar_url")
    @classmethod
    def _platform_avatar(cls, value: str | None) -> str | None:
        from app.core.avatar import validate_avatar_write
        return validate_avatar_write(value)

    @field_validator("bio")
    @classmethod
    def _strip_bio(cls, value: str | None) -> str | None:
        return _strip_or_none(value)


class BoosterProductSelection(BaseModel):
    product_ids: list[int] = Field(default_factory=list, max_length=500)


class BoosterProductSelectionResponse(BaseModel):
    product_ids: list[int]


# ── 下单 ─────────────────────────────────────────────────────────────────


class ProductOrderCreate(BaseModel):
    source_order_id: int | None = Field(default=None, ge=1)
    checkout: CheckoutConfirmation | None = None
    sku_id: int = Field(ge=1)
    quantity: int = Field(default=1, ge=1, le=99)
    designated_booster_id: int | None = Field(default=None, ge=1)
    game_account: str | None = Field(default=None, max_length=255)
    game_password: str | None = Field(default=None, max_length=100)
    server: str | None = Field(default=None, max_length=50)
    # 老板联系 ID（游戏 ID / 微信等），打手接单后用来联系老板；与自定义发单一样必填
    boss_contact: str = Field(min_length=1, max_length=64)
    notes: str | None = Field(default=None, max_length=1000)
    coupon_id: int | None = Field(default=None, ge=1, description="使用的优惠券（用户券 ID）")

    model_config = ConfigDict(extra="forbid")

    @field_validator("boss_contact")
    @classmethod
    def _contact_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("请填写联系方式（游戏ID / 微信）")
        return value.strip()

    @field_validator("game_account", "server", "notes")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _strip_or_none(value)

    @field_validator("game_password")
    @classmethod
    def _preserve_game_password(cls, value: str | None) -> str | None:
        # 游戏密码含首尾空格是有效凭据的一部分，只把空串归一化为 None
        return None if value == "" else value


# ── 管理端 ───────────────────────────────────────────────────────────────


class AdminBoosterProfileUpdate(BaseModel):
    """管理员设置打手等级 / 角色。"""

    booster_level: BoosterLevelValue | None = None
    role: Literal["USER", "BOOSTER"] | None = None


# ── 客户点单榜 ───────────────────────────────────────────────────────────


class CustomerRankEntry(BaseModel):
    rank: int
    display_name: str
    avatar_url: AvatarUrl
    order_count: int
    total_amount: Decimal


class CustomerRankResponse(BaseModel):
    period: str
    items: list[CustomerRankEntry]
