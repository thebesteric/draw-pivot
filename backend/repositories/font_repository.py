"""字体文件去重和按登录身份隔离的目录查询。"""

from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.storage.schema import CadFont, CadFontScope


class FontRepository:
    """共享物理文件与独立授权范围，事务交给服务层提交。"""

    def __init__(self, db: AsyncSession):
        """绑定请求会话。"""
        self.db = db

    async def lock_catalog(self) -> None:
        """短事务内串行处理摘要复用、配额、登记及回收，解析文件时不占用此锁。"""
        await self.db.execute(text("SELECT pg_advisory_xact_lock(hashtext('draw-pivot:font-catalog'))"))

    @staticmethod
    def _owner(user_id: UUID | None):
        """只允许查询明确的系统范围或本人范围，禁止空用户匹配预留项目范围。"""
        if user_id is None:
            return CadFontScope.scope_type == "SYSTEM"
        return (CadFontScope.scope_type == "USER") & (CadFontScope.user_id == user_id)

    async def entries(self, user_id: UUID | None = None, *, include_system: bool = False):
        """个人绑定排在前面，永远不返回其他账号的私有记录。"""
        owner = self._owner(user_id)
        if include_system:
            owner = or_(owner, self._owner(None))
        query = (
            select(CadFontScope, CadFont)
            .join(CadFont, CadFont.id == CadFontScope.font_id)
            .where(owner)
            .order_by(CadFontScope.scope_type.desc(), CadFontScope.font_name)
        )
        return (await self.db.execute(query)).all()

    async def lock(self, entry_id: UUID, user_id: UUID | None):
        """在同一查询中校验归属并锁定绑定与物理文件。"""
        query = (
            select(CadFontScope, CadFont)
            .join(CadFont, CadFont.id == CadFontScope.font_id)
            .where(CadFontScope.id == entry_id, self._owner(user_id))
            .with_for_update()
        )
        return (await self.db.execute(query)).one_or_none()

    async def by_digest(self, digest: str) -> CadFont | None:
        """跨目录仅按内容摘要复用，绝不依赖上传文件名。"""
        return await self.db.scalar(select(CadFont).where(CadFont.sha256 == digest).with_for_update())

    async def attach(self, font: CadFont, name: str, user_id: UUID | None, confirmed: bool) -> CadFontScope:
        """登记新归属；文件与关系的写入由调用方的同一事务保证。"""
        scope = CadFontScope(
            font_id=font.id,
            font_name=name,
            user_id=user_id,
            scope_type="USER" if user_id else "SYSTEM",
            license_confirmed=confirmed,
            is_enabled=True,
        )
        self.db.add(scope)
        await self.db.flush()
        return scope

    async def detach(self, scope: CadFontScope, font: CadFont) -> bool:
        """只回收失去最后一处引用的上传文件，预置字体不受个人清理影响。"""
        await self.db.delete(scope)
        await self.db.flush()
        count = await self.db.scalar(
            select(func.count()).select_from(CadFontScope).where(CadFontScope.font_id == font.id)
        )
        if count or font.source != "upload":
            return False
        await self.db.delete(font)
        return True
