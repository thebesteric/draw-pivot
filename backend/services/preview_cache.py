"""在一个应用进程内复用成功的图纸预览，相同键的并发请求只解析一次。"""

import asyncio
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from threading import Condition

from anyio import to_thread
from cachetools import TLRUCache, cachedmethod

from backend.adapters.cad.room import RoomIndex
from backend.core.config import Settings
from backend.schemas.cad import CadPreview
from backend.storage.preview_cache import MIB, CachedPreview, PreviewDisk

Loader = Callable[[], Awaitable[CadPreview]]


class PreviewCache:
    """内存表与在途任务只在应用事件循环中访问，磁盘和序列化操作交给工作线程。"""

    def __init__(self, settings: Settings):
        """按序列化大小的五倍估计 Python 图元开销，沿用磁盘记录的绝对到期时间。"""
        self.settings = settings
        self.disk = PreviewDisk(settings)
        self.memory = TLRUCache(
            maxsize=settings.cad_cache_memory_mb * MIB,
            ttu=lambda _key, value, _now: value.expires,
            timer=time.time,
            getsizeof=lambda value: value.size * 5,
        )
        self.pending: dict[str, tuple[asyncio.Task, bool]] = {}
        self.stats: Counter[str] = Counter()
        # 索引由分析线程按需构造，独立计量，避免挤出原始预览。
        self._index_ready = Condition()
        self._indexes = TLRUCache(
            maxsize=settings.cad_room_index_memory_mb * MIB,
            ttu=lambda key, _value, _now: key[1],
            timer=time.time,
            getsizeof=lambda index: index.estimated_bytes,
        )

    def room_index(self, entry: CachedPreview) -> RoomIndex:
        """仅在已鉴权、已校验的预览上复用索引。禁用内存缓存时同步禁用索引留存。"""
        if not self.settings.cad_cache_enabled or not self.memory.maxsize or not self._indexes.maxsize or not entry.etag:
            return RoomIndex(entry.drawing)
        return self._build_index(entry)

    # 版本标记绑定用户、文件、字体与内容，到期时间区分内容相同的主动刷新。
    # 同键并发只构建一次，其他图纸可以并行构建，异常和超预算对象不写入缓存。
    @cachedmethod(
        cache=lambda self: self._indexes,
        key=lambda self, entry: (entry.etag, entry.expires),
        condition=lambda self: self._index_ready,
    )
    def _build_index(self, entry: CachedPreview) -> RoomIndex:
        """在工作线程中解析墙线并生成只读检索结构。"""
        return RoomIndex(entry.drawing)

    async def get(self, key: str, load: Loader, refresh: bool) -> tuple[CachedPreview, str]:
        """合并同类请求，手动刷新必须在旧读取结束后重新加载，避免旧任务覆盖新副本。"""
        previous, refreshing = self.pending.get(key, (None, False))
        if previous and (not refresh or refreshing):
            self.stats["merged"] += 1
            entry, _ = await asyncio.shield(previous)
            return entry, "merged"
        # 在首次等待前登记任务，取消单次 HTTP 请求不会中断其他等待者。
        task = asyncio.create_task(self._resolve(key, load, refresh, previous))
        self.pending[key] = task, refresh
        task.add_done_callback(lambda done: self._finish(key, done))
        return await asyncio.shield(task)

    def _finish(self, key: str, task: asyncio.Task) -> None:
        """仅移除本次任务，并取走所有调用者取消后可能无人接收的异常。"""
        if self.pending.get(key, (None,))[0] is task:
            self.pending.pop(key)
        if not task.cancelled():
            task.exception()

    async def _resolve(self, key: str, load: Loader, refresh: bool, previous: asyncio.Task | None):
        """逐层读取，解析成功才发布缓存，超大对象不放入内存。"""
        if previous:
            await asyncio.gather(previous, return_exceptions=True)
        if not refresh:
            if entry := self.memory.get(key):
                self.stats["memory"] += 1
                return entry, "memory"
            entry = await to_thread.run_sync(self.disk.read, key)
        else:
            entry = None
        if entry is None:
            origin = "refresh" if refresh else "miss"
            drawing = await load()
            entry = await to_thread.run_sync(self.disk.save, key, drawing)
        else:
            origin = "disk"
        self.memory.pop(key, None)
        if self.memory.getsizeof(entry) <= self.memory.maxsize:
            self.memory[key] = entry
        self.stats[origin] += 1
        return entry, origin
