"""Booster service marketplace API endpoints."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DatabaseSession, OptionalCurrentUser
from app.api.notification_utils import notify_user
from app.api.rate_limit import enforce_user_limit
from app.models.booster_service import BoosterService
from app.models.game import Game
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.schemas.booster_service import (
    BoosterServiceCreate,
    BoosterServiceListResponse,
    BoosterServiceOrderCreate,
    BoosterServiceResponse,
    BoosterServiceUpdate,
)
from app.schemas.order import OrderResponse
from app.schemas.user import MessageResponse
from app.services.checkout_service import reserve_checkout
from app.services.order_service import get_order_service
from app.services.profile_visibility import profile_access_condition, public_profile_condition
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/services", tags=["services"])
MAX_SERVICES_PER_BOOSTER = 50


def _ensure_booster_user(current_user: User) -> None:
    if current_user.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员不发布打手服务",
        )
    # 老板端拆分：只有打手能发布个人服务卡
    if current_user.role != UserRole.BOOSTER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有打手可以发布服务卡，请先申请入驻",
        )


def _validate_service_type(game: Game, service_type: str) -> None:
    allowed_service_types = game.service_template.get("service_types", [])
    if allowed_service_types and service_type not in allowed_service_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="服务类型不属于该游戏模板",
        )


async def _get_game_or_404(
    db: DatabaseSession,
    game_id: int,
    require_active: bool = True,
) -> Game:
    result = await db.execute(
        select(Game).where(Game.id == game_id)
    )
    game = result.scalar_one_or_none()
    if game is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏不存在",
        )
    if require_active and not game.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该游戏当前未上架",
        )
    return game


async def _get_service_or_404(
    db: DatabaseSession,
    service_id: int,
) -> BoosterService:
    result = await db.execute(
        select(BoosterService).where(BoosterService.id == service_id)
    )
    service = result.scalar_one_or_none()
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="服务不存在",
        )
    return service


def _build_service_list_response(
    services: list[BoosterService],
    total: int,
    page: int,
    page_size: int,
) -> BoosterServiceListResponse:
    pages = (total + page_size - 1) // page_size if total > 0 else 0
    return BoosterServiceListResponse(
        items=[BoosterServiceResponse.model_validate(service) for service in services],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.post("/upload-cover", summary="上传个人服务封面")
async def upload_service_cover(current_user: CurrentUser, db: DatabaseSession, image: UploadFile = File(...)):
    from app.services.file_service import save_image_bytes, validate_image_upload
    from app.services.url_signing import sign_urls_in_payload
    _ensure_booster_user(current_user)
    await enforce_user_limit(current_user.id, "service_cover", 10, 60, code="upload_rate_limited")
    data, suffix, content_type = await validate_image_upload(image)
    url = await save_image_bytes(data, suffix, "products", db, content_type=content_type)
    return await sign_urls_in_payload(db, {"url": url}, current_user)


@router.post("/create", response_model=BoosterServiceResponse, status_code=status.HTTP_201_CREATED)
async def create_service(
    payload: BoosterServiceCreate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> BoosterServiceResponse:
    _ensure_booster_user(current_user)
    await enforce_user_limit(current_user.id, "service_create", 10, 60, code="service_rate_limited")
    await db.scalar(select(User.id).where(User.id == current_user.id).with_for_update())
    existing_count = int(
        (
            await db.execute(
                select(func.count(BoosterService.id)).where(BoosterService.booster_id == current_user.id)
            )
        ).scalar()
        or 0
    )
    if existing_count >= MAX_SERVICES_PER_BOOSTER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"最多创建 {MAX_SERVICES_PER_BOOSTER} 个个人服务卡",
        )
    game = await _get_game_or_404(db, payload.game_id)
    _validate_service_type(game, payload.service_type)

    service = BoosterService(
        booster_id=current_user.id,
        **payload.model_dump(),
        is_available=True,
        order_count=0,
    )
    db.add(service)
    await db.flush()
    await db.refresh(service)
    return await sign_urls_in_payload(db, BoosterServiceResponse.model_validate(service), current_user)


@router.get("/", response_model=BoosterServiceListResponse)
async def list_services(
    db: DatabaseSession,
    game_id: Annotated[int | None, Query(description="按游戏筛选")] = None,
    service_type: Annotated[str | None, Query(description="按服务类型筛选")] = None,
    price_min: Annotated[Decimal | None, Query(description="最低小时价")] = None,
    price_max: Annotated[Decimal | None, Query(description="最高小时价")] = None,
    page: Annotated[int, Query(ge=1, description="页码")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页数量")] = 20,
) -> BoosterServiceListResponse:
    filters = [BoosterService.is_available.is_(True), BoosterService.moderation_hidden.is_(False), BoosterService.booster_id.in_(
        select(User.id).where(public_profile_condition())
    )]
    if game_id is not None:
        filters.append(BoosterService.game_id == game_id)
    if service_type:
        filters.append(BoosterService.service_type == service_type.strip())
    if price_min is not None:
        filters.append(BoosterService.price_per_hour >= price_min)
    if price_max is not None:
        filters.append(BoosterService.price_per_hour <= price_max)

    total = int(
        (await db.execute(select(func.count(BoosterService.id)).where(*filters))).scalar() or 0
    )
    services = list(
        (
            await db.execute(
                select(BoosterService)
                .where(*filters)
                .order_by(BoosterService.created_at.desc(), BoosterService.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
    )
    return await sign_urls_in_payload(db, _build_service_list_response(services, total, page, page_size))


@router.get("/my", response_model=BoosterServiceListResponse)
async def list_my_services(
    current_user: CurrentUser,
    db: DatabaseSession,
    page: Annotated[int, Query(ge=1, description="页码")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页数量")] = 20,
) -> BoosterServiceListResponse:
    _ensure_booster_user(current_user)
    filters = [BoosterService.booster_id == current_user.id]
    total = int(
        (await db.execute(select(func.count(BoosterService.id)).where(*filters))).scalar() or 0
    )
    services = list(
        (
            await db.execute(
                select(BoosterService)
                .where(*filters)
                .order_by(BoosterService.updated_at.desc(), BoosterService.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
    )
    return await sign_urls_in_payload(db, _build_service_list_response(services, total, page, page_size), current_user)


@router.post("/{service_id}/order", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def order_from_service(
    service_id: int,
    payload: BoosterServiceOrderCreate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> OrderResponse:
    intent, existing = await reserve_checkout(db, current_user.id, "service", service_id, payload)
    if existing is not None:
        return await sign_urls_in_payload(db, OrderResponse.model_validate(existing), current_user)
    service = await _get_service_or_404(db, service_id)
    if not service.is_available:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该服务已下架",
        )

    order_service = get_order_service(db)
    order = await order_service.create_service_order(
        service=service,
        payload=payload,
        current_user=current_user,
    )

    if intent is not None:
        intent.order_id = order.id
    await notify_user(
        db, user_id=service.booster_id, type=NotificationType.ORDER_ACCEPTED,
        title="服务卡订单待确认", content=f"{order.title}，请在30分钟内确认接单，逾期自动退款", link=f"/orders/{order.id}", ref_id=order.id,
    )

    return await sign_urls_in_payload(db, OrderResponse.model_validate(order), current_user)


@router.get("/{service_id}", response_model=BoosterServiceResponse)
async def get_service(
    service_id: int,
    db: DatabaseSession,
    current_user: OptionalCurrentUser,
) -> BoosterServiceResponse:
    service = await _get_service_or_404(db, service_id)
    can_view_unavailable = (
        current_user is not None
        and (current_user.role == UserRole.ADMIN or current_user.id == service.booster_id)
    )
    owner_visible = await db.scalar(select(User.id).where(
        User.id == service.booster_id, profile_access_condition(current_user),
    ))
    if owner_visible is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="服务不存在")
    if (not service.is_available or service.moderation_hidden) and not can_view_unavailable:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="服务不存在",
        )
    return await sign_urls_in_payload(db, BoosterServiceResponse.model_validate(service), current_user)


@router.put("/{service_id}", response_model=BoosterServiceResponse)
async def update_service(
    service_id: int,
    payload: BoosterServiceUpdate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> BoosterServiceResponse:
    _ensure_booster_user(current_user)
    service = await _get_service_or_404(db, service_id)
    if service.booster_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能修改自己的服务",
        )

    update_data = payload.model_dump(exclude_unset=True)
    target_game_id = update_data.get("game_id", service.game_id)
    target_service_type = update_data.get("service_type", service.service_type)
    game = await _get_game_or_404(
        db,
        target_game_id,
        require_active=target_game_id != service.game_id,
    )
    _validate_service_type(game, target_service_type)

    for field, value in update_data.items():
        setattr(service, field, value)

    await db.flush()
    await db.refresh(service)
    return await sign_urls_in_payload(db, BoosterServiceResponse.model_validate(service), current_user)


@router.delete("/{service_id}", response_model=MessageResponse)
async def delete_service(
    service_id: int,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> MessageResponse:
    _ensure_booster_user(current_user)
    service = await _get_service_or_404(db, service_id)
    if service.booster_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能下架自己的服务",
        )

    service.is_available = False
    await db.flush()
    return MessageResponse(message="服务已下架", success=True)
