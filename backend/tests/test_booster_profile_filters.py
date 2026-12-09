"""Structured discovery filters keep SQL pagination and public visibility aligned."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import null, update

from app.models.notification import UserPreference
from app.models.product import BoosterProduct, Product, ProductCategory
from app.models.user import User, UserRole
from app.services import product_service
from tests.conftest import auth_header


LOCAL = timezone(timedelta(hours=8))


@pytest.fixture
async def profiles(db_session):
    users = {}
    for name in ("MatchedAlpha", "MatchedBeta", "Substring", "NullFields", "EmptyFields", "Hidden", "Inactive", "Private", "Customer"):
        user = User(
            email=f"{name.lower()}@filters.test", username=name, hashed_password="test-only",
            role=UserRole.USER if name == "Customer" else UserRole.BOOSTER,
            booster_level="ACE" if name in ("MatchedAlpha", "MatchedBeta", "Hidden", "Inactive", "Private") else "NORMAL",
            work_status="BUSY" if name == "Substring" else "RESTING" if name == "NullFields" else "AVAILABLE",
            profile_hidden=name == "Hidden", is_active=name != "Inactive",
            heroes=["李白", "a%_"] if name not in ("Substring", "NullFields", "EmptyFields") else ["李白传"] if name == "Substring" else [],
            rank_tags=["王者"] if name not in ("Substring", "NullFields", "EmptyFields") else ["荣耀王者"] if name == "Substring" else [],
            regular_hours=[],
        )
        db_session.add(user)
        users[name] = user
    await db_session.flush()
    for name in ("MatchedAlpha", "Hidden", "Inactive", "Private", "Customer"):
        users[name].voice_url = f"/uploads/voices/{users[name].id}/intro.mp3"
        users[name].voice_duration_ms = 1000
        users[name].regular_hours = [{"weekday": 0, "start": "20:00", "end": "22:00"}]
    users["MatchedBeta"].regular_hours = [{"weekday": 6, "start": "22:00", "end": "02:00"}]
    users["Substring"].voice_url = ""
    users["Substring"].regular_hours = [{"weekday": 0, "start": "23:00", "end": "02:00"}]
    users["EmptyFields"].voice_url = "   "
    db_session.add(UserPreference(user_id=users["Private"].id, profile_visible=False))
    await db_session.flush()
    # Cover actual SQL NULL as well as the JSON null used by legacy ORM rows.
    await db_session.execute(update(User).where(User.id == users["NullFields"].id).values(
        heroes=null(), rank_tags=null(), regular_hours=null(),
    ))
    await db_session.commit()
    return users


async def _listing(client, **params):
    response = await client.get("/boosters", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _ids(data):
    return {item["id"] for item in data["items"]}


@pytest.mark.parametrize("params", [
    {"hero": "李白"}, {"rank_tag": "王者"}, {"hero": "  李白  ", "rank_tag": " 王者 "}, {"hero": "a%_"},
])
async def test_tags_match_exact_json_members_and_trim_query(client, profiles, params):
    data = await _listing(client, **params)
    expected = {profiles[name].id for name in ("MatchedAlpha", "MatchedBeta")}
    assert _ids(data) == expected and data["total"] == 2


@pytest.mark.parametrize("params", [{"hero": "李"}, {"rank_tag": "荣耀"}, {"hero": "a"}, {"hero": "A%_"}])
async def test_tags_do_not_match_substrings_wildcards_or_different_case(client, profiles, params):
    data = await _listing(client, **params)
    assert data["items"] == [] and data["total"] == 0 and data["pages"] == 0


async def test_voice_boolean_false_and_empty_or_null_fields_are_not_ignored(client, profiles):
    yes = await _listing(client, has_voice="true")
    no = await _listing(client, has_voice="false")
    assert _ids(yes) == {profiles["MatchedAlpha"].id} and yes["total"] == 1
    assert _ids(no) == {profiles[name].id for name in ("MatchedBeta", "Substring", "NullFields", "EmptyFields")}
    assert no["total"] == 4
    assert (await _listing(client))["total"] == 5


@pytest.mark.parametrize("instant,names", [
    ("2026-12-06T21:59", set()),
    ("2026-12-06T22:00", {"MatchedBeta"}),
    ("2026-12-07T00:00", {"MatchedBeta"}),
    ("2026-12-07T01:59", {"MatchedBeta"}),
    ("2026-12-07T02:00", set()),
    ("2026-12-07T19:59", set()),
    ("2026-12-07T20:00", {"MatchedAlpha"}),
    ("2026-12-07T21:59", {"MatchedAlpha"}),
    ("2026-12-07T22:00", set()),
    ("2026-12-07T23:00", {"Substring"}),
    ("2026-12-08T00:00", {"Substring"}),
    ("2026-12-08T02:00", set()),
])
async def test_current_hours_use_utc8_and_end_exclusive_including_week_wrap(client, profiles, monkeypatch, instant, names):
    current = datetime.fromisoformat(instant).replace(tzinfo=LOCAL)
    monkeypatch.setattr(product_service, "_booster_local_now", lambda: current)
    yes = await _listing(client, available_now="true")
    no = await _listing(client, available_now="false")
    expected = {profiles[name].id for name in names}
    visible = {profiles[name].id for name in ("MatchedAlpha", "MatchedBeta", "Substring", "NullFields", "EmptyFields")}
    assert _ids(yes) == expected and yes["total"] == len(expected)
    assert _ids(no) == visible - expected and no["total"] == len(visible - expected)


async def test_json_null_missing_slots_and_empty_hours_do_not_match(client, profiles, db_session, monkeypatch):
    # SQL NULL, JSON null and empty arrays all mean no configured hours.
    profiles["EmptyFields"].regular_hours = None
    profiles["MatchedBeta"].regular_hours = []
    await db_session.commit()
    monkeypatch.setattr(product_service, "_booster_local_now", lambda: datetime(2026, 12, 7, 20, tzinfo=LOCAL))
    assert _ids(await _listing(client, available_now="true")) == {profiles["MatchedAlpha"].id}
    data = await _listing(client, available_now="false")
    assert {profiles["NullFields"].id, profiles["EmptyFields"].id, profiles["MatchedBeta"].id}.issubset(_ids(data))


def test_server_regular_hours_clock_has_utc8_offset():
    assert product_service._booster_local_now().utcoffset() == timedelta(hours=8)


async def test_multiple_recurring_slots_do_not_duplicate_paginated_profiles(client, profiles, db_session, monkeypatch):
    profiles["MatchedAlpha"].regular_hours = [
        {"weekday": 0, "start": "20:00", "end": "21:00"},
        {"weekday": 0, "start": "21:00", "end": "22:00"},
        {"weekday": 1, "start": "21:00", "end": "22:00"},
    ]
    await db_session.commit()
    monkeypatch.setattr(product_service, "_booster_local_now", lambda: datetime(2026, 12, 7, 21, tzinfo=LOCAL))
    data = await _listing(client, available_now="true", page_size=1)
    assert _ids(data) == {profiles["MatchedAlpha"].id} and data["total"] == 1 and data["pages"] == 1


async def test_combined_filters_keep_count_sort_and_pagination_sql_consistent(client, profiles):
    params = {"hero": "李白", "rank_tag": "王者", "level": "ACE", "work_status": "AVAILABLE", "q": "Matched", "page_size": 1}
    seen = []
    for page in (1, 2, 3):
        data = await _listing(client, **params, page=page)
        assert data["total"] == 2 and data["pages"] == 2
        seen.extend(item["id"] for item in data["items"])
    assert seen == [profiles["MatchedAlpha"].id, profiles["MatchedBeta"].id]
    assert _ids(await _listing(client, **params, has_voice="false")) == {profiles["MatchedBeta"].id}
    assert _ids(await _listing(client, q=str(profiles["Substring"].id))) == {profiles["Substring"].id}
    assert (await _listing(client, hero="李白", work_status="RESTING"))["total"] == 0


async def test_existing_product_category_filters_compose_with_tags(client, profiles, db_session):
    category = ProductCategory(name="Tag category")
    db_session.add(category)
    await db_session.flush()
    product = Product(title="Tag service", category_id=category.id)
    db_session.add(product)
    await db_session.flush()
    db_session.add_all([BoosterProduct(booster_id=profiles[name].id, product_id=product.id) for name in ("MatchedBeta", "Hidden")])
    await db_session.commit()
    for params in ({"category_id": category.id}, {"product_id": product.id}, {"category_id": category.id, "product_id": product.id}):
        data = await _listing(client, hero="李白", **params)
        assert _ids(data) == {profiles["MatchedBeta"].id} and data["total"] == 1


@pytest.mark.parametrize("params", [
    {"hero": " "}, {"rank_tag": " "}, {"hero": "英" * 41}, {"rank_tag": "段" * 41},
    {"has_voice": "invalid"}, {"available_now": "invalid"},
])
async def test_filter_validation_rejects_invalid_tags_and_booleans(client, params):
    assert (await client.get("/boosters", params=params)).status_code == 422


async def test_tag_length_limit_is_applied_after_whitespace_trimming(client, profiles, db_session):
    profiles["MatchedAlpha"].heroes = ["英" * 40]
    await db_session.commit()
    assert _ids(await _listing(client, hero=" " + "英" * 40 + " ")) == {profiles["MatchedAlpha"].id}


async def test_self_and_owner_details_pass_actual_viewer_to_voice_signing(client, booster_user, db_session):
    owner = await db_session.get(User, booster_user["user"]["id"])
    owner.profile_hidden = True
    owner.voice_url = f"/uploads/voices/{owner.id}/self.mp3"
    owner.voice_duration_ms = 1000
    await db_session.commit()
    headers = auth_header(booster_user)
    updated = await client.patch("/boosters/me/profile", headers=headers, json={"heroes": ["李白"]})
    assert updated.status_code == 200, updated.text
    assert updated.json()["voice_url"].startswith(owner.voice_url + "?")
    assert "review_expires=" in updated.json()["voice_url"]
    own_detail = await client.get(f"/boosters/{owner.id}", headers=headers)
    assert own_detail.status_code == 200, own_detail.text
    assert "review_expires=" in own_detail.json()["voice_url"]
    assert (await client.get(f"/boosters/{owner.id}")).status_code == 404
