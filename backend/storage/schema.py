"""Draw Pivot 的 ORM 模型、索引和约束。"""

from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from uuid_utils.compat import uuid7


class Base(DeclarativeBase):
    """统一 ORM 元数据和带时区的日期时间类型映射。"""

    type_annotation_map: ClassVar = {datetime: DateTime(timezone=True)}


class BaseEntity(Base):
    """业务表共享的 UUIDv7 主键和审计字段。"""

    __abstract__ = True

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid7,
        sort_order=-100,
        comment="记录唯一编号（UUIDv7）",
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), comment="记录创建时间")
    created_by: Mapped[str | None] = mapped_column(String(64), comment="记录创建人")
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), comment="记录最近一次写入时间"
    )
    updated_by: Mapped[str | None] = mapped_column(String(64), comment="记录最后更新人")


class User(BaseEntity):
    """保存工作台账号、公开资料、头像标识、密码哈希、启用状态和独立的管理身份。"""

    __tablename__ = "s_users"
    __table_args__: ClassVar = {"comment": "工作台用户账号"}

    username: Mapped[str] = mapped_column(String(64), unique=True, comment="唯一登录用户名")
    display_name: Mapped[str | None] = mapped_column(String(64), comment="用户真实姓名，可选")
    phone: Mapped[str | None] = mapped_column(String(32), comment="中国大陆 11 位联系手机号，可选")
    avatar_key: Mapped[str | None] = mapped_column(String(128), comment="用户头像存储文件名，为空时显示默认首字徽章")
    password_hash: Mapped[str] = mapped_column(String(256), comment="加盐后的密码哈希值")
    is_active: Mapped[bool] = mapped_column(default=True, comment="账号是否允许登录")
    is_admin: Mapped[bool] = mapped_column(default=False, server_default="false", comment="是否有管理后台访问权限")


class ProfileChangeRequest(BaseEntity):
    """记录用户姓名与手机号变更申请、变更前后快照及管理员审核或直改记录。"""

    __tablename__ = "s_profile_change_requests"
    __table_args__: ClassVar = (
        Index(
            "uq_profile_change_pending_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_profile_change_status_created", "status", "created_at"),
        {"comment": "用户姓名与手机号变更历史及审核申请"},
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), index=True, comment="变更资料所属用户编号")
    change_source: Mapped[str] = mapped_column(
        String(16),
        default="self_request",
        server_default="self_request",
        comment="变更来源：self_request 用户申请、admin_edit 管理员直接修改",
    )
    previous_display_name: Mapped[str | None] = mapped_column(String(64), comment="变更前的用户姓名快照，未填写时为空")
    previous_phone: Mapped[str | None] = mapped_column(String(32), comment="变更前的手机号快照，未填写时为空")
    requested_display_name: Mapped[str | None] = mapped_column(String(64), comment="变更后的用户姓名，空值表示清空")
    requested_phone: Mapped[str | None] = mapped_column(String(32), comment="变更后的 11 位手机号，空值表示清空")
    status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        server_default="pending",
        comment="审核状态：pending 待审核、approved 已通过、rejected 已驳回、cancelled 已取消",
    )
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("s_users.id"), comment="执行审核或直接修改的管理员用户编号")
    reviewed_at: Mapped[datetime | None] = mapped_column(comment="审核或生效时间，待审核时为空")
    review_note: Mapped[str | None] = mapped_column(String(256), comment="审核备注、驳回原因或变更说明，可选")


class Role(BaseEntity):
    """保存业务定义的角色，关联的资源由角色资源表维护。"""

    __tablename__ = "s_roles"
    __table_args__: ClassVar = {"comment": "业务权限角色"}

    role_name: Mapped[str] = mapped_column(String(128), unique=True, comment="唯一角色名称")
    role_desc: Mapped[str | None] = mapped_column(String(256), comment="角色描述")


class Resource(BaseEntity):
    """按类型与资源值唯一标识可分配的业务权限。"""

    __tablename__ = "s_resources"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_value"),
        {"comment": "系统菜单、按钮等可授权资源"},
    )

    resource_name: Mapped[str] = mapped_column(String(128), unique=True, comment="唯一资源名称")
    resource_type: Mapped[str] = mapped_column(String(32), comment="资源类型，取值由 ResourceTypeEnum 定义")
    resource_value: Mapped[str] = mapped_column(Text, comment="菜单路径或操作权限标识")
    description: Mapped[str | None] = mapped_column(String(256), comment="资源用途说明")


