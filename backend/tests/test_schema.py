import asyncio
import os
import re
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    MetaData,
    String,
    Table,
    Uuid,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid_utils.compat import uuid7

from backend.core.config import get_settings
from backend.storage import sync
from backend.storage.database import create_engine
from backend.storage.schema import (
    Base,
    BaseEntity,
    Project,
    ProjectEvent,
    ProjectFile,
    Revision,
    RevisionFile,
    User,
)
from backend.storage.sync import init_db_schema, sync_tables


def test_schema_registry():
    assert set(Base.metadata.tables) == {
        "s_users",
        "s_sessions",
        "b_projects",
        "r_project_members",
        "l_project_events",
        "b_project_files",
        "r_message_files",
        "b_messages",
        "b_revisions",
        "r_revision_files",
        "b_questions",
        "b_decisions",
        "s_jobs",
        "b_artifacts",
    }
    assert {m.local_table for m in Base.registry.mappers} == set(
        Base.metadata.tables.values()
    )


def test_project_audit_and_business_fields():
    assert "uploaded_by" not in ProjectFile.__table__.c
    assert "actor_id" not in ProjectEvent.__table__.c
    assert Project.__table__.c.last_activity_at.onupdate is None
    for table, field in (
        ("b_projects", "owner_id"),
        ("b_messages", "sender_id"),
        ("b_decisions", "decided_by"),
        ("b_revisions", "confirmed_by"),
    ):
        assert (
            Base.metadata.tables[table]
            .c[field]
            .references(Base.metadata.tables["s_users"].c.id)
        )


def test_entity_audit_fields_and_chinese_comments():
    chinese = re.compile(r"[\u4e00-\u9fff]")
    for mapper in Base.registry.mappers:
        assert issubclass(mapper.class_, BaseEntity)
        table = mapper.local_table
        assert table.primary_key.columns.keys() == ["id"]
        assert table.autoincrement_column is None
        assert isinstance(table.c.id.type, Uuid)
        assert table.c.id.default.arg(None).version == 7
        assert all(isinstance(fk.parent.type, Uuid) for fk in table.foreign_keys)
        assert chinese.search(table.comment or ""), table.name
        for column in table.columns:
            assert chinese.search(column.comment or ""), str(column)
        assert table.c.created_at.server_default is not None
        assert table.c.updated_at.server_default is not None
        assert table.c.updated_at.onupdate is not None
        for field in ("created_by", "updated_by"):
            assert table.c[field].type.length == 64


def check_database_comments(connection):
    inspector = inspect(connection)
    tables = inspector.get_multi_table_comment()
    columns = inspector.get_multi_columns()
    keys = inspector.get_multi_pk_constraint()
    uniques = inspector.get_multi_unique_constraints()
    foreign_keys = inspector.get_multi_foreign_keys()
    for name, table in Base.metadata.tables.items():
        assert tables[None, name]["text"] == table.comment
        actual = {c["name"]: c.get("comment") for c in columns[None, name]}
        assert actual == {c.name: c.comment for c in table.columns}
        assert keys[None, name]["constrained_columns"] == ["id"]
        assert {
            (
                tuple(fk["constrained_columns"]),
                fk["referred_table"],
                tuple(fk["referred_columns"]),
            )
            for fk in foreign_keys[None, name]
        } == {
            (
                tuple(fk.column_keys),
                fk.referred_table.name,
                tuple(e.column.name for e in fk.elements),
            )
            for fk in table.foreign_key_constraints
        }
        for col in columns[None, name]:
            if col["name"] == "id" or table.c[col["name"]].foreign_keys:
                assert isinstance(col["type"], Uuid)
    for name, key in BUSINESS_KEYS.items():
        assert key in [c["column_names"] for c in uniques[None, name]]


BUSINESS_KEYS = {
    "s_sessions": ["token_hash"],
    "r_project_members": ["project_id", "user_id"],
    "r_message_files": ["message_id", "file_id"],
    "r_revision_files": ["revision_id", "file_id"],
}


@pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1", reason="需要独立的 PostgreSQL 测试库"
)
def test_add_columns_and_reject_unsafe_change():
    asyncio.run(check_columns())


async def check_columns():
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with engine.connect() as conn:
            # 全部 DDL 放进临时事务，退出时回滚。
            await conn.run_sync(exercise_sync)
    finally:
        await engine.dispose()


