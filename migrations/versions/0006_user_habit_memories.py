"""Backfill preferences, equipment, and eating habits from memories and profiles."""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

from app.memory.facts import (
    TEMPORARY_TEXT, conflict_key, normalize, one_off_meal, parse_fact, profile_equipment_fact,
)
from app.rag.schema import EQUIPMENT

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

KINDS = ("preference", "equipment", "dietary_habit")
MEMORIES = sa.table(
    "memories", sa.column("id"), sa.column("user_id"), sa.column("kind"), sa.column("content"),
    sa.column("source"), sa.column("scope"), sa.column("status"), sa.column("confirmed_at", sa.DateTime()),
    sa.column("updated_at", sa.DateTime()), sa.column("created_at", sa.DateTime()),
    sa.column("fact", sa.JSON(none_as_null=True)), sa.column("conflict_key"),
)
PROFILES = sa.table(
    "user_profiles", sa.column("user_id"), sa.column("training_location"), sa.column("equipment", sa.JSON()),
    sa.column("excluded_equipment", sa.JSON()), sa.column("dietary_habits", sa.JSON()),
    sa.column("updated_at", sa.DateTime()),
)


def upgrade():
    db = op.get_bind()
    confirmed = {}
    for row in db.execute(sa.select(MEMORIES).where(MEMORIES.c.kind.in_(KINDS))):
        if row.scope == "long_term" and TEMPORARY_TEXT.search(normalize(row.content)):
            continue
        fact = parse_fact(row.kind, row.content)
        if fact:
            db.execute(
                MEMORIES.update().where(MEMORIES.c.id == row.id).values(fact=fact, conflict_key=conflict_key(fact))
            )
        if row.status == "active" and row.scope == "long_term":
            confirmed.setdefault((row.user_id, row.kind), []).append((row.content, fact))

    for profile in db.execute(sa.select(PROFILES)):
        location = profile.training_location or "unspecified"
        available, excluded = profile.equipment or [], profile.excluded_equipment or []
        items = dict.fromkeys([*available, *excluded])
        equipment = [profile_equipment_fact(location, item, item not in excluded) for item in items if item in EQUIPMENT]
        habits = []
        for text in profile.dietary_habits or []:
            if one_off_meal(text) or TEMPORARY_TEXT.search(normalize(text)):
                habits.append((text, None))
            else:
                habits.append((text, parse_fact("dietary_habit", text)))
        for kind, entries in (("equipment", equipment), ("dietary_habit", habits)):
            saved = confirmed.setdefault((profile.user_id, kind), [])
            for content, fact in entries:
                if any(fact == prior and (fact or content == original) for original, prior in saved):
                    continue
                db.execute(MEMORIES.insert().values(
                    id=uuid4().hex, user_id=profile.user_id, kind=kind, content=content,
                    source="profile_backfill", scope="long_term", status="active",
                    created_at=profile.updated_at, updated_at=profile.updated_at, confirmed_at=profile.updated_at,
                    fact=fact, conflict_key=conflict_key(fact),
                ))
                saved.append((content, fact))


def downgrade():
    db = op.get_bind()
    db.execute(MEMORIES.delete().where(MEMORIES.c.source == "profile_backfill"))
    db.execute(MEMORIES.update().where(MEMORIES.c.kind.in_(KINDS)).values(fact=None, conflict_key=None))