class UserRole(BaseEntity):
    """关联用户和业务角色，独立于项目内成员角色。"""

    __tablename__ = "r_user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role_id"), {"comment": "用户角色授权"})

    user_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), comment="用户编号")
    role_id: Mapped[UUID] = mapped_column(ForeignKey("s_roles.id"), comment="业务角色编号")


class RoleResource(BaseEntity):
    """记录角色显式授予的每一项资源。"""

    __tablename__ = "r_role_resources"
    __table_args__ = (UniqueConstraint("role_id", "resource_id"), {"comment": "角色资源授权"})

    role_id: Mapped[UUID] = mapped_column(ForeignKey("s_roles.id"), comment="业务角色编号")
    resource_id: Mapped[UUID] = mapped_column(ForeignKey("s_resources.id"), comment="资源编号")


class UserResource(BaseEntity):
    """记录独立于角色的用户直接授权。"""

    __tablename__ = "r_user_resources"
    __table_args__ = (UniqueConstraint("user_id", "resource_id"), {"comment": "用户直接资源授权"})

    user_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), comment="用户编号")
    resource_id: Mapped[UUID] = mapped_column(ForeignKey("s_resources.id"), comment="资源编号")


class Session(BaseEntity):
    """保存刷新令牌摘要和会话的绝对到期时间，支持退出后立即撤销访问。"""

    __tablename__ = "s_sessions"
    __table_args__: ClassVar = {"comment": "用户登录会话"}

    token_hash: Mapped[str] = mapped_column(String(64), unique=True, comment="当前刷新令牌的 SHA-256 摘要")
    user_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), index=True, comment="登录用户编号")
    expires_at: Mapped[datetime] = mapped_column(comment="会话到期时间")
    revoked_at: Mapped[datetime | None] = mapped_column(comment="会话撤销时间，空值表示尚未撤销")


class Project(BaseEntity):
    """记录项目所有者、设计阶段、当前修订及独立的完成标记。"""

    __tablename__ = "b_projects"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "active_revision_id"],
            ["b_revisions.project_id", "b_revisions.id"],
            name="fk_b_projects_active_revision",
            use_alter=True,
        ),
        {"comment": "施工图设计项目"},
    )

    name: Mapped[str] = mapped_column(String(200), comment="项目名称")
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), index=True, comment="项目所有者的用户编号")
    stage: Mapped[str] = mapped_column(String(32), server_default="awaiting_upload", comment="当前设计工作流阶段")
    active_revision_id: Mapped[UUID | None] = mapped_column(comment="当前活动修订编号")
    is_completed: Mapped[bool] = mapped_column(server_default="false", comment="设计师是否已标记项目完成")
    version: Mapped[int] = mapped_column(server_default="1", comment="并发修改校验使用的项目版本号")
    last_activity_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        index=True,
        comment="项目最近一次业务活动时间，含消息和文件变更",
    )


class ProjectMember(BaseEntity):
    """关联用户与参与的项目，并记录其项目内角色。"""

    __tablename__ = "r_project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id"),
        {"comment": "项目成员及权限"},
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("b_projects.id"), comment="所属项目编号")
    user_id: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), index=True, comment="成员的用户编号")
    role: Mapped[str] = mapped_column(String(32), comment="成员在项目中的权限角色")


class ProjectRecord(BaseEntity):
    """同一项目下的业务记录。组合外键防止误关联其他项目的数据。"""

    __abstract__ = True

    project_id: Mapped[UUID] = mapped_column(ForeignKey("b_projects.id"), comment="所属项目编号")


def _project_fk(column: str, table: str) -> ForeignKeyConstraint:
    """将项目编号与目标记录编号组成外键，限制引用范围为同一项目。"""
    return ForeignKeyConstraint(["project_id", column], [f"{table}.project_id", f"{table}.id"])


class ProjectEvent(ProjectRecord):
    """记录项目完成标记变更前后的值，操作人由审计字段提供。"""

    __tablename__ = "l_project_events"
    __table_args__ = (
        Index("ix_l_project_events_history", "project_id", "created_at"),
        {"comment": "项目完成与重新打开的操作记录"},
    )

    was_completed: Mapped[bool] = mapped_column(comment="操作前的项目完成标记")
    is_completed: Mapped[bool] = mapped_column(comment="操作后的项目完成标记")


class StoredFile:
    """为项目资料和交付产物提供存储定位、内容摘要及大小字段。"""

    storage_key: Mapped[str] = mapped_column(Text, unique=True, comment="文件在存储服务中的唯一定位键")
    sha256: Mapped[str] = mapped_column(String(64), comment="文件内容的 SHA-256 摘要")
    size_bytes: Mapped[int] = mapped_column(BigInteger, comment="文件大小，单位为字节")


