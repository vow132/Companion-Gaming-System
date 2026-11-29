"""
管理端：商品分类、平台商品与规格、打手等级与角色（老板端，2026-11-29）。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from app.api.deps import DatabaseSession, get_current_admin
from app.models.user import User, UserRole
from app.schemas.product import (
    AdminBoosterProfileUpdate,
    ProductCategoryCreate,
    ProductCategoryResponse,
    ProductCategoryUpdate,
    ProductCreate,
    ProductDetail,
    ProductListResponse,
    ProductUpdate,
)
from app.schemas.user import MessageResponse
from app.services.file_service import save_image_bytes, validate_image_upload
from app.services.product_service import ProductSort, get_product_service
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/admin", tags=["管理端-商品"])

AdminUser = Annotated[User, Depends(get_current_admin)]


# ── 分类 ─────────────────────────────────────────────────────────────────


@router.get("/product-categories", response_model=list[ProductCategoryResponse])
async def admin_list_categories(db: DatabaseSession, _: AdminUser) -> list[ProductCategoryResponse]:
    return await get_product_service(db).list_categories(active_only=False)


@router.post(
    "/product-categories",
    response_model=ProductCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_category(
    payload: ProductCategoryCreate, db: DatabaseSession, _: AdminUser
) -> ProductCategoryResponse:
    category = await get_product_service(db).create_category(payload)
    return ProductCategoryResponse.model_validate(category)


@router.put("/product-categories/{category_id}", response_model=ProductCategoryResponse)
async def admin_update_category(
    category_id: int, payload: ProductCategoryUpdate, db: DatabaseSession, _: AdminUser
) -> ProductCategoryResponse:
    category = await get_product_service(db).update_category(category_id, payload)
    return ProductCategoryResponse.model_validate(category)


@router.delete("/product-categories/{category_id}", response_model=MessageResponse)
async def admin_delete_category(
    category_id: int, db: DatabaseSession, _: AdminUser
) -> MessageResponse:
    await get_product_service(db).delete_category(category_id)
    return MessageResponse(message="分类已删除，原分类下的商品变为未分类")


# ── 商品 ─────────────────────────────────────────────────────────────────


@router.get("/products", response_model=ProductListResponse)
async def admin_list_products(
    db: DatabaseSession,
    _: AdminUser,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: ProductSort = "default",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProductListResponse:
    response = await get_product_service(db).list_products(
        category_id=category_id,
        q=q,
        sort=sort,
        page=page,
        page_size=page_size,
        active_only=False,
    )
    return await sign_urls_in_payload(db, response)


@router.get("/products/{product_id}", response_model=ProductDetail)
async def admin_get_product(product_id: int, db: DatabaseSession, _: AdminUser) -> ProductDetail:
    service = get_product_service(db)
    product = await service.get_product(product_id, active_only=False)
    return await service.product_detail(product, None, include_inactive_skus=True)


@router.post("/products", response_model=ProductDetail, status_code=status.HTTP_201_CREATED)
async def admin_create_product(
    payload: ProductCreate, db: DatabaseSession, _: AdminUser
) -> ProductDetail:
    service = get_product_service(db)
    product = await service.create_product(payload)
    return await service.product_detail(product, None, include_inactive_skus=True)


@router.put("/products/{product_id}", response_model=ProductDetail)
async def admin_update_product(
    product_id: int, payload: ProductUpdate, db: DatabaseSession, _: AdminUser
) -> ProductDetail:
    service = get_product_service(db)
    product = await service.update_product(product_id, payload)
    return await service.product_detail(product, None, include_inactive_skus=True)


@router.delete("/products/{product_id}", response_model=MessageResponse)
async def admin_delete_product(product_id: int, db: DatabaseSession, _: AdminUser) -> MessageResponse:
    await get_product_service(db).delete_product(product_id)
    return MessageResponse(message="商品已下架")


@router.post("/products/upload-image", summary="上传商品图片（封面 / 详情配图）")
async def admin_upload_product_image(
    db: DatabaseSession,
    _: AdminUser,
    image: UploadFile = File(...),
) -> dict[str, str]:
    """返回 ``/uploads/products/<uuid>.<ext>`` 相对 URL，前端写进 cover_images。"""
    data, suffix, content_type = await validate_image_upload(image, max_size_bytes=10 * 1024 * 1024)
    url = await save_image_bytes(data, suffix, "products", db, content_type=content_type)
    return {"url": url}


# ── 打手等级 / 角色 ─────────────────────────────────────────────────────


@router.put("/boosters/{user_id}", response_model=MessageResponse)
async def admin_update_booster(
    user_id: int, payload: AdminBoosterProfileUpdate, db: DatabaseSession, admin: AdminUser
) -> MessageResponse:
    """设置打手等级，或在老板 / 打手之间切换角色（不能改管理员）。"""
    user = await db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    if user.role == UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能修改管理员")
    if payload.role is not None and UserRole(payload.role) != user.role:
        from app.services.user_session_service import invalidate_role_sessions

        await invalidate_role_sessions(db, user)
        user.role = UserRole(payload.role)
    if payload.booster_level is not None:
        user.booster_level = payload.booster_level
    await db.flush()
    role_label = "打手" if user.role == UserRole.BOOSTER else "老板"
    return MessageResponse(message=f"已更新：{user.username}（{role_label}，等级 {user.booster_level}）")
