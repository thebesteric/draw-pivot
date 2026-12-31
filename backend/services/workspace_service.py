from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from anyio import to_thread
from uuid_utils.compat import uuid7

from backend.repositories.workspace_repository import WorkspaceRepository
from backend.schemas.project import Page
from backend.schemas.workspace import (
    FileCategory,
    MessageCreate,
    MessageHistory,
    MessageView,
    ProjectFileQuery,
    ProjectFileView,
)
from backend.services.errors import Conflict, InvalidMaterial, NotFound, StorageUnavailable
from backend.services.project_service import ProjectService
from backend.storage.files import LocalFileStore
from backend.storage.schema import Message, MessageFile, Project, ProjectFile


class WorkspaceService:
    """在同一项目权限和事务边界内保存原件、项目留言与附件引用。"""

    def __init__(self, projects: ProjectService, store: LocalFileStore):
        """复用项目服务的用户身份、数据库会话及注入的文件存储。"""
        self.projects = projects
        self.db = projects.db
        self.repo = WorkspaceRepository(self.db)
        self.store = store

    @staticmethod
    def ensure_open(project: Project) -> None:
        """完成后仍允许读取历史资料，继续写入前必须重新打开。"""
        if project.is_completed:
            raise Conflict("PROJECT_COMPLETED", "Reopen the project before adding materials or messages.")

    async def upload(self, project_id: UUID, name: str, category: FileCategory, source: BinaryIO) -> ProjectFileView:
        """先校验项目权限，保存独立原件后再将元数据和最近活动时间一起提交。"""
        project, _ = await self.projects.require_access(project_id, write=True)
        self.ensure_open(project)
        file_id = uuid7()
        path = self.store.path(project_id, file_id)
        size, digest = await to_thread.run_sync(self.store.save, path, source, name, category)
        try:
            now = datetime.now(UTC)
            file = ProjectFile(
                id=file_id,
                project_id=project_id,
                original_name=name,
                category=category,
                storage_key=path.relative_to(self.store.root).as_posix(),
                size_bytes=size,
                sha256=digest,
                created_at=now,
            )
            self.repo.add(file)
            project.last_activity_at = now
            await self.db.flush()
            result = ProjectFileView.model_validate(file)
            await self.db.commit()
            return result
        except Exception:
            # 文件系统不参与数据库事务，只清理本次独占创建的原件。
            self.store.discard(path)
            raise

    async def list_files(self, project_id: UUID, query: ProjectFileQuery) -> Page[ProjectFileView]:
        """校验项目权限后返回指定类别的原件及匹配总数，隐藏内部存储键。"""
        # 即使分类为空也必须先验证访问权限，防止通过数量探测私有项目。
        await self.projects.require_access(project_id)
        rows, total = await self.repo.list_files(project_id, query.page, query.page_size, category=query.category)
        return Page[ProjectFileView](
            items=[ProjectFileView.model_validate(file) for (file,) in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    async def download(self, project_id: UUID, file_id: UUID) -> tuple[Path, str, str]:
        """先核验读取权限，再给同一原件生成用于浏览器条件请求的版本标识。"""
        path, file = await self.resolve_file(project_id, file_id)
        try:
            stat = path.stat()
        except OSError as exc:
            raise StorageUnavailable("STORAGE_UNAVAILABLE", "File is unavailable.") from exc
        return path, file.original_name, f'"{file.id}-{file.sha256}-{stat.st_mtime_ns}-{stat.st_ctime_ns}"'

    async def resolve_file(self, project_id: UUID, file_id: UUID) -> tuple[Path, ProjectFile]:
        """核对文件归属和存储元数据，只返回授权项目的原始文件。"""
        await self.projects.require_access(project_id)
        files = await self.repo.files(project_id, [file_id])
        if not files:
            raise NotFound("FILE_NOT_FOUND", "Project file not found.")
        file = files[0]
        path = self.store.path(project_id, file_id)
        if (
            file.storage_key != path.relative_to(self.store.root).as_posix()
            or not path.is_file()
            or path.stat().st_size != file.size_bytes
        ):
            raise StorageUnavailable("STORAGE_UNAVAILABLE", "File is missing or inconsistent.")
        return path, file

    @staticmethod
    def message_view(message: Message, files: list[ProjectFile]) -> MessageView:
        """组装消息正文、审计信息及可下载的原件引用。"""
        return MessageView(
            id=message.id,
            sender_id=message.sender_id,
            sender_role=message.sender_role,
            content=message.content,
            created_at=message.created_at,
            created_by=message.created_by,
            revision_id=message.revision_id,
            question_id=message.question_id,
            files=[ProjectFileView.model_validate(file) for file in files],
        )

    async def send(self, project_id: UUID, data: MessageCreate) -> MessageView:
        """在项目行锁内去重，同一次发送的消息、附件关系和活动时间一起提交。"""
        project, _ = await self.projects.require_access(project_id, write=True)
        existing = await self.repo.by_request(project_id, data.client_request_id)
        if existing:
            refs = await self.repo.attachments(project_id, [existing.id])
            files = refs.get(existing.id, [])
            # 只有同一用户、正文及附件都一致的重试才复用已保存的消息。
            if (
                existing.sender_id != self.projects.user_id
                or existing.content != data.content
                or [file.id for file in files] != data.file_ids
            ):
                raise Conflict("MESSAGE_CONFLICT", "The request ID has already been used.")
            return self.message_view(existing, files)

        self.ensure_open(project)
        by_id = {file.id: file for file in await self.repo.files(project_id, data.file_ids)}
        if len(by_id) != len(data.file_ids):
            raise InvalidMaterial("INVALID_ATTACHMENTS", "Attachments must belong to the current project.")
        now = datetime.now(UTC)
        message = Message(
            project_id=project_id,
            sender_id=self.projects.user_id,
            sender_role="user",
            content=data.content,
            client_request_id=data.client_request_id,
            revision_id=project.active_revision_id,
            created_at=now,
        )
        self.repo.add(message)
        project.last_activity_at = now
        await self.db.flush()
        for file_id in data.file_ids:
            self.repo.add(MessageFile(project_id=project_id, message_id=message.id, file_id=file_id))
        result = self.message_view(message, [by_id[file_id] for file_id in data.file_ids])
        await self.db.commit()
        return result

    async def history(self, project_id: UUID, before: UUID | None, limit: int, file_id: UUID | None) -> MessageHistory:
        """读取最近一批对话，可沿附件反查引用过它的消息。"""
        await self.projects.require_access(project_id)
        rows = await self.repo.history(project_id, before, limit, file_id)
        messages = rows[:limit]
        refs = await self.repo.attachments(project_id, [message.id for message in messages])
        return MessageHistory(
            items=[self.message_view(m, refs.get(m.id, [])) for m in reversed(messages)], has_more=len(rows) > limit
        )