class CadFont(StoredFile, BaseEntity):
    """按内容去重的物理字体，文件名仅记录首次登记信息。"""

    __tablename__ = "s_cad_fonts"
    __table_args__: ClassVar = (
        UniqueConstraint("sha256", name="uq_cad_fonts_sha256"),
        {"comment": "CAD 字体物理文件"},
    )

    file_name: Mapped[str] = mapped_column(String(255), comment="首次登记的字体文件名，含扩展名")
    font_type: Mapped[str] = mapped_column(String(16), comment="字体格式，区分普通形字体和中文大字体")
    source: Mapped[str] = mapped_column(String(32), comment="物理文件来自配置目录或上传区")
    is_enabled: Mapped[bool] = mapped_column(default=True, comment="全局是否允许使用此文件")


class CadFontScope(BaseEntity):
    """绑定系统、用户或项目与字体文件，授权声明与启停状态互相独立。"""

    __tablename__ = "r_cad_font_scopes"
    __table_args__: ClassVar = (
        CheckConstraint(
            "(scope_type = 'SYSTEM' AND user_id IS NULL AND project_id IS NULL) OR "
            "(scope_type = 'USER' AND user_id IS NOT NULL AND project_id IS NULL) OR "
            "(scope_type = 'PROJECT' AND user_id IS NULL AND project_id IS NOT NULL)",
            name="ck_cad_font_scope_owner",
        ),
        Index("uq_cad_fonts_system_name", "font_name", unique=True, postgresql_where=text("scope_type = 'SYSTEM'")),
        UniqueConstraint("user_id", "font_name"),
        UniqueConstraint("project_id", "font_name"),
        {"comment": "CAD 字体归属与匹配名称"},
    )

    font_id: Mapped[UUID] = mapped_column(ForeignKey("s_cad_fonts.id"), index=True, comment="物理字体编号")
    scope_type: Mapped[str] = mapped_column(String(16), comment="所属范围，系统、个人或项目")
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("s_users.id"), comment="个人字体所属用户编号")
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("b_projects.id"), comment="项目字体所属项目编号")
    font_name: Mapped[str] = mapped_column(String(255), comment="当前范围内匹配的字体文件名，统一小写")
    is_enabled: Mapped[bool] = mapped_column(default=True, comment="在本范围内是否启用")
    license_confirmed: Mapped[bool] = mapped_column(default=False, comment="当前使用方是否已确认使用授权")


class ProjectFile(StoredFile, ProjectRecord):
    """记录用户提交的项目资料及其文件元数据。"""

    __tablename__ = "b_project_files"
    __table_args__ = (
        UniqueConstraint("project_id", "id"),
        {"comment": "项目上传的原始资料和补充附件"},
    )

    original_name: Mapped[str] = mapped_column(Text, comment="上传时的原始文件名")
    category: Mapped[str] = mapped_column(String(32), comment="资料类别，如主图、文档、效果图或补件")


class PlanReview(ProjectRecord):
    """保留独立平面的图名核对意见，原图文字和房间分组不随之修改。"""

    __tablename__ = "b_plan_reviews"
    __table_args__ = (
        UniqueConstraint("project_id", "file_id", "region_key"),
        _project_fk("file_id", "b_project_files"),
        {"comment": "按主图版本与墙线范围隔离的平面图名复核"},
    )

    file_id: Mapped[UUID] = mapped_column(comment="所属主图原件编号")
    region_key: Mapped[str] = mapped_column(String(64), comment="分区墙线范围摘要，与同名平面的显示顺序无关")
    title: Mapped[str | None] = mapped_column(String(80),comment="人工确认的平面名称，撤回确认后为空")
    version: Mapped[int] = mapped_column(comment="图名复核乐观锁版本")
    evidence: Mapped[dict] = mapped_column(JSONB,comment="核对时的分区范围、图名疑点和原图文字来源")


class DrawingScope(ProjectRecord):
    """定义主图中的楼层、区域、方案组合及同组房间共享的坐标基准。"""

    __tablename__ = "b_drawing_scopes"
    __table_args__ = (
        UniqueConstraint("project_id", "file_id", "id"),
        UniqueConstraint("project_id", "file_id", "floor", "zone", "scheme"),
        _project_fk("file_id", "b_project_files"),
        {"comment": "主图楼层、区域和设计方案分组"},
    )

    file_id: Mapped[UUID] = mapped_column(comment="所属主图原件编号")
    floor: Mapped[str] = mapped_column(String(64), comment="楼层名称")
    zone: Mapped[str] = mapped_column(String(64), comment="区域名称")
    scheme: Mapped[str] = mapped_column(String(64), comment="设计方案名称")
    version: Mapped[int] = mapped_column(comment="分组编辑版本")
    basis: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), comment="首个房间确认的单位、标定依据及正逆坐标变换")


