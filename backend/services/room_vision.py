"""房间内环视觉建议的按需推断、并发合并和短期复用。"""

import asyncio
import hashlib
import json
from collections.abc import Callable
from uuid import UUID

from agile.utils import LogHelper
from cachetools import TTLCache
from pydantic import ValidationError

from backend.adapters.ai import open_structured_model
from backend.adapters.cad.vision_crop import crop
from backend.adapters.room_vision import PROMPT, RoomVisionReviewer
from backend.core.config import AISettings, ModelSettings
from backend.schemas.cad import CadPreview
from backend.schemas.room_vision import VisionFinding, VisionRequest, VisionReview
from backend.services.errors import ServiceError

logger = LogHelper.get_logger(title="[ROOM_VISION]")
CONTRACT = hashlib.sha256((PROMPT + json.dumps(VisionFinding.model_json_schema(), sort_keys=True)).encode()).hexdigest()


def infer(settings: ModelSettings, image: bytes) -> VisionFinding:
    """只在线程内创建模型与连接，调用结束后立即关闭，不传入数据库会话和原图。"""
    with open_structured_model(VisionFinding, settings) as model:
        return RoomVisionReviewer(model).review(image).value


class VisionReviews:
    """应用进程内复用同一目标的视觉建议，仅缓存有效结果，不持久化原图或裁图。"""

    def __init__(self, predict: Callable[[ModelSettings, bytes], VisionFinding] = infer):
        """每个应用实例独立持有缓存和在途任务，测试可注入离线预测器。"""
        self.predict = predict
        self.results = TTLCache(maxsize=512, ttl=3600)
        self.pending: dict[tuple, asyncio.Task[VisionReview]] = {}

    async def review(self, project_id: UUID, file_id: UUID, request: VisionRequest, drawing: CadPreview, scale: float) -> VisionReview:
        """只接受通过项目、主图、分组与内环校验的请求，按匿名图像内容和模型配置隔离建议。"""
        try:
            config = AISettings()
            if not config.ai_room_vision_enabled:
                return VisionReview(status="disabled")
            settings = config.resolve()
        except (ValidationError, OSError):
            logger.warning("视觉复核配置不可用 project_id=%s file_id=%s", project_id, file_id)
            return VisionReview(status="unavailable")

        try:
            image = await asyncio.to_thread(crop, drawing, request.source, scale=scale)
        except (ValueError, ArithmeticError, OSError, IndexError, TypeError):
            logger.warning("局部线稿生成失败 project_id=%s file_id=%s", project_id, file_id)
            return VisionReview(status="crop_failed")
        key = (
            project_id,
            file_id,
            request.scope.sha256,
            request.group_id,
            request.group_version,
            request.source,
            scale,
            hashlib.sha256(image).digest(),
            settings.provider,
            str(settings.base_url),
            settings.model,
            CONTRACT,
        )
        # 同一事件循环中查找和登记之间不能让出控制权。刷新跳过已有值，但复用正在进行的真实调用。
        if task := self.pending.get(key):
            result = await asyncio.shield(task)
            return result.model_copy(update={"cache": "merged"}) if result.finding else result
        if not request.refresh and (finding := self.results.get(key)):
            return self._result(finding, "hit")
        if len(self.pending) >= 4:
            return VisionReview(status="busy")
        task = asyncio.create_task(self._run(key, settings, image, request.refresh))
        self.pending[key] = task
        # 关闭复核面板只取消本次等待，不影响其他用户正在等待的同一目标。
        return await asyncio.shield(task)

    @staticmethod
    def _result(finding: VisionFinding, origin: str) -> VisionReview:
        """保留模型的不确定性和可见依据，明确区分无结论与调用失败。"""
        return VisionReview(status="unknown" if finding.category == "unknown" else "ready", finding=finding, cache=origin)

    async def _run(self, key: tuple, settings: ModelSettings, image: bytes, refresh: bool) -> VisionReview:
        """限制单次等待时间，只有通过契约校验的响应才能替换上一次成功结果。"""
        worker = asyncio.create_task(asyncio.to_thread(self.predict, settings, image))

        def release(done: asyncio.Task[VisionFinding]) -> None:
            """超时不能中止同步 SDK，线程退出后才释放名额，迟到的结果不写入缓存。"""
            if not done.cancelled():
                done.exception()
            self.pending.pop(key, None)

        try:
            async with asyncio.timeout(settings.timeout_seconds):
                finding = await asyncio.shield(worker)
            result = self._result(finding, "refresh" if refresh else "miss")
            self.results[key] = finding
            return result
        except Exception as exc:  # noqa: BLE001
            # 模型适配器或第三方 SDK 可能抛出未分类异常，只记录错误码或类型，不写入请求、响应和凭据。
            reason = exc.code if isinstance(exc, ServiceError) else type(exc).__name__
            logger.warning("视觉复核降级 project_id=%s file_id=%s reason=%s", key[0], key[1], reason)
            return VisionReview(status="unavailable")
        finally:
            if worker.done():
                release(worker)
            else:
                worker.add_done_callback(release)
