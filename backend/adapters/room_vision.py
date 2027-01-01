"""组装 CAD 视觉复核提示与匿名线稿，提供方和连接由模型工厂管理。"""

from base64 import b64encode

from langchain_core.messages import HumanMessage

from backend.adapters.ai import ModelReply, StructuredModel
from backend.schemas.room_vision import VisionFinding
from backend.services.errors import ServiceError

PROMPT = """请独立复核室内 CAD 局部线稿中橙色高亮的单个对象，灰色线为周边环境，图像边缘可能截断其他对象。
请在茶几 coffee_table、其他家具 other_furniture、柱 column、墙 wall、井道 shaft、房间 room、其他 other 中判断其用途。
仅依据可见形态、连接和相邻物件。颜色仅用于定位。孤立轮廓或证据不足时选 unknown，不猜尺寸和图层。
用中文简短描述可见依据与疑点，各不超过两句话。"""


class RoomVisionReviewer:
    """单图单次推断，不保留对话，不访问项目数据，也不生成排除操作。"""

    def __init__(self, model: StructuredModel[VisionFinding]):
        """注入绑定视觉输出契约的模型，便于复用连接和替换实现。"""
        self.model = model

    def review(self, image: bytes) -> ModelReply[VisionFinding]:
        """只传统一问题和匿名图像，拒绝没有可见依据的分类。"""
        message = HumanMessage(
            content=[
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64encode(image).decode("ascii")}},
            ]
        )
        result = self.model.invoke([message])
        if not result.value.evidence.strip():
            raise ServiceError("VISION_OUTPUT", "Missing visual evidence.")
        return result