class ProjectRoom(ProjectRecord):
    """保存主图内独立编号和版本的房间确认快照。"""

    __tablename__ = "b_project_rooms"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "file_id", "scope_id"],
            ["b_drawing_scopes.project_id", "b_drawing_scopes.file_id", "b_drawing_scopes.id"],
            name="fk_room_drawing_scope",
        ),
        _project_fk("file_id", "b_project_files"),
        Index("ix_project_rooms_scope", "project_id", "file_id", "scope_id"),
        {"comment": "按项目和主图版本隔离的已确认房间"},
    )

    file_id: Mapped[UUID] = mapped_column(comment="所属主图原件编号")
    scope_id: Mapped[UUID] = mapped_column(comment="所属楼层区域方案分组编号")
    version: Mapped[int] = mapped_column(comment="已确认房间的乐观锁版本")
    snapshot: Mapped[dict] = mapped_column(JSONB, comment="选区、单位依据、坐标变换、校正结果及原图证据")


class Revision(ProjectRecord):
    """保存项目某一修订的设计信息，供问题、任务和产物引用。"""

    __tablename__ = "b_revisions"
    __table_args__ = (
        UniqueConstraint("project_id", "id"),
        _project_fk("parent_id", "b_revisions"),
        ForeignKeyConstraint(
            ["project_id", "id", "final_artifact_id"],
            ["b_artifacts.project_id", "b_artifacts.revision_id", "b_artifacts.id"],
            name="fk_b_revisions_final_artifact",
            use_alter=True,
        ),
        {"comment": "项目设计修订及定稿记录"},
    )

    parent_id: Mapped[UUID | None] = mapped_column(comment="本次修改基于的父修订编号，首版为空")
    template_version: Mapped[str] = mapped_column(String(64), comment="企业制图模板版本")
    rules_version: Mapped[str] = mapped_column(String(64), comment="设计与制图规则版本")
    scope: Mapped[dict] = mapped_column(JSONB, comment="本次修订的处理区域和目标图种")
    assessment: Mapped[str | None] = mapped_column(String(32), comment="资料充分性评估结论")
    final_artifact_id: Mapped[UUID | None] = mapped_column(comment="经设计师确认的定稿成果编号")
    confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("s_users.id"), comment="确认定稿的用户编号")
    confirmed_at: Mapped[datetime | None] = mapped_column(comment="设计师确认定稿的时间")


class RevisionFile(BaseEntity):
    """关联修订与输入资料，限制每个修订最多使用一张主图。"""

    __tablename__ = "r_revision_files"
    __table_args__ = (
        UniqueConstraint("revision_id", "file_id"),
        _project_fk("revision_id", "b_revisions"),
        _project_fk("file_id", "b_project_files"),
        Index(
            "uq_r_revision_files_main_dwg",
            "revision_id",
            unique=True,
            postgresql_where=text("is_main_dwg"),
        ),
        {"comment": "修订采用的输入文件清单"},
    )

    project_id: Mapped[UUID] = mapped_column(comment="所属项目编号")
    revision_id: Mapped[UUID] = mapped_column(comment="采用该文件的修订编号")
    file_id: Mapped[UUID] = mapped_column(comment="项目文件编号")
    is_main_dwg: Mapped[bool] = mapped_column(server_default="false", comment="是否为本次修订的主 DWG 底图")


class Question(ProjectRecord):
    """记录特定修订中需要设计师确认或补件的问题。"""

    __tablename__ = "b_questions"
    __table_args__ = (
        UniqueConstraint("project_id", "id"),
        _project_fk("revision_id", "b_revisions"),
        {"comment": "需要设计师答复或补件的问题"},
    )

    revision_id: Mapped[UUID] = mapped_column(comment="提出问题时的修订编号")
    prompt: Mapped[str] = mapped_column(Text, comment="展示给设计师的问题及补充要求")
    evidence: Mapped[dict | None] = mapped_column(JSONB, comment="问题依据及关联的图纸或资料位置")
    is_blocking: Mapped[bool] = mapped_column(server_default="true", comment="问题未解决时是否阻止流程继续")
    resolved_at: Mapped[datetime | None] = mapped_column(comment="问题解决时间，空值表示尚未解决")


