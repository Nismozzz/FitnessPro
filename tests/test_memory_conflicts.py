"""Conflict detection across prompt, API, migration data, and concurrent confirmations."""

import asyncio

import httpx

from app.auth.security import create_access_token
from app.config import settings
from app.database.models import Memory
from app.database.session import SessionLocal
from app.main import app
from app.memory import extractor
from app.memory.facts import conflict_key, parse_fact
from app.memory.service import ACTIVE, ARCHIVED, CANDIDATE, MemoryReviewChanged, memory_service
from app.training.equipment import effective_equipment
from app.users.profile import ProfileData, get_profile, update_profile
from tests.test_integration import make_user


async def add(user, kind, content, **kwargs):
    row, _ = await memory_service.add(user, kind=kind, content=content, source="manual", **kwargs)
    return row


async def test_extraction_conflicts_outside_prompt_and_archives_all_predecessors(db, monkeypatch):
    user = await make_user()
    old = await add(user, "injury", "左膝有旧伤", status=ACTIVE)
    # Simulate a duplicate active record that was backfilled by the migration.
    async with SessionLocal.begin() as session:
        fact = parse_fact("injury", "左膝正在恢复")
        duplicate = Memory(
            user_id=user, kind="injury", content="左膝正在恢复", fact=fact, conflict_key=conflict_key(fact),
            status=ACTIVE, source="manual",
        )
        session.add(duplicate)
    monkeypatch.setattr(settings.memory, "max_active_in_prompt", 0)

    class Extractor:
        async def complete_json(self, messages):
            assert "左膝有旧伤" not in messages[1]["content"]
            return {"operations": [{"kind": "injury", "content": "左膝盖已恢复", "confidence": 0.95}]}

    monkeypatch.setattr(extractor, "get_llm", lambda _: Extractor())
    assert await extractor.extract_memories(
        user_id=user, session_id="session", user_message="我的左膝盖已恢复", assistant_message="了解",
    ) == 1

    url = "/api/v1/memories"
    headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers) as client:
        candidate, = (await client.get(url, params={"status": CANDIDATE})).json()
        assert candidate["fact"]["state"] == "recovered"
        assert {m["id"] for m in candidate["replaces"]} == {old.id, duplicate.id}
        assert set(candidate["replaces_ids"]) == {old.id, duplicate.id}
        assert {m.id for m in await memory_service.list(user, [ACTIVE])} == {old.id, duplicate.id}
        confirm_url = f"{url}/{candidate['id']}/confirm"
        assert (await client.post(confirm_url)).status_code == 409
        confirmed = await client.post(confirm_url, json={"review_token": candidate["review_token"]})
        assert confirmed.status_code == 200
        assert set(confirmed.json()["replaces_ids"]) == {old.id, duplicate.id}

    archived = await memory_service.list(user, [ARCHIVED])
    assert {m.id for m in archived} == {old.id, duplicate.id}
    assert {m.content for m in archived} == {"左膝有旧伤", "左膝正在恢复"}
    monkeypatch.setattr(settings.memory, "max_active_in_prompt", 30)
    active, candidates = await memory_service.for_prompt(user)
    assert [m.content for m in active] == ["左膝盖已恢复"] and candidates == []


async def test_only_one_candidate_can_confirm_against_same_goal_version(db):
    user = await make_user()
    old = await add(user, "goal", "减脂 5 公斤", status=ACTIVE)
    equivalent = await add(user, "goal", "减脂 5 kg")
    assert old.id == equivalent.id
    a = await add(user, "goal", "减脂 3 公斤", status=ACTIVE)
    b = await add(user, "goal", "减脂 2 公斤")
    bench = await add(user, "goal", "卧推 80 公斤", status=ACTIVE)
    assert a.status == b.status == CANDIDATE
    candidates = await memory_service.list_for_review(user, [CANDIDATE])
    results = await asyncio.gather(*(
        memory_service.confirm(user, m["id"], review_token=m["review_token"]) for m in candidates
    ), return_exceptions=True)
    winner, = (result for result in results if isinstance(result, Memory))
    stale, = (result for result in results if isinstance(result, MemoryReviewChanged))
    assert stale
    assert {m.id for m in await memory_service.list(user, [ACTIVE])} == {winner.id, bench.id}
    pending, = await memory_service.list_for_review(user, [CANDIDATE])
    assert [m["id"] for m in pending["replaces"]] == [winner.id]
    assert await memory_service.confirm(user, pending["id"], review_token=pending["review_token"])
    assert {m.id for m in await memory_service.list(user, [ACTIVE])} == {pending["id"], bench.id}