def exercise_sync(conn):
    name = "sync_" + uuid4().hex
    # ORM 检查应拒绝不兼容的主键类型，保留原表。
    incompatible = MetaData()
    Table(name, incompatible, Column("id", Uuid, primary_key=True))
    with conn.begin_nested() as savepoint:
        conn.exec_driver_sql(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)")
        with pytest.raises(RuntimeError, match="INTEGER.*UUID"):
            sync_tables(conn, incompatible)
        assert inspect(conn).get_columns(name)[0]["type"].python_type is int
        savepoint.rollback()

    conn.exec_driver_sql(f"CREATE TABLE {name} (id UUID PRIMARY KEY, legacy TEXT)")
    conn.exec_driver_sql(
        f"INSERT INTO {name} (id, legacy) VALUES ($1, 'keep')", (uuid7(),)
    )
    metadata = MetaData()
    parent = Table(name + "_parent", metadata, Column("id", Uuid, primary_key=True))
    sample = Table(
        name,
        metadata,
        Column("id", Uuid, primary_key=True),
        Column("label", String(32), index=True, comment="标签"),
        Column("parent_id", Uuid, ForeignKey(parent.c.id)),
        Column("stage", String(20), nullable=False, server_default="ready"),
        Column("owner", String(20), nullable=False, default="O'Neil"),
    )
    sync_tables(conn, metadata)
    sync_tables(conn, metadata)
    assert conn.exec_driver_sql(f"SELECT legacy, stage, owner FROM {name}").one() == (
        "keep",
        "ready",
        "O'Neil",
    )
    assert inspect(conn).get_indexes(name)[0]["column_names"] == ["label"]
    assert inspect(conn).get_foreign_keys(name)[0]["referred_table"] == parent.name
    sample.append_column(Column("optional", String))
    sample.append_column(Column("required", String, nullable=False))
    with pytest.raises(RuntimeError, match="required"), conn.begin_nested():
        sync_tables(conn, metadata)
    assert "optional" not in {col["name"] for col in inspect(conn).get_columns(name)}


def test_bad_password_does_not_trigger_creation(monkeypatch):
    engine = create_engine(get_settings())
    maintenance = AsyncMock()
    monkeypatch.setattr(sync, "_create_database", maintenance)
    monkeypatch.setattr(
        type(engine), "connect", AsyncMock(side_effect=asyncpg.InvalidPasswordError())
    )
    with pytest.raises(asyncpg.InvalidPasswordError):
        asyncio.run(init_db_schema(engine))
    maintenance.assert_not_awaited()


@pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1", reason="需要独立的 PostgreSQL 测试库"
)
def test_schema_integration():
    asyncio.run(check_schema())


async def check_schema():
    engine = create_engine(get_settings())
    try:
        await asyncio.gather(init_db_schema(engine), init_db_schema(engine))
        async with AsyncSession(engine) as db:
            connection = await db.connection()
            await connection.run_sync(check_database_comments)

            user = User(username=uuid4().hex, password_hash="unused")
            db.add(user)
            await db.flush()
            assert isinstance(user.id, UUID) and user.id.version == 7
            assert user.created_at is not None and user.updated_at is not None
            assert (user.created_by, user.updated_by) == ("system", "system")
            db.info["audit_actor"] = user.username
            first = Project(name="A", owner_id=user.id)
            second = Project(name="B", owner_id=user.id)
            db.add_all([first, second])
            await db.flush()
            assert first.id.version == second.id.version == 7
            assert first.id != second.id
            assert first.is_completed is False
            assert (first.created_by, first.updated_by) == (
                user.username,
                user.username,
            )

            db.info["audit_actor"] = "agent"
            first.name = "A2"
            await db.flush()
            await db.refresh(first)
            assert (first.created_by, first.updated_by) == (user.username, "agent")
            project_id = await db.scalar(
                insert(Project).values(name="C", owner_id=user.id).returning(Project.id)
            )
            assert project_id.version == 7
            db.info.pop("audit_actor")
            await db.execute(
                update(Project).where(Project.id == project_id).values(name="C2")
            )
            actors = await db.execute(
                select(Project.created_by, Project.updated_by).where(
                    Project.id == project_id
                )
            )
            assert actors.one() == ("agent", "system")

            revision = Revision(
                project_id=first.id, template_version="1", rules_version="1", scope={}
            )
            file = ProjectFile(
                project_id=second.id,
                original_name="a.dwg",
                category="dwg",
                storage_key=uuid4().hex,
                sha256="0" * 64,
                size_bytes=1,
            )
            db.info["audit_actor"] = user.username
            event = ProjectEvent(
                project_id=second.id, was_completed=False, is_completed=True
            )
            db.add_all([revision, file, event])
            await db.flush()
            await db.refresh(file)
            await db.refresh(event)
            assert file.created_by == event.created_by == user.username
            first.active_revision_id = revision.id
            await db.flush()
            db.add(
                RevisionFile(
                    project_id=first.id, revision_id=revision.id, file_id=file.id
                )
            )
            with pytest.raises(IntegrityError) as error:
                await db.flush()
            assert error.value.orig.sqlstate == "23503"
            await db.rollback()
    finally:
        await engine.dispose()
