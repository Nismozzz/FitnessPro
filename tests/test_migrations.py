"""Exercise real CLI migrations in isolated databases, never the developer DB."""
import os
import subprocess
import sys


def cli(url, *args):
    run_module(url, 'alembic', *args)


def run_module(url, module, *args):
    result = subprocess.run([sys.executable, '-m', module, *args],
                            env={**os.environ, 'DATABASE_URL': url},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_upgrade_downgrade_and_schema_parity(tmp_path):
    import json
    import sqlite3

    path = tmp_path / 'migration.db'
    url = f'sqlite+aiosqlite:///{path}'
    cli(url, 'upgrade', '0001')
    with sqlite3.connect(path) as db:
        assert db.execute('select version_num from alembic_version').fetchone() == ('0001',)
        db.execute("insert into users values ('test', 'tester', 'hash', '2026-11-18')")
        db.execute("insert into user_profiles (user_id, goal, updated_at) values ('test', 'fat_loss', '2026-11-18')")
        for mid, content in [('knee', '左膝有旧伤'), ('leg', '腿好了')]:
            db.execute(
                "insert into memories (id, user_id, kind, content, scope, status, source, created_at, updated_at) "
                "values (?, 'test', 'injury', ?, 'long_term', 'active', 'manual', '2026-11-18', '2026-11-18')",
                (mid, content),
            )
    cli(url, 'upgrade', 'head')
    cli(url, 'upgrade', 'head')
    cli(url, 'check')
    with sqlite3.connect(path) as db:
        assert db.execute('select version_num from alembic_version').fetchone() == ('0006',)
        assert db.execute('select username from users').fetchone() == ('tester',)
        assert db.execute(
            'select goal, dietary_preferences, dietary_habits, dietary_restrictions from user_profiles'
        ).fetchone() == ('fat_loss', None, None, None)
        key, fact = db.execute("select conflict_key, fact from memories where id='knee'").fetchone()
        assert key == 'knee|left|' and json.loads(fact)['state'] == 'injured'
        assert db.execute("select fact from memories where id='leg'").fetchone() == (None,)
    cli(url, 'downgrade', '0001')
    with sqlite3.connect(path) as db:
        assert db.execute('select goal from user_profiles').fetchone() == ('fat_loss',)
        assert all(not row[1].startswith('dietary_') for row in db.execute('pragma table_info(user_profiles)'))
    cli(url, 'downgrade', 'base')
    with sqlite3.connect(path) as db:
        assert db.execute("select name from sqlite_master where type='table'").fetchall() == [('alembic_version',)]
    cli(url, 'upgrade', 'head')


def test_adopt_legacy_preserves_data_and_adds_profile_fields(tmp_path):
    import sqlite3

    path = tmp_path / 'legacy.db'
    url = f'sqlite+aiosqlite:///{path}'
    cli(url, 'upgrade', '0001')
    with sqlite3.connect(path) as db:
        db.execute('drop table alembic_version')
        db.execute('alter table user_profiles drop column training_location')
        db.execute('alter table user_profiles drop column excluded_equipment')
        db.execute("insert into users values ('test', 'tester', 'hash', '2026-11-18')")
    run_module(url, 'scripts.adopt_legacy_db')
    cli(url, 'upgrade', 'head')
    cli(url, 'check')
    with sqlite3.connect(path) as db:
        assert db.execute('select username from users').fetchone() == ('tester',)


def test_profile_and_memory_backfill_from_0005(tmp_path):
    import json
    import sqlite3

    path = tmp_path / "habits.db"
    url = f"sqlite+aiosqlite:///{path}"
    cli(url, "upgrade", "0005")
    with sqlite3.connect(path) as db:
        db.execute("insert into users values ('test', 'tester', 'hash', '2026-11-18')")
        db.execute(
            "insert into user_profiles (user_id, training_location, equipment, dietary_habits, updated_at) "
            "values ('test', 'home', ?, ?, '2026-11-18')",
            (json.dumps(["dumbbell"]), json.dumps(["工作日午餐常点外卖"])),
        )
        db.execute(
            "insert into memories (id, user_id, kind, content, scope, status, source, created_at, updated_at) "
            "values ('old', 'test', 'equipment', '家里没有哑铃', 'long_term', 'active', 'manual', '2026-11-18', '2026-11-18')",
        )
    cli(url, "upgrade", "head")
    with sqlite3.connect(path) as db:
        equipment = db.execute("select conflict_key, fact from memories where kind='equipment'").fetchall()
        assert {key for key, _ in equipment} == {"home|dumbbell"}
        assert {json.loads(fact)["state"] for _, fact in equipment} == {"available", "unavailable"}
        assert db.execute("select conflict_key from memories where kind='dietary_habit'").fetchone() == (
            "workday|lunch|source",
        )
    cli(url, "downgrade", "0005")
    with sqlite3.connect(path) as db:
        assert db.execute("select id, fact from memories").fetchall() == [("old", None)]