async def test_injuries_require_clarification_and_keep_separate_conditions_and_scopes(db):
    user = await make_user()
    meniscus = await add(user, "injury", "左膝半月板有旧伤", status=ACTIVE)
    tendon = await add(user, "injury", "左膝肌腱疼痛", status=ACTIVE)
    temporary = await add(user, "injury", "今天左膝半月板疼痛", scope="temporary", status=ACTIVE)
    vague = await add(user, "injury", "腿好了", status=ACTIVE)
    generic = await add(user, "injury", "左膝已恢复")
    pending = {m["id"]: m for m in await memory_service.list_for_review(user, [CANDIDATE])}
    assert all(pending[m.id]["needs_clarification"] for m in (vague, generic))
    revised = await memory_service.update_content(user, vague.id, "左膝半月板已恢复")
    assert revised.replaces_ids == [meniscus.id]
    pending = {m["id"]: m for m in await memory_service.list_for_review(user, [CANDIDATE])}
    await memory_service.confirm(user, revised.id, review_token=pending[revised.id]["review_token"])
    assert {m.id for m in await memory_service.list(user, [ACTIVE])} == {revised.id, tendon.id, temporary.id}
    edited = await memory_service.update_content(user, revised.id, "左膝半月板又疼了")
    assert edited.status == CANDIDATE and edited.replaces_ids == [revised.id]


async def test_preference_reversal_matches_alias_and_preserves_distinct_context(db):
    user = await make_user()
    old = await add(user, "preference", "喜欢户外慢跑", status=ACTIVE)
    treadmill = await add(user, "preference", "不喜欢跑步机", status=ACTIVE)
    candidate = await add(user, "preference", "现在不喜欢室外跑步", status=ACTIVE)
    assert candidate.status == CANDIDATE and candidate.replaces_ids == [old.id]
    review, = await memory_service.list_for_review(user, [CANDIDATE])
    await memory_service.confirm(user, candidate.id, review_token=review["review_token"])
    assert {m.id for m in await memory_service.list(user, [ACTIVE])} == {candidate.id, treadmill.id}


async def test_dietary_habit_replaces_profile_source_without_replacing_weekend_or_mealtime(db):
    user = await make_user()
    await update_profile(user, ProfileData(dietary_habits=[
        "工作日午餐常点外卖", "周末午餐经常外食", "工作日通常12点吃午饭",
    ]))
    candidate = await add(user, "dietary_habit", "现在工作日午饭通常自己带饭")
    review, = await memory_service.list_for_review(user, [CANDIDATE])
    assert [m["content"] for m in review["replaces"]] == ["工作日午餐常点外卖"]
    assert "工作日午餐常点外卖" in (await get_profile(user))["dietary_habits"]
    await memory_service.confirm(user, candidate.id, review_token=review["review_token"])
    assert set((await get_profile(user))["dietary_habits"]) == {
        "现在工作日午饭通常自己带饭", "周末午餐经常外食", "工作日通常12点吃午饭",
    }
    edited = await update_profile(user, ProfileData(dietary_habits=["工作日午餐常在食堂吃"]))
    assert edited["dietary_habits"] == ["工作日午餐常在食堂吃"]
    cleared = await update_profile(user, ProfileData(dietary_habits=[]))
    assert cleared["dietary_habits"] == []
    assert not await memory_service.list(user, [ACTIVE])


async def test_temporary_equipment_stays_in_its_location_and_expires(db, monkeypatch):
    from datetime import timedelta
    from app.users import profile as profile_module
    from app.utils.time import utcnow

    user = await make_user()
    await update_profile(user, ProfileData(training_location="home", equipment=["dumbbell"]))
    unclear = await add(user, "equipment", "哑铃卖了", status=ACTIVE)
    assert unclear.status == CANDIDATE
    review, = await memory_service.list_for_review(user, [CANDIDATE])
    assert review["needs_clarification"]
    short = await add(user, "equipment", "这周出差只有弹力带", status=ACTIVE)
    assert short.scope == "temporary"
    home = await get_profile(user, include_temporary=True)
    travel = await get_profile(user, include_temporary=True, location="travel")
    assert effective_equipment(home) == {"dumbbell", "body only"}
    assert effective_equipment(travel) == {"bands", "body only"}
    later = utcnow() + timedelta(days=settings.memory.temporary_ttl_days + 1)
    monkeypatch.setattr(profile_module, "utcnow", lambda: later)
    assert effective_equipment(await get_profile(user, include_temporary=True, location="travel")) is None


async def test_extractor_drops_one_off_dietary_habit_even_if_model_returns_it(db, monkeypatch):
    class Extractor:
        async def complete_json(self, messages):
            return {"operations": [{
                "kind": "dietary_habit", "content": "工作日午餐常点外卖", "confidence": 0.95,
            }]}

    user = await make_user()
    monkeypatch.setattr(extractor, "get_llm", lambda _: Extractor())
    assert await extractor.extract_memories(
        user_id=user, session_id="session", user_message="今天午餐点了外卖", assistant_message="了解",
    ) == 0
    assert not await memory_service.list(user)
