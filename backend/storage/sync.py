"""PostgreSQL 建库、启动检查和表结构同步。"""

import asyncpg
from sqlalchemy import (
    Column,
    Connection,
    MetaData,
    UniqueConstraint,
    inspect,
    literal,
    select,
    text,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.schema import (
    AddConstraint,
    CreateColumn,
    SetColumnComment,
    SetTableComment,
)

from uuid_utils.compat import uuid7

from backend.storage.schema import Base, DrawingScope, ProjectRoom


def sync_room_scopes(conn: Connection) -> None:
    """在同一事务中把旧单房间归入默认分组，保留原始编号、审计信息、版本和快照。"""
    rooms = ProjectRoom.__table__
    groups = DrawingScope.__table__
    inspector = inspect(conn)
    if not inspector.has_table(rooms.name) or "scope_id" in {c["name"] for c in inspector.get_columns(rooms.name)}:
        return
    groups.create(conn, checkfirst=True)
    conn.exec_driver_sql("ALTER TABLE b_project_rooms ADD COLUMN scope_id UUID")
    # 旧约束保证每份主图至多一条记录。逐条生成独立 UUIDv7，避免数据库版本依赖。
    for row in conn.execute(select(rooms)).mappings():
        snapshot = row.snapshot
        scope_id = uuid7()
        conn.execute(groups.insert().values(
            id=scope_id, project_id=row.project_id, file_id=row.file_id, version=1,
            floor="未指定楼层", zone="默认区域", scheme="方案 A",
            created_by=row.created_by, updated_by=row.updated_by,
            basis={
                "unit": snapshot["scope"]["unit"], "calibration": snapshot["scope"].get("calibration"),
                "to_mm": snapshot["to_mm"], "to_source": snapshot["to_source"],
            },
        ))
        # 使用原生更新避免触发 ORM 的更新时间默认值。
        conn.execute(text("UPDATE b_project_rooms SET scope_id=:scope WHERE id=:room"), {"scope": scope_id, "room": row.id})
    conn.exec_driver_sql("ALTER TABLE b_project_rooms ALTER COLUMN scope_id SET NOT NULL")
    for fk in rooms.foreign_key_constraints:
        if "scope_id" in fk.columns:
            conn.execute(AddConstraint(fk, isolate_from_table=False))
    for index in rooms.indexes:
        index.create(conn, checkfirst=True)
    # 只解除旧版项目与文件二列唯一约束，不触碰主键或其他自定义约束。
    for constraint in inspect(conn).get_unique_constraints(rooms.name):
        if constraint["column_names"] == ["project_id", "file_id"]:
            name = conn.dialect.identifier_preparer.quote(constraint["name"])
            conn.exec_driver_sql(f"ALTER TABLE b_project_rooms DROP CONSTRAINT {name}")


def _add_column(conn: Connection, column: Column) -> None:
    """安全补建缺失列，无法为已有记录填充必填值时中止同步。"""
    table = column.table
    fmt = conn.dialect.identifier_preparer
    name = fmt.format_table(table)
    definition = str(CreateColumn(column).compile(dialect=conn.dialect))
    temporary_default = False
    if not column.nullable and column.server_default is None:
        if column.default is not None and column.default.is_scalar:
            # 仅回填常量，不能为旧记录执行 Python 工厂或业务逻辑。
            value = literal(column.default.arg, type_=column.type).compile(
                dialect=conn.dialect, compile_kwargs={"literal_binds": True}
            )
            definition += f" DEFAULT {value}"
            temporary_default = True
        elif conn.scalar(select(1).select_from(table).limit(1)):
            raise RuntimeError(
                f"Cannot add required column {table.name}.{column.name} to a nonempty table. "
                "Provide a server_default or backfill existing rows first."
            )
    conn.exec_driver_sql(f"ALTER TABLE {name} ADD COLUMN {definition}")
    if temporary_default:
        conn.exec_driver_sql(f"ALTER TABLE {name} ALTER COLUMN {fmt.quote(column.name)} DROP DEFAULT")


def sync_tables(conn: Connection, metadata: MetaData) -> None:
    """检查 ORM 管理的表，保留额外列和表，补建缺失结构。"""
    if metadata is Base.metadata:
        sync_room_scopes(conn)
    inspector = inspect(conn)
    existing = sorted(set(inspector.get_table_names()).intersection(metadata.tables))
    if not existing:
        metadata.create_all(conn)
        return

    columns = inspector.get_multi_columns(filter_names=existing)
    keys = inspector.get_multi_pk_constraint(filter_names=existing)
    comments = inspector.get_multi_table_comment(filter_names=existing)
    added = {}
    for name in existing:
        table = metadata.tables[name]
        key = (None, name)
        current = {col["name"]: col for col in columns[key]}
        if keys[key]["constrained_columns"] != table.primary_key.columns.keys():
            raise RuntimeError(f"The primary key of {name} does not match the ORM definition.")
        if table.comment and comments[key]["text"] != table.comment:
            conn.execute(SetTableComment(table))
        for col in table.columns:
            if col.name not in current:
                _add_column(conn, col)
                added.setdefault(table, set()).add(col.name)
            else:
                actual = current[col.name]
                expected_type = col.type.compile(dialect=conn.dialect)
                actual_type = actual["type"].compile(dialect=conn.dialect)
                if expected_type != actual_type or actual["nullable"] != col.nullable:
                    raise RuntimeError(
                        f"Column mismatch for {name}.{col.name}. "
                        f"Found {actual_type} (nullable={actual['nullable']}), "
                        f"expected {expected_type} (nullable={col.nullable})."
                    )
            if col.comment and current.get(col.name, {}).get("comment") != col.comment:
                conn.execute(SetColumnComment(col))

    # 先创建所有被引用的表，再补新增列关联的约束，支持跨表引用。
    metadata.create_all(conn)
    for table, names in added.items():
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint) and names.intersection(constraint.columns.keys()):
                conn.execute(AddConstraint(constraint, isolate_from_table=False))
        for index in table.indexes:
            if names.intersection(index.columns.keys()):
                index.create(conn, checkfirst=True)
    for table, names in added.items():
        for constraint in table.foreign_key_constraints:
            if names.intersection(constraint.columns.keys()):
                conn.execute(AddConstraint(constraint, isolate_from_table=False))


