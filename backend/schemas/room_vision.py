"""局部 CAD 线稿的只读视觉复核结果。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VisionFinding(BaseModel):
    """只表达可见线索，不提供几何修改指令。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    category: Literal["coffee_table", "other_furniture", "column", "wall", "shaft", "room", "other", "unknown"] = Field(
        description="高亮对象的可能用途，缺少判断依据时为 unknown"
    )
    evidence: str = Field(description="支持判断的可见形态、连接关系或相对位置")
    uncertainty: str = Field(description="可能的其他解释或待人工确认的问题，未发现时填空字符串")
