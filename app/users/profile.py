"""
用户画像：结构化、用户可编辑的长期偏好（对应设计文档“先完成显式可编辑的用户偏好”）。

API 与 Agent 工具共用 ProfileData 做参数校验；user_id 永远来自服务端认证上下文。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.database.models import UserProfile
from app.database.session import SessionLocal
from app.database.mutation import lock_user, mutation_session
from app.memory.facts import TEMPORARY_TEXT, normalize as normalize_fact, one_off_meal, parse_fact, profile_equipment_fact
from app.memory.service import MemoryOpError, active_issues, current_memories, memory_service
from app.rag.schema import EQUIPMENT, LEVELS, EquipmentName, LevelName, enum_desc, label, normalize
from app.utils.time import utcnow

GOALS: dict[str, tuple[str, ...]] = {
    "muscle_gain": ("增肌",),
    "fat_loss": ("减脂", "减肥"),
    "strength": ("提升力量", "力量"),
    "endurance": ("提升耐力与体能", "耐力", "体能"),
    "general_fitness": ("保持健康", "健康"),
    "rehab": ("康复与体态改善", "康复", "体态"),
}
GENDERS = {"male": ("男",), "female": ("女",), "other": ("其他",)}

GoalName = Literal["muscle_gain", "fat_loss", "strength", "endurance", "general_fitness", "rehab"]

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
DIETARY_FIELDS = {
    "dietary_preferences": "饮食偏好",
    "dietary_habits": "饮食习惯",
    "dietary_restrictions": "饮食限制",
}


class ProfileData(BaseModel):
    """所有字段可选；更新时只写入非空字段。"""

    model_config = ConfigDict(extra="ignore")

    gender: Literal["male", "female", "other"] | None = Field(None, description="性别")
    age: int | None = Field(None, ge=10, le=100, description="年龄")
    height_cm: float | None = Field(None, ge=100, le=250, description="身高（厘米）")
    weight_kg: float | None = Field(None, ge=25, le=300, description="体重（公斤）")
    goal: GoalName | None = Field(None, description="主要训练目标。可选值：" + enum_desc(GOALS))
    experience_level: LevelName | None = Field(
        None, description="训练水平。可选值：" + enum_desc(LEVELS)
    )
    training_days_per_week: int | None = Field(None, ge=1, le=7, description="每周可训练天数")
    session_minutes: int | None = Field(None, ge=15, le=240, description="每次训练可用时长（分钟）")
    equipment: list[EquipmentName] | None = Field(
        None,
        max_length=12,
        description="可用器械（整体替换原列表）。可选值：" + enum_desc(EQUIPMENT),
    )
    training_location: Literal["gym", "home", "bodyweight", "custom"] | None = Field(
        None, description="训练场景：gym 商业健身房；home 家庭；bodyweight 徒手；custom 自定义。未知时先询问用户。"
    )
    excluded_equipment: list[EquipmentName] | None = Field(None, max_length=12, description="不可用器械类别，整体替换；只缺某台机器时不要排除整个 machine 类别")
    injuries: list[ShortText] | None = Field(
        None, max_length=10, description="伤病或身体限制（整体替换原列表），如“左膝半月板旧伤”"
    )
    dietary_preferences: list[ShortText] | None = Field(
        None, max_length=10, description="长期口味与食材喜好，如“喜欢清淡”“不喜欢香菜”。整体替换，空列表清空。"
    )
    dietary_habits: list[ShortText] | None = Field(
        None, max_length=10, description="长期用餐时间、餐次和备餐习惯，如“工作日午餐常点外卖”。整体替换，空列表清空。"
    )
    dietary_restrictions: list[ShortText] | None = Field(
        None, max_length=10, description="明确的饮食限制，如“花生过敏”“不吃奶制品”“纯素”。整体替换，空列表清空。"
    )
    notes: str | None = Field(None, max_length=500, description="其他备注")

    @field_validator("goal", mode="before")
    @classmethod
    def _n_goal(cls, v: Any) -> Any:
        return normalize(GOALS, v) or v if isinstance(v, str) else v

    @field_validator("experience_level", mode="before")
    @classmethod
    def _n_level(cls, v: Any) -> Any:
        return normalize(LEVELS, v) or v if isinstance(v, str) else v

    @field_validator("gender", mode="before")
    @classmethod
    def _n_gender(cls, v: Any) -> Any:
        return normalize(GENDERS, v) or v if isinstance(v, str) else v

    @field_validator("equipment", "excluded_equipment", mode="before")
    @classmethod
    def _n_equipment(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [normalize(EQUIPMENT, x) or x if isinstance(x, str) else x for x in v]
        return v


PROFILE_FIELDS = list(ProfileData.model_fields)


async def get_profile(
    user_id: str, *, include_temporary: bool = False, location: str | None = None, with_locations: bool = False,
) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(UserProfile, user_id)
        return await _project_profile(
            db, user_id, row, include_temporary=include_temporary, location=location, with_locations=with_locations,
        )


def _equipment_at(place, rows, issues, *, known=False) -> dict[str, list[str] | None]:
    available, excluded = set(), set()
    for memory in rows:
        fact = memory.fact
        if memory.kind != "equipment" or not fact or fact["location"] != place:
            continue
        item = fact["equipment"]
        if item not in EQUIPMENT or item in available or item in excluded:
            continue
        known = True
        if fact["state"] == "unavailable" or memory.id in issues:
            excluded.add(item)
        else:
            available.add(item)
    return {
        "equipment": sorted(available) if known else None,
        "excluded_equipment": sorted(excluded) if known else None,
    }


async def _project_profile(db, user_id, row, *, include_temporary=False, location=None, with_locations=False):
    profile = {f: getattr(row, f) if row else None for f in PROFILE_FIELDS}
    default_place = profile["training_location"] or "unspecified"
    place = location or default_place
    if location:
        profile["training_location"] = location
    active = await memory_service.active_profile_memories(db, user_id, utcnow())
    rows = [m for m in active if include_temporary or m.scope == "long_term"]
    issues = active_issues(rows)
    ordered = sorted(rows, key=lambda m: (m.scope == "temporary", m.updated_at), reverse=True)
    equipment_known = profile["equipment"] is not None or profile["excluded_equipment"] is not None
    profile.update(_equipment_at(place, ordered, issues, known=equipment_known and place == default_place))
    if with_locations:
        profile["equipment_by_location"] = {
            location: _equipment_at(location, ordered, issues, known=equipment_known and location == default_place)
            for location in ("home", "gym", "custom", "bodyweight", "unspecified")
        }
    habits = [
        f"{m.content}（{m.expires_at:%m-%d} 前有效）" if m.expires_at else m.content
        for m in current_memories(ordered, issues) if m.kind == "dietary_habit"
    ]
    if habits or profile["dietary_habits"] is not None:
        profile["dietary_habits"] = habits
    return profile


async def update_profile(user_id: str, data: ProfileData) -> dict[str, Any]:
    changes = data.model_dump(exclude_none=True)
    async with mutation_session() as db:
        await lock_user(db, user_id)
        row = await db.get(UserProfile, user_id)
        if row is None:
            row = UserProfile(user_id=user_id)
            db.add(row)
        now = utcnow()
        place = changes.get("training_location", row.training_location) or "unspecified"
        pending = False
        if "equipment" in changes or "excluded_equipment" in changes:
            prior = await _project_profile(db, user_id, row, location=place)
            available = changes.get("equipment", prior["equipment"]) or []
            excluded = changes.get("excluded_equipment", prior["excluded_equipment"]) or []
            if "equipment" in changes and "excluded_equipment" not in changes:
                excluded = [item for item in excluded if item not in available]
            entries = [profile_equipment_fact(place, item, item not in excluded)
                       for item in dict.fromkeys([*available, *excluded])]
            pending = await memory_service.replace_profile_facts(
                db, user_id, "equipment", entries, now, location=place,
            )
            if pending:
                changes.pop("equipment", None)
                changes.pop("excluded_equipment", None)
        if "dietary_habits" in changes:
            entries = []
            for content in changes["dietary_habits"]:
                if one_off_meal(content) or TEMPORARY_TEXT.search(normalize_fact(content)):
                    raise MemoryOpError("饮食习惯只保存长期重复的安排。")
                entries.append((content, parse_fact("dietary_habit", content)))
            deferred = await memory_service.replace_profile_facts(
                db, user_id, "dietary_habit", entries, now,
            )
            if deferred:
                changes.pop("dietary_habits")
            pending |= deferred
        for key, value in changes.items():
            setattr(row, key, value)
        row.updated_at = now
        await db.flush()
        profile = await _project_profile(db, user_id, row)
        if pending:
            profile["pending_memory_review"] = True
        return profile


def render_profile(profile: dict[str, Any]) -> str:
    lines = []
    if profile.get("gender"):
        lines.append(f"- 性别：{label(GENDERS, profile['gender'])}")
    if profile.get("age"):
        lines.append(f"- 年龄：{profile['age']}")
    if profile.get("height_cm"):
        lines.append(f"- 身高：{profile['height_cm']} cm")
    if profile.get("weight_kg"):
        lines.append(f"- 体重：{profile['weight_kg']} kg")
    if profile.get("goal"):
        lines.append(f"- 目标：{label(GOALS, profile['goal'])}")
    if profile.get("experience_level"):
        lines.append(f"- 训练水平：{label(LEVELS, profile['experience_level'])}")
    if profile.get("training_days_per_week"):
        lines.append(f"- 每周可训练：{profile['training_days_per_week']} 天")
    if profile.get("session_minutes"):
        lines.append(f"- 每次时长：{profile['session_minutes']} 分钟")
    if profile.get("equipment"):
        names = "、".join(f"{label(EQUIPMENT, e)}({e})" for e in profile["equipment"])
        lines.append(f"- 可用器械：{names}")
    from app.training.equipment import effective_equipment, LOCATIONS
    if profile.get("training_location"):
        lines.append(f"- 训练场景：{LOCATIONS[profile['training_location']]}")
    available = effective_equipment(profile)
    if available is not None:
        lines.append("- 场景计算后的可用器械：" + "、".join(f"{label(EQUIPMENT, x)}({x})" for x in sorted(available)))
    if profile.get("excluded_equipment"):
        lines.append("- 不可用器械：" + "、".join(label(EQUIPMENT, x) for x in profile["excluded_equipment"]))
    if profile.get("injuries"):
        lines.append(f"- 伤病/限制：{'；'.join(profile['injuries'])}")
    for field, name in DIETARY_FIELDS.items():
        if values := profile.get(field):
            lines.append(f"- {name}：{'；'.join(values)}")
    if profile.get("notes"):
        lines.append(f"- 备注：{profile['notes']}")
    if not lines:
        return "（用户尚未填写画像。需要时可询问目标、训练水平、每周可训练天数、器械条件和伤病情况。）"
    return "\n".join(lines)