async def _create_database(engine: AsyncEngine) -> None:
    """仅当目标库不存在时访问维护库，CREATE DATABASE 必须在事务外运行。"""
    url = engine.url
    name = url.database
    admin = await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database="postgres",
        timeout=5,
    )
    try:
        # 多进程同时首次启动时，持锁再检查。连接关闭后释放会话锁。
        await admin.execute("SELECT pg_advisory_lock(hashtext($1))", f"draw-pivot:{name}")
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", name):
            statement = await admin.fetchval("SELECT format('CREATE DATABASE %I', $1::text)", name)
            await admin.execute(statement)
    finally:
        await admin.close()


def sync_font_scopes(connection: Connection) -> None:
    """把旧系统字体目录转为系统归属，保留原接口编号、授权、启停及审计人员。"""
    if "license_confirmed" not in {col["name"] for col in inspect(connection).get_columns("s_cad_fonts")}:
        return
    # 调用方持有结构同步锁，迁移在同一事务中完成。异常时旧表及约束一并恢复。
    connection.exec_driver_sql("LOCK TABLE s_cad_fonts IN ACCESS EXCLUSIVE MODE")
    connection.exec_driver_sql("""
        INSERT INTO r_cad_font_scopes
            (id, font_id, scope_type, font_name, is_enabled, license_confirmed,
             created_at, created_by, updated_at, updated_by)
        SELECT id, id, 'SYSTEM', file_name, is_enabled, license_confirmed,
               created_at, created_by, updated_at, updated_by FROM s_cad_fonts
    """)
    connection.exec_driver_sql("DROP INDEX IF EXISTS uq_cad_fonts_upload_sha256")
    connection.exec_driver_sql("""
        ALTER TABLE s_cad_fonts
        DROP CONSTRAINT IF EXISTS s_cad_fonts_file_name_key,
        ADD CONSTRAINT uq_cad_fonts_sha256 UNIQUE (sha256),
        DROP COLUMN license_confirmed
    """)


def _create_tables(connection: Connection) -> None:
    """持事务级锁同步表结构并升级旧资源表，避免多个进程重复变更。"""
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('draw-pivot:schema'))"))
    sync_tables(connection, Base.metadata)
    sync_font_scopes(connection)
    # 仅移除已废弃的两列及其表内约束，不级联删除外部依赖，其他未建模的列仍保留。
    columns = {column["name"] for column in inspect(connection).get_columns("s_resources")}
    if columns.intersection({"parent_id", "order_index"}):
        connection.exec_driver_sql(
            "ALTER TABLE s_resources DROP COLUMN IF EXISTS parent_id, DROP COLUMN IF EXISTS order_index"
        )


async def init_db_schema(engine: AsyncEngine) -> None:
    """启动时检查数据库，并在同一事务中补建表、列和相关约束。"""
    name = engine.url.database
    if not name or not name.strip() or "\x00" in name or len(name.encode("utf-8")) > 63:
        raise ValueError("DB_NAME must be a valid PostgreSQL database name of 1 to 63 bytes.")
    try:
        connection = await engine.connect()
    except (DBAPIError, asyncpg.InvalidCatalogNameError) as exc:
        # 仅在 PostgreSQL 明确报告目标库不存在时建库，认证失败等错误直接上抛。
        if getattr(getattr(exc, "orig", exc), "sqlstate", None) != "3D000":
            raise
        await _create_database(engine)
        connection = await engine.connect()

    try:
        async with connection.begin():
            await connection.run_sync(_create_tables)
    finally:
        await connection.close()
