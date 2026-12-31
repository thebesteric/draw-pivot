from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select

from backend.repositories.base import Repository
from backend.storage.schema import Job, Project, ProjectEvent, ProjectFile, ProjectMember, Question


class ProjectRepository(Repository):
    """封装项目可见性查询、状态检查和事件持久化。"""

    @staticmethod
    def _visible(user_id: UUID):
        """构建包含成员角色的查询，仅保留用户拥有或参与的项目。"""
        # 所有者不依赖成员表，其他用户须有该项目的成员记录。
        return (
            select(Project, ProjectMember.role)
            .outerjoin(
                ProjectMember,
                and_(
                    ProjectMember.project_id == Project.id,
                    ProjectMember.user_id == user_id,
                ),
            )
            .where(or_(Project.owner_id == user_id, ProjectMember.id.is_not(None)))
        )

    async def accessible(self, project_id: UUID, user_id: UUID, *, lock: bool = False):
        """查询用户可见的单个项目及角色，写入前可锁定项目行。"""
        statement = self._visible(user_id).where(Project.id == project_id)
        if lock:
            statement = statement.with_for_update(of=Project)
        return (await self.db.execute(statement)).one_or_none()

    async def list_visible(
        self,
        user_id: UUID,
        *,
        q: str,
        is_completed: bool | None,
        stage: str | None,
        page: int,
        page_size: int,
    ):
        """复用项目可见范围，查询跨页分组、当前页和最近需要跟进的项目。"""
        pending = (
            select(func.count(Question.id))
            .where(Question.project_id == Project.id, Question.resolved_at.is_(None))
            .correlate(Project)
            .scalar_subquery()
        )
        statement = self._visible(user_id)
        if q:
            # 把名称中的百分号和下划线当作普通字符，避免扩大匹配范围。
            statement = statement.where(Project.name.icontains(q, autoescape=True))
        # 在分页之前分组，确保筛选数量只覆盖用户可见且符合名称搜索的项目。
        counts = statement.with_only_columns(Project.stage, Project.is_completed, func.count().label("count")).group_by(
            Project.stage, Project.is_completed
        )
        groups = (await self.db.execute(counts)).mappings().all()
        has_main = exists().where(ProjectFile.project_id == Project.id, ProjectFile.category == "main_dwg")
        statement = statement.add_columns(pending.label("open_question_count"), has_main.label("has_main_dwg"))
        if stage is not None:
            statement = statement.where(Project.stage == stage)
        if is_completed is not None:
            statement = statement.where(Project.is_completed == is_completed)
        statement = statement.order_by(Project.last_activity_at.desc(), Project.id.desc())
        rows = (await self.db.execute(statement.offset((page - 1) * page_size).limit(page_size))).all()
        # 只读成员可查看项目，但不应被分派该项目的操作提醒。
        attention = statement.where(
            Project.is_completed.is_(False),
            or_(Project.owner_id == user_id, ProjectMember.role == "editor"),
            or_(Project.stage.in_(("waiting_input", "reviewing")), pending > 0),
        )
        tasks = [] if is_completed else (await self.db.execute(attention.limit(2))).all()
        return rows, groups, tasks

    async def material_counts(self, project_id: UUID) -> dict[str, int]:
        """汇总已授权项目的资料类别，避免只统计文件列表的第一页。"""
        counts = (
            select(ProjectFile.category, func.count())
            .where(ProjectFile.project_id == project_id)
            .group_by(ProjectFile.category)
        )
        return {category: count for category, count in await self.db.execute(counts)}

    async def open_questions(self, project_id: UUID):
        """按提出时间返回项目中尚未解决的问题。"""
        statement = (
            select(Question)
            .where(
                Question.project_id == project_id,
                Question.resolved_at.is_(None),
            )
            .order_by(Question.created_at, Question.id)
        )
        return (await self.db.scalars(statement)).all()

    async def has_active_design(self, project_id: UUID) -> bool:
        """判断项目是否有阻止标记完成的设计任务。"""
        query = select(
            exists().where(
                Job.project_id == project_id,
                Job.status.in_(("queued", "running", "waiting_input")),
                # 导出 PDF 不改变设计内容，不影响项目完成判定。
                Job.kind.not_in(("pdf", "export_pdf")),
            )
        )
        return bool(await self.db.scalar(query))

    async def events(self, project_id: UUID, page: int, page_size: int):
        """按最新事件优先的顺序分页查询完成状态记录。"""
        statement = (
            select(ProjectEvent)
            .where(ProjectEvent.project_id == project_id)
            .order_by(ProjectEvent.created_at.desc(), ProjectEvent.id.desc())
        )
        return await self.page(statement, page, page_size)

    async def save(self, project: Project) -> None:
        """刷新项目及数据库生成的字段，事务由调用服务提交。"""
        self.add(project)
        await self.db.flush()
        await self.db.refresh(project)
