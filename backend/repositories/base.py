from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.storage.schema import BaseEntity


class Repository:
    """请求内共用会话，提交和回滚由调用服务决定。"""

    def __init__(self, db: AsyncSession):
        """绑定调用方提供的数据库会话，沿用当前业务事务。"""
        self.db = db

    def add(self, entity: BaseEntity) -> None:
        """将实体加入会话，等待服务层统一提交。"""
        self.db.add(entity)

    async def page(self, statement: Select, page: int, page_size: int):
        """返回当前页的数据和应用相同筛选条件后的总记录数。"""
        # 计数沿用原查询的权限和筛选条件，移除不影响总数的排序。
        count = select(func.count()).select_from(statement.order_by(None).subquery())
        total = await self.db.scalar(count)
        rows = await self.db.execute(statement.offset((page - 1) * page_size).limit(page_size))
        return rows.all(), total
