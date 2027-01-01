"""局部 CAD 线稿的只读视觉复核结果。"""

from typing import Literal

from pydantic import UUID7, BaseModel, ConfigDict, Field, model_validator

from backend.domain.room import RoomPoint, RoomScope, WallSource
from backend.domain.room_trial import ExclusionTrial


class VisionFinding(BaseModel):
    """只表达可见线索，不提供几何修改指令。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    category: Literal["coffee_table", "other_furniture", "column", "wall", "shaft", "room", "other", "unknown"] = Field(
        description="高亮对象的可能用途，缺少判断依据时为 unknown"
    )
    evidence: str = Field(description="支持判断的可见形态、连接关系或相对位置")
    uncertainty: str = Field(description="可能的其他解释或待人工确认的问题，未发现时填空字符串")


class VisionRequest(BaseModel, extra="forbid"):
    """用原始点选或框选参数重算疑点，禁止客户端提交截图或指定模型。"""

    scope: RoomPoint | RoomScope = Field(description="原始点选、批量定位点或单间框选依据，含主图摘要与单位")
    source: WallSource = Field(description="待复核内环的完整实例路径")
    group_id: UUID7 | None = Field(default=None, description="当前房间分组编号，仅无分组时可省略")
    group_version: int | None = Field(default=None, ge=1, description="选定分组的当前版本，无分组时省略")
    refresh: bool = Field(default=False, description="忽略已有建议，重新请求视觉模型")

    @model_validator(mode="after")
    def check_context(self):
        """分组与版本同时提供，点击点必须通过点选流程还原搜索窗口。"""
        if (self.group_id is None) != (self.group_version is None):
            raise ValueError("Group and version must be specified together.")
        if isinstance(self.scope, RoomScope) and self.scope.seed is not None:
            raise ValueError("Use the original point for a point review.")
        return self


class VisionReview(BaseModel):
    """复核状态与建议独立于几何结果，失败时不生成替代结论。"""

    status: Literal["ready", "unknown", "disabled", "unavailable", "crop_failed", "busy"] = Field(
        description="复核状态，分别为有建议、不确定、关闭、模型不可用、无法裁图、服务繁忙"
    )
    finding: VisionFinding | None = Field(default=None, description="模型提供的只读可见线索，无有效响应时为空")
    trial: ExclusionTrial | None = Field(default=None, description="疑似家具在本次识别范围中的只读排除试算，其他分类及无建议时为空")
    cache: Literal["miss", "hit", "merged", "refresh"] | None = Field(default=None, description="首次加载、缓存命中、并发复用或主动刷新，失败时为空")
