"""User profile and booster-application endpoints."""

from uuid import uuid4
import json

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DatabaseSession, OptionalCurrentUser
from app.models.booster_service import BoosterService
from app.models.user import BoosterApplicationStatus, User, UserRole
from app.models.voice_submission import BoosterApplicationHistory
from app.schemas.admin import BoosterApplicationResponse
from app.schemas.booster_service import BoosterServiceResponse
from app.schemas.user import BoosterProfileResponse
from app.services import storage_service
from app.services.credit_service import get_credit_service
from app.services.file_service import validate_image_upload
from app.services.profile_visibility import profile_access_condition
from app.services.url_signing import sign_urls_in_payload
from app.services.user_service import get_user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/me/avatar", summary="上传头像")
async def upload_avatar(current_user: CurrentUser, db: DatabaseSession, image: UploadFile = File(...)):
    from app.api.rate_limit import enforce_user_limit
    await enforce_user_limit(current_user.id, "avatar_upload", 10, 300, code="upload_rate_limited")
    data, suffix, content_type = await validate_image_upload(image, max_size_bytes=5 * 1024 * 1024)
    key = f"avatars/{current_user.id}/{uuid4().hex}{suffix}"
    await storage_service.save_bytes(data, key, content_type, db)
    current_user.avatar_url = f"/uploads/{key}"
    await db.flush()
    return await sign_urls_in_payload(db, {"url": current_user.avatar_url}, current_user)


def _map_application_response(user: User) -> BoosterApplicationResponse:
    return BoosterApplicationResponse(
        version=user.booster_application_version,
        user_id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
        status=user.booster_application_status,
        game_name=user.booster_application_game,
        current_rank=user.booster_application_current_rank,
        target_rank=user.booster_application_target_rank,
        proof_url=user.booster_application_proof_url,
        note=user.booster_application_note,
        booster_quota=user.booster_quota,
        reviewed_by_admin_id=user.reviewed_by_admin_id,
        reviewed_at=user.reviewed_at,
        review_note=user.review_note,
    )


@router.get("/me/booster-application", response_model=BoosterApplicationResponse)
async def get_my_booster_application(current_user: CurrentUser, db: DatabaseSession) -> BoosterApplicationResponse:
    from app.services.onboarding_service import application_payload
    history = await db.scalar(select(BoosterApplicationHistory).where(BoosterApplicationHistory.user_id == current_user.id,
        BoosterApplicationHistory.version == current_user.booster_application_version))
    if history:
        return await sign_urls_in_payload(db, await application_payload(db, history, current_user), current_user)
    return await sign_urls_in_payload(db, _map_application_response(current_user), current_user)


@router.get("/me/booster-application/history")
async def my_application_history(current_user: CurrentUser, db: DatabaseSession):
    from app.services.onboarding_service import application_payload
    rows = (await db.scalars(select(BoosterApplicationHistory).where(BoosterApplicationHistory.user_id == current_user.id)
        .order_by(BoosterApplicationHistory.version.desc()))).all()
    return await sign_urls_in_payload(db, {"items": [await application_payload(db, row, current_user) for row in rows]}, current_user)


@router.get("/me/voice-review")
async def my_voice_review(current_user: CurrentUser, db: DatabaseSession):
    from app.services.voice_service import get_voice_state
    return await sign_urls_in_payload(db, await get_voice_state(db, current_user), current_user)


