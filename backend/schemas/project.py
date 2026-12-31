from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    UUID7,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)

ProjectName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$"),
]


class ProjectCreate(BaseModel):
    """限定新建项目时允许由客户端提供的字段。"""

    model_config = ConfigDict(extra="forbid")
    name: ProjectName = Field(description="新建项目的名称，去除首尾空白后为 1 至 200 个字符")


class ProjectUpdate(BaseModel):
    """携带预期版本和本次要修改的项目字段。"""

    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True, description="客户端上次读取的项目版本号，用于检测并发修改")
    name: ProjectName | None = Field(default=None, description="修改后的项目名称，省略时保持原名，不能显式传空值")
    is_completed: StrictBool | None = Field(
        default=None, description="设为 true 标记完成，设为 false 重新打开，省略时保持原状态，不能显式传空值"
    )

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        """区分未提交与显式传空的字段，拒绝空更新及空值覆盖。"""
        changes = self.model_fields_set - {"expected_version"}
        if not changes or any(getattr(self, key) is None for key in changes):
            raise ValueError("Provide at least one change and omit null fields.")
        return self


class Pagination(BaseModel):
    """校验从第一页开始的页码，并限制每页返回的条数。"""

    page: int = Field(default=1, ge=1, le=2_147_483_647, description="请求的页码，从 1 开始")
    page_size: int = Field(default=20, ge=1, le=100, description="每页最多返回的记录数")


class ProjectQuery(Pagination):
    """定义项目图册的名称、完成标记、设计阶段和分页条件。"""

    q: str = Field(
        default="",
        max_length=200,
        pattern=r"^[^\x00]*$",
        description="项目名称搜索关键词，忽略大小写，为空时不限名称",
    )
    is_completed: bool | None = Field(default=None, description="按完成标记筛选项目，省略时同时返回已完成和未完成项目")
    stage: Literal["awaiting_upload", "assessing", "waiting_input", "designing", "reviewing", "finalized"] | None = (
        Field(default=None, description="精确筛选设计阶段，省略时不限制阶段")
    )


class Page[T](BaseModel):
    """封装当前页条目、匹配总数和分页参数。"""

    items: list[T] = Field(description="当前页的记录列表")
    total: int = Field(description="符合查询条件且当前用户可见的记录总数")
    page: int = Field(description="当前页码，从 1 开始")
    page_size: int = Field(description="本次查询设定的每页记录数上限")


class ProjectSummary(BaseModel):
    """汇总项目状态、当前用户的编辑权限和待解决问题数。"""

    id: UUID7 = Field(description="项目唯一编号")
    name: str = Field(description="项目名称")
    owner_id: UUID7 = Field(description="项目所有者的用户编号")
    can_edit: bool = Field(description="当前用户是否有权修改项目")
    stage: str = Field(description="系统维护的当前设计阶段，与手动完成标记相互独立")
    active_revision_id: UUID7 | None = Field(description="当前生效的设计修订编号，尚无活动修订时为空")
    is_completed: bool = Field(description="项目是否已被手动标记为完成")
    version: int = Field(description="项目当前版本号，更新项目时作为预期版本提交")
    open_question_count: int = Field(description="项目中尚未解决的问题数量")
    has_main_dwg: bool = Field(description="是否已上传过主图，与资料评估结果相互独立")
    created_at: datetime = Field(description="项目创建时间")
    updated_at: datetime = Field(description="项目记录最后更新时间")
    last_activity_at: datetime = Field(description="项目最近活动时间，用于项目列表排序")


class ProjectGroup(BaseModel):
    """表示名称搜索范围内一个设计阶段和完成标记组合的项目数。"""

    stage: str = Field(description="系统记录的设计阶段")
    is_completed: bool = Field(description="是否已由用户标记完成")
    count: int = Field(description="该组合下可见的项目总数，不受分页限制")


class ProjectPage(Page[ProjectSummary]):
    """项目图册及与搜索条件对应的跨页统计和待办入口。"""

    groups: list[ProjectGroup] = Field(description="按阶段和完成状态分组的可见项目统计，仅受名称搜索限制")
    attention: list[ProjectSummary] = Field(description="符合筛选且可编辑的未完成待办，按最近活动时间最多列出两项")


class PendingQuestion(BaseModel):
    """提供待解决问题的内容、所属修订及阻塞标记。"""

    model_config = ConfigDict(from_attributes=True)
    id: UUID7 = Field(description="待解决问题的唯一编号")
    revision_id: UUID7 = Field(description="提出问题时的设计修订编号")
    prompt: str = Field(description="需要设计师答复或补充资料的问题内容")
    is_blocking: bool = Field(description="该问题是否阻止设计流程继续推进")


class ProjectDetail(ProjectSummary):
    """在项目摘要基础上列出尚未解决的问题。"""

    open_questions: list[PendingQuestion] = Field(description="按提出时间排列的未解决问题列表")
    material_counts: dict[str, int] = Field(description="按上传类别汇总的全部原件数量，缺少的类别表示尚未上传")


class ProjectEventView(BaseModel):
    """展示项目完成标记变更前后的状态、操作人和操作时间。"""

    model_config = ConfigDict(from_attributes=True)
    id: UUID7 = Field(description="完成状态变更事件的唯一编号")
    project_id: UUID7 = Field(description="发生状态变更的项目编号")
    was_completed: bool = Field(description="变更前项目是否已完成")
    is_completed: bool = Field(description="变更后项目是否已完成")
    created_at: datetime = Field(description="完成状态变更时间")
    created_by: str | None = Field(description="执行状态变更的操作人名称，未记录时为空")
