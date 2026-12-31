"""验证 DWG 缓存的并发、容量、失效与磁盘回退行为。"""

import asyncio
import hashlib
import os
import time
from unittest.mock import AsyncMock

import pytest

from backend.adapters.cad.mock import MockCadAdapter
from backend.adapters.cad.reader import DwgReader
from backend.core.config import Settings
from backend.schemas.cad import CadPreview
from backend.services.cad_service import preview_key
from backend.services.errors import Conflict
from backend.services.preview_cache import PreviewCache
from backend.storage.preview_cache import PreviewDisk

KEY = "a" * 64


def sample(name: str) -> CadPreview:
    """构造结构有效的轻量预览，缓存测试无需启动 CAD 转换器。"""
    return CadPreview(report=MockCadAdapter().inspect(name), layers=[], styles=[], entities=[])


def test_cache_levels(tmp_path):
    """合并并发、复用内存、跨实例读盘，刷新应替换两层旧数据。"""
    settings = Settings(cad_cache_dir=tmp_path)

    async def check():
        """在同一个事件循环中模拟客户切换与多次重新检测。"""
        cache = PreviewCache(settings)
        load = AsyncMock(return_value=sample("old"))
        results = await asyncio.gather(*(cache.get(KEY, load, False) for _ in range(5)))
        assert load.await_count == 1
        assert [origin for _, origin in results].count("merged") == 4
        old, origin = await cache.get(KEY, load, False)
        assert origin == "memory"
        restarted = PreviewCache(settings)
        disk, origin = await restarted.get(KEY, load, False)
        assert origin == "disk" and disk.etag == old.etag and disk.drawing == old.drawing
        load.return_value = sample("new")
        fresh, _ = await asyncio.gather(*(restarted.get(KEY, load, True) for _ in range(2)))
        assert load.await_count == 2 and fresh[0].etag != old.etag
        assert (await restarted.get(KEY, load, False))[0].drawing == sample("new")
        assert PreviewDisk(settings).read(KEY).drawing == sample("new")

    asyncio.run(check())


def test_cache_eviction(tmp_path):
    """淘汰过期、超量、损坏条目，同时保护缓存目录内的无关文件。"""
    disk = PreviewDisk(Settings(cad_cache_dir=tmp_path, cad_cache_ttl_hours=1))
    other = tmp_path / "notes.txt"
    other.write_text("keep")
    disk.save(KEY, sample("first"))
    path = disk._path(KEY)
    now = time.time()
    os.utime(path, (now - 100, now))
    disk.capacity = path.stat().st_size + 80
    new = "b" * 64
    disk.save(new, sample("second"))
    assert not path.exists() and disk.read(new)
    path = disk._path(new)
    path.write_bytes(b"bad")
    assert disk.read(new) is None
    os.utime(path, (now, now - 3700))
    disk.cleanup()
    assert not path.exists() and other.read_text() == "keep"


def test_refresh_during_load(tmp_path):
    """在途读取被取消时，强制刷新仍应排在旧任务之后，后续普通请求跟随刷新。"""
    cache = PreviewCache(Settings(cad_cache_dir=tmp_path))

    async def check():
        """按事件控制首次转换和刷新顺序，不依赖实际转换耗时。"""
        entered = asyncio.Event()
        release = asyncio.Event()

        async def slow():
            """等候浏览器切走后再结束第一次解析。"""
            entered.set()
            await release.wait()
            return sample("old")

        initial = asyncio.create_task(cache.get(KEY, slow, False))
        await entered.wait()
        initial.cancel()
        with pytest.raises(asyncio.CancelledError):
            await initial
        fresh = AsyncMock(return_value=sample("new"))
        refresh = asyncio.create_task(cache.get(KEY, fresh, True))
        next_view = asyncio.create_task(cache.get(KEY, fresh, False))
        release.set()
        for result, _ in await asyncio.gather(refresh, next_view):
            assert result.drawing == sample("new")
        assert fresh.await_count == 1 and cache.disk.read(KEY).drawing == sample("new")

    asyncio.run(check())


def test_key_isolation(tmp_path):
    """账号、项目、文件、模式、字体和解析限制必须影响版本，同尺寸原件篡改必须拒绝。"""
    path = tmp_path / "example.dwg"
    path.write_bytes(b"dwg")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    reader = DwgReader(Settings(cad_dwg2dxf_path=path))
    path.chmod(0o755)
    identity = ("one", "project", "file", False)
    key = preview_key(reader, path, digest, identity, {})
    for i in range(4):
        other = (*identity[:i], "different", *identity[i + 1 :])
        assert preview_key(reader, path, digest, other, {}) != key
    fonts = {"a.shx": (str(path), digest, "USER")}
    assert preview_key(reader, path, digest, identity, fonts) != key
    reader.settings.cad_max_points += 1
    assert preview_key(reader, path, digest, identity, {}) != key
    path.write_bytes(b"new")
    with pytest.raises(Conflict, match="checksum"):
        preview_key(reader, path, digest, identity, {})


def test_cache_failure(tmp_path):
    """解析失败不能入库，磁盘不可用与内存禁用均不阻断实际预览。"""
    root = tmp_path / "not-a-directory"
    root.write_bytes(b"keep")
    cache = PreviewCache(Settings(cad_cache_dir=root, cad_cache_memory_mb=0))

    async def check():
        """失败后重试可以独立成功。"""
        load = AsyncMock(side_effect=[ValueError("Invalid drawing."), sample("new"), sample("new")])
        with pytest.raises(ValueError):
            await cache.get(KEY, load, False)
        for _ in range(2):
            assert (await cache.get(KEY, load, False))[1] == "miss"
        assert load.await_count == 3 and not cache.memory

    asyncio.run(check())