class Message(ProjectRecord):
    """保存项目对话内容及其与问题的关联。"""

    __tablename__ = "b_messages"
    __table_args__ = (
        UniqueConstraint("project_id", "id"),
        UniqueConstraint("project_id", "client_request_id"),
        _project_fk("revision_id", "b_revisions"),
        _project_fk("question_id", "b_questions"),
        {"comment": "项目内的对话消息"},
    )

    sender_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("s_users.id"), comment="发送者的用户编号，系统或智能体消息可为空"
    )
    sender_role: Mapped[str] = mapped_column(String(32), comment="消息发送者的角色")
    content: Mapped[str] = mapped_column(Text, comment="消息正文")
    client_request_id: Mapped[str | None] = mapped_column(String(128), comment="用于项目内消息去重的客户端请求编号")
    revision_id: Mapped[UUID | None] = mapped_column(comment="消息关联的修订编号")
    question_id: Mapped[UUID | None] = mapped_column(comment="消息关联的待确认问题编号")


class MessageFile(BaseEntity):
    """关联同一项目中的对话消息和附件。"""

    __tablename__ = "r_message_files"
    __table_args__ = (
        UniqueConstraint("message_id", "file_id"),
        _project_fk("message_id", "b_messages"),
        _project_fk("file_id", "b_project_files"),
        {"comment": "项目消息与附件的关联记录"},
    )

    project_id: Mapped[UUID] = mapped_column(comment="所属项目编号")
    message_id: Mapped[UUID] = mapped_column(comment="关联的对话消息编号")
    file_id: Mapped[UUID] = mapped_column(comment="消息所附的项目文件编号")


class Decision(ProjectRecord):
    """关联待确认问题与设计师的答复，保留决策依据。"""

    __tablename__ = "b_decisions"
    __table_args__ = (
        _project_fk("question_id", "b_questions"),
        _project_fk("answer_message_id", "b_messages"),
        {"comment": "设计师对待确认问题作出的决定"},
    )

    question_id: Mapped[UUID] = mapped_column(comment="被答复的问题编号")
    answer_message_id: Mapped[UUID] = mapped_column(comment="记录本次答复的消息编号")
    decided_by: Mapped[UUID] = mapped_column(ForeignKey("s_users.id"), comment="作出决定的用户编号")
    result: Mapped[dict] = mapped_column(JSONB, comment="确认的取值、基准及处理意见")


class Job(ProjectRecord):
    """保存设计、绘图及导出任务的执行状态和调度信息。"""

    __tablename__ = "s_jobs"
    __table_args__ = (
        UniqueConstraint("project_id", "idempotency_key"),
        _project_fk("revision_id", "b_revisions"),
        Index("ix_s_jobs_queue", "status", "lease_until", "created_at"),
        {"comment": "设计、绘图及导出后台任务"},
    )

    revision_id: Mapped[UUID] = mapped_column(comment="任务所属的修订编号")
    kind: Mapped[str] = mapped_column(String(32), comment="任务类型")
    status: Mapped[str] = mapped_column(String(32), server_default="queued", comment="任务当前执行状态")
    step: Mapped[str | None] = mapped_column(String(64), comment="当前执行的工作流步骤")
    idempotency_key: Mapped[str] = mapped_column(String(128), comment="防止项目内重复执行同一任务的幂等键")
    lease_until: Mapped[datetime | None] = mapped_column(comment="后台进程领取任务后的租约到期时间")
    retry_count: Mapped[int] = mapped_column(server_default="0", comment="任务已重试的次数")
    thread_id: Mapped[str | None] = mapped_column(String(128), comment="用于恢复工作流检查点的线程编号")
    error: Mapped[str | None] = mapped_column(Text, comment="最近一次任务失败的原因")


class Artifact(StoredFile, ProjectRecord):
    """记录修订对应的输出文件及其存储信息。"""

    __tablename__ = "b_artifacts"
    __table_args__ = (
        UniqueConstraint("project_id", "revision_id", "id"),
        _project_fk("revision_id", "b_revisions"),
        _project_fk("source_file_id", "b_project_files"),
        {"comment": "各轮修订生成的预览、报告及交付文件"},
    )

    revision_id: Mapped[UUID] = mapped_column(comment="生成该成果的修订编号")
    kind: Mapped[str] = mapped_column(String(32), comment="成果类型，如预览、检查报告、DWG 或 PDF")
    source_file_id: Mapped[UUID | None] = mapped_column(comment="生成成果所依据的项目文件编号")
    manifest: Mapped[dict | None] = mapped_column(JSONB, comment="图纸清单、引擎版本及成果来源信息")
