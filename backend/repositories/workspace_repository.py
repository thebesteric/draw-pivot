from uuid import UUID

from sqlalchemy import select, tuple_

from backend.repositories.base import Repository
from backend.storage.schema import DrawingScope, Message, MessageFile, PlanReview, ProjectFile, ProjectRoom


class WorkspaceRepository(Repository):
    """按项目隔离资料与对话查询，并批量加载消息引用的原件。"""

    async def current_main(self, project_id: UUID) -> UUID | None:
        """和资料列表排序一致，补充附件不切换活动主图。"""
        statement = (
            select(ProjectFile.id)
            .where(ProjectFile.project_id == project_id, ProjectFile.category == "main_dwg")
            .order_by(ProjectFile.created_at.desc(), ProjectFile.id.desc())
            .limit(1)
        )
        return await self.db.scalar(statement)

    async def room(self, project_id: UUID, file_id: UUID, room_id: UUID) -> ProjectRoom | None:
        """以项目、文件和房间三个编号读取唯一的完整快照。"""
        return await self.db.scalar(select(ProjectRoom).where(
            ProjectRoom.project_id == project_id, ProjectRoom.file_id == file_id, ProjectRoom.id == room_id
        ))

    async def plan_reviews(self, project_id: UUID, file_id: UUID, keys: list[str]) -> dict[str, PlanReview]:
        """仅加载该主图可见分区的复核，锁内重读使用数据库当前版本。"""
        if not keys:
            return {}
        stmt = select(PlanReview).where(PlanReview.project_id == project_id, PlanReview.file_id == file_id, PlanReview.region_key.in_(keys))
        return {row.region_key: row for row in await self.db.scalars(stmt.execution_options(populate_existing=True))}

    async def room_groups(self, project_id: UUID, file_id: UUID) -> list[DrawingScope]:
        """按创建顺序列出指定版本的分组，保留尚未分配房间的空组。"""
        stmt = select(DrawingScope).where(DrawingScope.project_id == project_id, DrawingScope.file_id == file_id)
        return list(await self.db.scalars(stmt.order_by(DrawingScope.id)))

    async def room_summaries(self, project_id: UUID, file_id: UUID):
        """只投影轮廓和统计字段，避免批量加载墙线及标定证据。"""
        r = ProjectRoom
        stmt = (
            select(r.id, r.scope_id.label("group_id"), r.version, r.snapshot["shape"].label("shape"), r.snapshot["area_mm2"].label("area_mm2"))
            .where(r.project_id == project_id, r.file_id == file_id)
            .order_by(r.id)
        )
        return (await self.db.execute(stmt)).mappings().all()

    async def list_files(self, project_id: UUID, page: int, page_size: int, *, category: str | None = None):
        """在统计和分页前限定项目及资料类别，避免只过滤当前页。"""
        statement = (
            select(ProjectFile)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.created_at.desc(), ProjectFile.id.desc())
        )
        if category is not None:
            statement = statement.where(ProjectFile.category == category)
        return await self.page(statement, page, page_size)

    async def files(self, project_id: UUID, ids: list[UUID]) -> list[ProjectFile]:
        """查询指定编号中归属当前项目的资料，调用方须核对命中数量。"""
        if not ids:
            return []
        statement = select(ProjectFile).where(ProjectFile.project_id == project_id, ProjectFile.id.in_(ids))
        return list(await self.db.scalars(statement))

    async def by_request(self, project_id: UUID, request_id: str) -> Message | None:
        """使用项目内唯一的请求编号识别重试。"""
        return await self.db.scalar(
            select(Message).where(Message.project_id == project_id, Message.client_request_id == request_id)
        )

    async def history(self, project_id: UUID, before: UUID | None, limit: int, file_id: UUID | None):
        """使用时间和编号组成的游标，避免新增留言打乱历史翻页。"""
        statement = select(Message).where(Message.project_id == project_id)
        if file_id:
            statement = statement.join(MessageFile, MessageFile.message_id == Message.id).where(
                MessageFile.project_id == project_id, MessageFile.file_id == file_id
            )
        if before:
            cursor = (
                select(Message.created_at, Message.id)
                .where(Message.project_id == project_id, Message.id == before)
                .scalar_subquery()
            )
            statement = statement.where(tuple_(Message.created_at, Message.id) < cursor)
        statement = statement.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit + 1)
        return list(await self.db.scalars(statement))

    async def attachments(self, project_id: UUID, message_ids: list[UUID]) -> dict[UUID, list[ProjectFile]]:
        """单次查询装配当前页全部附件，按引用时的顺序排列。"""
        result = {}
        if message_ids:
            statement = (
                select(MessageFile.message_id, ProjectFile)
                .join(ProjectFile, ProjectFile.id == MessageFile.file_id)
                .where(
                    MessageFile.project_id == project_id,
                    ProjectFile.project_id == project_id,
                    MessageFile.message_id.in_(message_ids),
                )
                .order_by(MessageFile.id)
            )
            for message_id, file in await self.db.execute(statement):
                result.setdefault(message_id, []).append(file)
        return result
