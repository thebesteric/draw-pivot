from typing import Annotated

from pydantic import UUID7, BaseModel, Field, StringConstraints

from backend.domain.room import Calibration, RoomResult, RoomScope, RoomShape
from backend.domain.room_plans import PlanRequest

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00-\x1f]+$")]


class PlanReviewInput(PlanRequest):
    """明确提交图名复核，空值用于撤回确认。"""

    key: str = Field(pattern="^[0-9a-f]{64}$", description="当前主图自动识别的分区标识")
    expected_version: int = Field(ge=0, description="图名复核当前版本，首次确认为零")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")] | None = Field(
        description="确认的图名或修正名称，传空值表示恢复待核对"
    )


class GroupInput(BaseModel):
    """楼层、区域及方案共同确定当前主图下的一个分组。"""

    floor: Label = Field(description="楼层名称")
    zone: Label = Field(description="区域名称")
    scheme: Label = Field(description="设计方案名称")


class GroupEdit(GroupInput):
    """修改分组名称时核对编辑版本。"""

    expected_version: int = Field(ge=1, description="当前分组版本")


class GroupBasis(BaseModel):
    """房间共用的分组坐标系。"""

    unit: str = Field(description="分组首次确认的源图单位")
    calibration: Calibration | None = Field(description="自定义比例对应的直线和长度")
    to_mm: tuple[float, float, float] = Field(description="源图转分组毫米坐标的缩放和偏移")
    to_source: tuple[float, float, float] = Field(description="分组毫米坐标还原到源图的缩放和偏移")


class GroupView(GroupInput):
    """管理面板中的方案分组。"""

    id: UUID7 = Field(description="分组编号")
    version: int = Field(description="分组版本")
    basis: GroupBasis | None = Field(description="分组坐标基准，空组为未定义")


class RoomConfirm(BaseModel):
    """只允许提交可编辑值，面积、来源和重叠情况由服务端重新计算。"""

    expected_version: int = Field(ge=0, description="当前房间版本，新增时为零")
    group_id: UUID7 | None = Field(default=None, description="目标分组编号，仅首次创建默认分组时省略")
    group_version: int | None = Field(default=None, ge=1, description="目标分组的当前版本")
    acknowledged: dict[UUID7, int] = Field(default_factory=dict, description="设计师已核对的重叠房间编号和版本")
    scope: RoomScope = Field(description="当前主图上的设计范围及单位")
    shape: RoomShape = Field(description="设计师确认后的房间轮廓与洞口")


class RoomSummary(BaseModel):
    """叠图与统计所需的轻量数据，不含原始墙线和证据。"""

    id: UUID7 = Field(description="房间编号")
    group_id: UUID7 = Field(description="所属分组编号")
    version: int = Field(description="房间独立编辑版本")
    shape: RoomShape = Field(description="房名、轮廓和洞口")
    area_mm2: float = Field(description="已确认的净面积，单位平方毫米")


class RoomDetail(BaseModel):
    """单个房间完整确认快照。"""

    id: UUID7 = Field(description="房间编号")
    group_id: UUID7 = Field(description="所属分组编号")
    version: int = Field(description="已确认版本")
    result: RoomResult = Field(description="含原图证据的确认结果")


class RoomCatalog(BaseModel):
    """同一主图的房间和分组目录。"""

    current: bool = Field(description="是否当前主图，历史主图仅可查阅")
    groups: list[GroupView] = Field(description="楼层、区域和设计方案分组")
    rooms: list[RoomSummary] = Field(description="已确认房间的轻量轮廓")


class Overlap(BaseModel):
    """同一楼层同一方案中与当前轮廓有面积重叠的其他房间。"""

    id: UUID7 = Field(description="重叠房间编号")
    version: int = Field(description="参与检测的房间版本")
    name: str = Field(description="重叠房间名称")
    area_mm2: float = Field(description="按当前标定换算的交集面积，单位平方毫米")


class RoomChange(BaseModel):
    """有未确认重叠时只返回冲突明细，不写入数据。"""

    saved: RoomDetail | None = Field(default=None, description="成功提交的房间，等待重叠确认时为空")
    overlaps: list[Overlap] = Field(default_factory=list, description="需要设计师核对的重叠房间")