@router.post("/booster-application", response_model=BoosterApplicationResponse)
async def submit_booster_application(
    db: DatabaseSession,
    current_user: CurrentUser,
    game_name: str = Form(..., min_length=1, max_length=100),
    current_rank: str = Form(..., min_length=1, max_length=50),
    target_rank: str = Form(..., min_length=1, max_length=50),
    note: str | None = Form(default=None, max_length=500),
    proof_image: UploadFile = File(...),
    heroes: str = Form(..., max_length=5000),
    rank_tags: str = Form(default="[]", max_length=5000),
    trial_audio: UploadFile = File(...),
) -> BoosterApplicationResponse:
    current_user = await db.scalar(select(User).where(User.id == current_user.id).with_for_update()
        .execution_options(populate_existing=True))
    if not current_user.is_active or current_user.role != UserRole.USER or current_user.booster_application_status == BoosterApplicationStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="你的代练申请已通过",
        )

    from app.schemas.booster_profile import ProfilePreferences
    from app.services.voice_service import create_voice_submission, prepare_voice
    from app.db.session import register_rollback_asset, wait_for_asset_io
    from app.services.onboarding_service import application_payload, remove_unreferenced_proof
    try:
        preferences = ProfilePreferences(heroes=json.loads(heroes), rank_tags=json.loads(rank_tags))
        if not preferences.heroes:
            raise ValueError("请填写擅长英雄")
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, "英雄与段位须为有效标签列表，英雄至少填写一项") from exc
    game_name, current_rank, target_rank = game_name.strip(), current_rank.strip(), target_rank.strip()
    if not game_name or not current_rank or not target_rank:
        raise HTTPException(400, "游戏与段位不能为空")
    prepared = await prepare_voice(trial_audio)
    image_bytes, suffix, content_type = await validate_image_upload(proof_image, allow_gif=True)
    file_name = f"booster-proof-{current_user.id}-{uuid4().hex}{suffix}"
    proof_url = f"/uploads/{file_name}"
    config = await storage_service.get_storage_config(db)
    user_id = current_user.id
    register_rollback_asset(db, lambda: remove_unreferenced_proof(proof_url, user_id, config))
    try:
        await wait_for_asset_io(storage_service.save_bytes_for_config(image_bytes, file_name, content_type, config))
    except storage_service.StorageError as exc:
        raise HTTPException(503, "申请证明保存失败，请稍后重试") from exc
    voice = await create_voice_submission(db, current_user, prepared, purpose="APPLICATION",
        application_version=(current_user.booster_application_version or 0) + 1)

    user_service = get_user_service(db)
    updated_user = await user_service.submit_booster_application(
        user=current_user,
        game_name=game_name,
        current_rank=current_rank,
        target_rank=target_rank,
        proof_url=proof_url,
        note=note,
        heroes=preferences.heroes, rank_tags=preferences.rank_tags, trial_voice=voice,
    )
    history = await db.scalar(select(BoosterApplicationHistory).where(BoosterApplicationHistory.user_id == updated_user.id,
        BoosterApplicationHistory.version == updated_user.booster_application_version))
    return await sign_urls_in_payload(db, await application_payload(db, history, updated_user), current_user)


@router.get(
    "/{user_id}/profile",
    response_model=BoosterProfileResponse,
    summary="获取代练主页",
    description="获取代练的公开信息、信誉数据和标签",
)
async def get_booster_profile(
    user_id: int,
    db: DatabaseSession,
    viewer: OptionalCurrentUser,
) -> BoosterProfileResponse:
    """Public endpoint: fetch a booster's profile with reputation data."""
    result = await db.execute(select(User).where(User.id == user_id, profile_access_condition(viewer)))
    user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在",
        )

    return BoosterProfileResponse.model_validate(user)


@router.post(
    "/{user_id}/recalculate-credit",
    response_model=BoosterProfileResponse,
    summary="重算信誉分",
    description="管理员触发重新计算代练信誉数据",
)
async def recalculate_credit(
    user_id: int,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> BoosterProfileResponse:
    """Admin-only: recalculate a booster's credit score."""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有管理员可以触发重算",
        )

    credit_service = get_credit_service(db)
    user = await credit_service.recalculate(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="代练不存在",
        )

    return BoosterProfileResponse.model_validate(user)


@router.get(
    "/{user_id}/services",
    response_model=list[BoosterServiceResponse],
    summary="获取代练的服务列表",
    description="获取指定代练发布的所有可用服务",
)
async def get_booster_services(
    user_id: int,
    db: DatabaseSession,
    viewer: OptionalCurrentUser,
) -> list[BoosterServiceResponse]:
    """Public endpoint: list all available services by a booster."""
    result = await db.execute(
        select(BoosterService).join(User, User.id == BoosterService.booster_id).where(
            BoosterService.booster_id == user_id,
            BoosterService.is_available.is_(True),
            profile_access_condition(viewer),
        )
    )
    services = list(result.scalars().all())
    return [BoosterServiceResponse.model_validate(s) for s in services]
