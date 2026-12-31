from uuid import UUID

from sqlalchemy import select, tuple_

from backend.repositories.base import Repository
from backend.storage.schema import Message, MessageFile, ProjectFile


class WorkspaceRepository(Repository):
    """按项目隔离资料与对话查询，并批量加载消息引用的原件。"""

    async def list_files(self, project_id: UUID, page: int, page_size: int):
        """按上传时间倒序返回项目资料及总数。"""
        statement = (
            select(ProjectFile)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.created_at.desc(), ProjectFile.id.desc())
        )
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
