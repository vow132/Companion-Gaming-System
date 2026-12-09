"""
老板端：平台商品、达人、客户点单榜（2026-11-29）。

- 浏览类接口免登录（老板先逛再登录，与参考站一致）
- 下单需登录；打手修改资料 / 勾选可接商品需 BOOSTER
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status
from pydantic import StringConstraints

from app.api.chat_utils import send_order_system_message
from app.api.deps import CurrentUser, DatabaseSession, OptionalCurrentUser, get_current_booster
from app.api.endpoints.orders import broadcast_new_order
from app.models.user import User
from app.schemas.order import OrderResponse
from app.schemas.user import MessageResponse
from app.schemas.product import (
    BoosterListResponse,
    BoosterProductSelection,
    BoosterProductSelectionResponse,
    BoosterProfileDetail,
    BoosterSelfProfileUpdate,
    CustomerRankResponse,
    ProductCategoryResponse,
    ProductDetail,
    ProductListResponse,
    ProductOrderCreate,
)
from app.services.chat_service import get_chat_service
from app.services.checkout_service import reserve_checkout
from app.services.product_service import BoosterSort, ProductSort, get_product_service
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(tags=["老板端"])
ProfileFilterTag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


# ── 商品 ─────────────────────────────────────────────────────────────────


@router.get(
    "/products/categories",
    response_model=list[ProductCategoryResponse],
    summary="商品分类列表",
)
async def list_product_categories(db: DatabaseSession) -> list[ProductCategoryResponse]:
    return await get_product_service(db).list_categories(active_only=True)


@router.get("/products", response_model=ProductListResponse, summary="商品列表")
async def list_products(
    db: DatabaseSession,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    game_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    featured: bool | None = None,
    sort: ProductSort = "default",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ProductListResponse:
    response = await get_product_service(db).list_products(
        category_id=category_id,
        game_id=game_id,
        q=q,
        featured=featured,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return await sign_urls_in_payload(db, response)


@router.get(
    "/products/leaderboard/customers",
    response_model=CustomerRankResponse,
    summary="客户点单榜",
)
async def customer_leaderboard(
    db: DatabaseSession,
    period: Literal["day", "week", "all"] = "week",
) -> CustomerRankResponse:
    return await sign_urls_in_payload(db, await get_product_service(db).customer_rank(period))


@router.get("/products/{product_id}", response_model=ProductDetail, summary="商品详情")
async def get_product(
    product_id: int,
    db: DatabaseSession,
    viewer: OptionalCurrentUser,
) -> ProductDetail:
    service = get_product_service(db)
    product = await service.get_product(product_id)
    return await sign_urls_in_payload(db, await service.product_detail(product, viewer))


@router.post(
    "/products/{product_id}/order",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="购买平台商品",
    description="按规格下单，从余额托管扣款；指定达人则直接派给该达人，否则进入大厅",
)
async def order_product(
    product_id: int,
    payload: ProductOrderCreate,
    current_user: CurrentUser,
    db: DatabaseSession,
    request: Request,
) -> OrderResponse:
    intent, existing = await reserve_checkout(db, current_user.id, "product", product_id, payload)
    if existing is not None:
        return await sign_urls_in_payload(db, OrderResponse.model_validate(existing), current_user)
    service = get_product_service(db)
    product = await service.get_product(product_id)
    order = await service.create_product_order(product, payload, current_user)
    if intent is not None:
        intent.order_id = order.id

    if order.designated_booster_id is not None:
        await get_chat_service(db).create_or_get_conversation(
            current_user=current_user,
            target_user_id=order.designated_booster_id,
            order_id=order.id,
        )
        await send_order_system_message(
            db=db,
            order_id=order.id,
            content="老板已购买平台商品，并指定由该达人接单",
            meta_json={
                "event": "product_order_created",
                "order_id": order.id,
                "product_id": product.id,
                "user_id": current_user.id,
                "booster_id": order.designated_booster_id,
            },
        )
    await broadcast_new_order(db, order=order, publisher=current_user, request=request)
    return await sign_urls_in_payload(db, OrderResponse.model_validate(order), current_user)


# ── 达人 ─────────────────────────────────────────────────────────────────


@router.get("/boosters", response_model=BoosterListResponse, summary="达人列表")
async def list_boosters(
    db: DatabaseSession,
    work_status: Literal["AVAILABLE", "BUSY", "RESTING"] | None = None,
    level: Literal["NORMAL", "ACE"] | None = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    product_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=50)] = None,
    hero: Annotated[ProfileFilterTag | None, Query(description="精确匹配擅长英雄标签")] = None,
    rank_tag: Annotated[ProfileFilterTag | None, Query(description="精确匹配段位标签")] = None,
    has_voice: Annotated[bool | None, Query(description="是否有语音介绍")] = None,
    available_now: Annotated[bool | None, Query(description="当前是否处于常驻时段（UTC+8）")] = None,
    sort: BoosterSort = "default",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> BoosterListResponse:
    response = await get_product_service(db).list_boosters(
        work_status=work_status,
        level=level,
        category_id=category_id,
        product_id=product_id,
        q=q,
        hero=hero,
        rank_tag=rank_tag,
        has_voice=has_voice,
        available_now=available_now,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return await sign_urls_in_payload(db, response)


@router.get(
    "/boosters/me/products",
    response_model=BoosterProductSelectionResponse,
    summary="我可接的平台商品",
)
async def get_my_products(
    db: DatabaseSession,
    booster: Annotated[User, Depends(get_current_booster)],
) -> BoosterProductSelectionResponse:
    ids = await get_product_service(db).get_selected_product_ids(booster.id)
    return BoosterProductSelectionResponse(product_ids=ids)


@router.put(
    "/boosters/me/products",
    response_model=BoosterProductSelectionResponse,
    summary="设置我可接的平台商品",
)
async def set_my_products(
    payload: BoosterProductSelection,
    db: DatabaseSession,
    booster: Annotated[User, Depends(get_current_booster)],
) -> BoosterProductSelectionResponse:
    ids = await get_product_service(db).set_selected_products(booster, payload.product_ids)
    return BoosterProductSelectionResponse(product_ids=ids)


@router.patch("/boosters/me/profile", response_model=BoosterProfileDetail, summary="修改我的达人资料")
@router.put(
    "/boosters/me/profile",
    response_model=BoosterProfileDetail,
    summary="修改我的达人资料与接单状态",
)
async def update_my_booster_profile(
    payload: BoosterSelfProfileUpdate,
    db: DatabaseSession,
    booster: Annotated[User, Depends(get_current_booster)],
) -> BoosterProfileDetail:
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(booster, key, value)
    await db.flush()
    profile = await get_product_service(db).get_booster_profile(booster.id, viewer=booster)
    return await sign_urls_in_payload(db, profile, booster)


@router.post("/boosters/me/voice", summary="上传语音介绍")
async def upload_my_voice(db: DatabaseSession, booster: Annotated[User, Depends(get_current_booster)], audio: UploadFile = File(...)):
    from app.api.rate_limit import enforce_user_limit
    from app.services.voice_service import upload_voice
    await enforce_user_limit(booster.id, "voice_upload", 5, 60, code="voice_rate_limited")
    return await sign_urls_in_payload(db, await upload_voice(db, booster, audio), booster)


@router.delete("/boosters/me/voice", response_model=MessageResponse)
async def delete_my_voice(db: DatabaseSession, booster: Annotated[User, Depends(get_current_booster)]):
    from app.services.voice_service import delete_voice
    await delete_voice(db, booster)
    return MessageResponse(message="语音介绍已删除")


@router.get("/boosters/{booster_id}", response_model=BoosterProfileDetail, summary="达人主页")
async def get_booster_profile(booster_id: int, db: DatabaseSession, viewer: OptionalCurrentUser) -> BoosterProfileDetail:
    profile = await get_product_service(db).get_booster_profile(booster_id, viewer=viewer)
    return await sign_urls_in_payload(db, profile, viewer)
