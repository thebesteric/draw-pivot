from datetime import datetime
from typing import Literal, Self

from pydantic import UUID7, BaseModel, ConfigDict, Field, model_validator

from backend.schemas.project import Pagination

FileCategory = Literal["main_dwg", "document", "render", "supplement"]


class ProjectFileQuery(Pagination):
    """按资料用途筛选项目原件，分页仅作用于筛选结果。"""

    category: FileCategory | None = Field(default=None, description="资料类别，省略时返回项目全部类别的原件")


class ProjectFileView(BaseModel):
    """向工作台提供原件信息，内部存储路径不对外公开。"""

    model_config = ConfigDict(from_attributes=True)
    id: UUID7 = Field(description="每次上传单独生成的项目文件编号")
    original_name: str = Field(description="上传时的原始文件名")
    category: FileCategory = Field(description="资料类型，分别为主图、文档、效果图或补充资料")
    size_bytes: int = Field(description="原件大小，单位为字节")
    sha256: str = Field(description="原件内容的 SHA-256 摘要")
    created_by: str | None = Field(description="上传人用户名")
    created_at: datetime = Field(description="原件上传时间")


class MessageCreate(BaseModel):
    """接受文字或已上传的项目附件，以请求编号识别重复提交。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_request_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$", description="本次发送的唯一请求编号，重试时保持不变"
    )
    content: str = Field(
        default="", max_length=10000, pattern=r"^[^\x00]*$", description="项目留言正文，仅发送附件时可省略"
    )
    file_ids: list[UUID7] = Field(
        default_factory=list, max_length=20, description="本条留言引用的当前项目文件编号，最多二十个"
    )

    @model_validator(mode="after")
    def check_message(self) -> Self:
        """要求消息包含正文或附件，禁止一条消息重复引用同一原件。"""
        if not self.content and not self.file_ids:
            raise ValueError("A message requires text or attachments.")
        if len(set(self.file_ids)) != len(self.file_ids):
            raise ValueError("Duplicate attachments are not allowed.")
        return self


class MessageView(BaseModel):
    """展示项目对话中的发言及对应的资料快照。"""

    id: UUID7 = Field(description="项目消息编号")
    sender_id: UUID7 | None = Field(description="发送者编号，非用户消息可为空")
    sender_role: str = Field(description="消息发送者角色")
    created_by: str | None = Field(description="消息创建时的操作人名称")
    created_at: datetime = Field(description="消息发送时间")
    content: str = Field(description="消息正文")
    revision_id: UUID7 | None = Field(description="关联的设计修订编号，尚无修订时为空")
    question_id: UUID7 | None = Field(description="关联的问题编号，普通留言为空")
    files: list[ProjectFileView] = Field(description="随消息引用的项目原件列表")


class MessageHistory(BaseModel):
    """按时间正序返回一批消息，翻阅历史时以最早一条的编号为界。"""

    items: list[MessageView] = Field(description="当前批次的消息，最早的消息在前")
    has_more: bool = Field(description="是否仍有更早的消息可加载")
