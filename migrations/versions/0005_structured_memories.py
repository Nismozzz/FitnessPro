"""Backfill comparable fields for injury and goal memories."""

import sqlalchemy as sa
from alembic import op

from app.memory.facts import conflict_key, parse_fact

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memories", sa.Column("fact", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("memories", sa.Column("conflict_key", sa.String(160), nullable=True))
    op.add_column("memories", sa.Column("replaces_ids", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("memories", sa.Column("edit_of_id", sa.String(32), nullable=True))
    op.create_index("ix_memories_conflict_lookup", "memories", ["user_id", "kind", "scope", "conflict_key"])

    memories = sa.table(
        "memories", sa.column("id"), sa.column("kind"), sa.column("content"),
        sa.column("fact", sa.JSON()), sa.column("conflict_key"),
    )
    db = op.get_bind()
    for row in db.execute(sa.select(memories).where(memories.c.kind.in_(("injury", "goal")))).all():
        fact = parse_fact(row.kind, row.content)
        if fact:
            db.execute(
                memories.update().where(memories.c.id == row.id)
                .values(fact=fact, conflict_key=conflict_key(fact))
            )


def downgrade():
    op.drop_index("ix_memories_conflict_lookup", table_name="memories")
    for name in ("edit_of_id", "replaces_ids", "conflict_key", "fact"):
        op.drop_column("memories", name)
