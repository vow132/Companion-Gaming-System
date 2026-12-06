"""管理员二次验证与岗位可见的待办摘要。"""
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DatabaseSession, get_current_admin
from app.api.rate_limit import enforce_user_limit
from app.core.security import averify_password
from app.models.user import BoosterApplicationStatus, User
from app.services.admin_security import grant_reauth, permitted

router = APIRouter(prefix="/admin", tags=["admin-security"])


class ReauthRequest(BaseModel):
    password: str = Field(min_length=1, max_length=100)


@router.post("/security/reauth")
async def reauth(payload: ReauthRequest, request: Request,
                 current_admin: Annotated[User, Depends(get_current_admin)]):
    from fastapi import HTTPException
    await enforce_user_limit(current_admin.id, "admin_reauth", 5, 60, code="reauth_rate_limited")
    if not await averify_password(payload.password, current_admin.hashed_password):
        raise HTTPException(403, "管理员密码不正确")
    expiry = await grant_reauth(current_admin, request.state.auth_sid)
    return {"expires_at": expiry.isoformat()}


@router.get("/todos")
async def todos(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)]):
    from app.models.order import ClaimLifecycleStatus, OrderClaim
    from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
    from app.models.publish_permission_request import PublishPermissionRequest, PublishPermissionStatus
    from app.models.withdrawal import WithdrawalRequest, WithdrawalStatus
    result = {"boosterApplications": 0, "publishRequests": 0, "afterSales": 0, "withdrawals": 0, "orders": 0}
    queries = {
        "boosterApplications": ("/admin/users/applications", select(func.count(User.id)).where(User.booster_application_status == BoosterApplicationStatus.PENDING)),
        "publishRequests": ("/admin/publish-permission", select(func.count(PublishPermissionRequest.id)).where(PublishPermissionRequest.status == PublishPermissionStatus.PENDING)),
        "afterSales": ("/admin/after-sales", select(func.count(OrderAfterSale.id)).where(OrderAfterSale.status == AfterSaleStatus.PENDING)),
        "withdrawals": ("/admin/withdrawals", select(func.count(WithdrawalRequest.id)).where(WithdrawalRequest.status == WithdrawalStatus.PENDING)),
        "orders": ("/admin/orders", select(func.count(OrderClaim.id)).where(OrderClaim.status == ClaimLifecycleStatus.DELIVERED)),
    }
    for key, (path, query) in queries.items():
        if permitted(current_admin, path):
            result[key] = int(await db.scalar(query) or 0)
    return result
