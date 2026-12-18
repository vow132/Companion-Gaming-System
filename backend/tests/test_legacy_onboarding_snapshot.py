from app.models.user import BoosterApplicationStatus, User
from app.models.voice_submission import BoosterApplicationHistory
from tests.conftest import auth_header


async def test_legacy_version_zero_application_remains_reviewable(client, registered_user, admin_user, db_session):
    user = await db_session.get(User, registered_user["user"]["id"])
    user.booster_application_version = 0
    user.booster_application_status = BoosterApplicationStatus.PENDING
    history = BoosterApplicationHistory(user_id=user.id, version=0, snapshot={"game_name": "Legacy game", "heroes": []}, status="PENDING")
    db_session.add(history)
    await db_session.commit()
    response = await client.post(f"/admin/moderation/applications/{history.id}/review", headers=auth_header(admin_user),
        json={"version": 0, "approve": True, "review_note": "兼容历史申请审核"})
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 0 and response.json()["status"] == "APPROVED"
