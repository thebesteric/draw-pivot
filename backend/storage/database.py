from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import ORMExecuteState
from sqlalchemy.orm import Session as OrmSession

from backend.core.config import Settings
from backend.storage.schema import BaseEntity


def create_engine(settings: Settings):
    """根据应用配置创建异步连接池，取出连接时检查可用性。"""
    return create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 5},
    )


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """为请求提供数据库会话，请求结束时释放会话及未提交的事务。"""
    async with request.app.state.sessions() as session:
        yield session


Database = Annotated[AsyncSession, Depends(get_db)]


@event.listens_for(OrmSession, "before_flush")
def _audit_entities(session: OrmSession, flush_context, instances) -> None:
    """在 ORM 刷新前为新增或实际发生修改的实体填入审计人员。"""
    # 每个请求或任务独享一个会话，操作人只来自服务端认证或任务上下文。
    actor = session.info.get("audit_actor", "system")
    for entity in session.new:
        if isinstance(entity, BaseEntity):
            entity.created_by = actor
            entity.updated_by = actor
    for entity in session.dirty:
        if isinstance(entity, BaseEntity) and session.is_modified(entity, include_collections=False):
            entity.updated_by = actor


@event.listens_for(OrmSession, "do_orm_execute")
def _audit_statements(state: ORMExecuteState) -> None:
    """为直接执行的 ORM 写入语句补齐操作人字段。"""
    # 直接执行 ORM insert/update 语句不会触发对象的 flush 事件。
    if not (state.is_insert or state.is_update):
        return
    mapper = state.bind_mapper
    if mapper is None or not issubclass(mapper.class_, BaseEntity):
        return
    actor = state.session.info.get("audit_actor", "system")
    values = {"updated_by": actor}
    if state.is_insert:
        values["created_by"] = actor
    state.statement = state.statement.values(**values)
