from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.repositories.project_repository import ProjectRepository
from backend.schemas.project import (
    Page,
    Pagination,
    PendingQuestion,
    ProjectCreate,
    ProjectDetail,
    ProjectEventView,
    ProjectGroup,
    ProjectPage,
    ProjectQuery,
    ProjectSummary,
    ProjectUpdate,
)
from backend.services.errors import Conflict, Forbidden, NotFound
from backend.storage.schema import Project, ProjectEvent


class ProjectService:
    """以当前用户身份执行项目操作，统一管理权限、状态规则和事务。"""

    def __init__(self, db: AsyncSession, user_id: UUID):
        """绑定已认证用户和当前请求的数据库会话。"""
        self.db = db
        self.user_id = user_id
        self.projects = ProjectRepository(db)

    def _can_edit(self, project: Project, role: str | None) -> bool:
        """仅允许项目所有者和具有编辑角色的成员修改项目。"""
        return project.owner_id == self.user_id or role == "editor"

    async def require_access(self, project_id: UUID, *, write: bool = False, lock: bool = True):
        """写入默认锁定项目，耗时计算前允许只预检编辑权限，提交时仍须加锁复核。"""
        row = await self.projects.accessible(project_id, self.user_id, lock=write and lock)
        # 对无权访问的用户隐藏私有项目是否存在。
        if row is None:
            raise NotFound("PROJECT_NOT_FOUND", "Project not found or inaccessible.")
        project, role = row
        if write and not self._can_edit(project, role):
            raise Forbidden("PROJECT_READ_ONLY", "The user has read-only access to this project.")
        return project, role

    def _summary(self, project: Project, role: str | None, count: int, has_main: bool) -> ProjectSummary:
        """结合编辑权限、问题数量和主图上传状态组装项目摘要。"""
        return ProjectSummary(
            id=project.id,
            name=project.name,
            owner_id=project.owner_id,
            can_edit=self._can_edit(project, role),
            stage=project.stage,
            active_revision_id=project.active_revision_id,
            is_completed=project.is_completed,
            version=project.version,
            open_question_count=count,
            has_main_dwg=has_main,
            created_at=project.created_at,
            updated_at=project.updated_at,
            last_activity_at=project.last_activity_at,
        )

    async def _detail(self, project: Project, role: str | None, questions) -> ProjectDetail:
        """对已授权或刚创建的项目，附加资料汇总和未解决问题。"""
        counts = await self.projects.material_counts(project.id)
        summary = self._summary(project, role, len(questions), bool(counts.get("main_dwg")))
        return ProjectDetail(
            **summary.model_dump(),
            material_counts=counts,
            open_questions=[PendingQuestion.model_validate(q) for q in questions],
        )

    async def create(self, data: ProjectCreate) -> ProjectDetail:
        """以当前用户为所有者创建私有项目并返回初始状态。"""
        project = Project(name=data.name, owner_id=self.user_id)
        await self.projects.save(project)
        result = await self._detail(project, None, [])
        await self.db.commit()
        return result

    async def list_projects(self, query: ProjectQuery) -> ProjectPage:
        """按完成标记和设计阶段交叉筛选，合并跨页数量与待办入口。"""
        rows, counts, tasks = await self.projects.list_visible(
            self.user_id,
            q=query.q.strip(),
            is_completed=query.is_completed,
            stage=query.stage,
            page=query.page,
            page_size=query.page_size,
        )
        groups = [ProjectGroup.model_validate(row) for row in counts]
        return ProjectPage(
            items=[self._summary(*row) for row in rows],
            attention=[self._summary(*row) for row in tasks],
            groups=groups,
            total=sum(
                group.count
                for group in groups
                if (query.stage is None or query.stage == group.stage)
                and (query.is_completed is None or query.is_completed == group.is_completed)
            ),
            page=query.page,
            page_size=query.page_size,
        )

    async def detail(self, project_id: UUID) -> ProjectDetail:
        """读取可见项目的最新状态和未解决问题，不修改项目。"""
        project, role = await self.require_access(project_id)
        return await self._detail(project, role, await self.projects.open_questions(project_id))

    async def update(self, project_id: UUID, data: ProjectUpdate) -> ProjectDetail:
        """校验版本和完成条件，在同一事务中保存项目变更及状态事件。"""
        # 锁定项目后再比对版本，保证并发请求不能同时通过同一版本的校验。
        project, role = await self.require_access(project_id, write=True)
        if data.expected_version != project.version:
            raise Conflict("PROJECT_VERSION_CONFLICT", "The project version has changed.")

        questions = await self.projects.open_questions(project_id)
        toggle = data.is_completed is not None and data.is_completed != project.is_completed
        rename = data.name is not None and data.name != project.name
        # 只有转为已完成时才检查阻塞条件，重新打开不受限制。
        if toggle and data.is_completed:
            if questions:
                raise Conflict(
                    "PROJECT_HAS_OPEN_QUESTIONS",
                    "The project has unresolved questions.",
                )
            if await self.projects.has_active_design(project_id):
                raise Conflict("PROJECT_HAS_ACTIVE_JOBS", "The project has active design jobs.")

        # 状态事件和项目变更必须一起提交，避免历史记录与实际状态不一致。
        if toggle:
            self.projects.add(
                ProjectEvent(
                    project_id=project.id,
                    was_completed=project.is_completed,
                    is_completed=data.is_completed,
                )
            )
            project.is_completed = data.is_completed
        if rename:
            project.name = data.name
        # 无实际变更的请求不推进版本，也不改变项目在列表中的顺序。
        if toggle or rename:
            project.version += 1
            project.last_activity_at = datetime.now(UTC)
            await self.projects.save(project)
        result = await self._detail(project, role, questions)
        await self.db.commit()
        return result

    async def events(self, project_id: UUID, pagination: Pagination) -> Page[ProjectEventView]:
        """校验访问权限后分页返回项目的完成状态变更记录。"""
        await self.require_access(project_id)
        rows, total = await self.projects.events(project_id, pagination.page, pagination.page_size)
        return Page[ProjectEventView](
            items=[ProjectEventView.model_validate(event) for (event,) in rows],
            total=total,
            page=pagination.page,
            page_size=pagination.page_size,
        )
