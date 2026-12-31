"""DWG 预览的磁盘副本，缓存损坏、过期或磁盘不可写时仍允许正常解析。"""

import gzip
import hashlib
import os
import re
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from agile.utils import LogHelper

from backend.core.config import ROOT, Settings
from backend.schemas.cad import CadPreview

logger = LogHelper.get_logger(title="[CAD-CACHE-DISK]")
MIB = 1024**2


@dataclass(frozen=True)
class CachedPreview:
    """保留已解析的只读结果和版本标记，内存层和并发调用方共用同一份对象。"""

    drawing: CadPreview
    etag: str
    size: int
    expires: float


def version(key: str, data: bytes) -> str:
    """把内容校验与归属键绑定，防止错误移动的缓存文件被其他用户加载。"""
    digest = hashlib.sha256(key.encode("ascii"))
    digest.update(data)
    return digest.hexdigest()


class PreviewDisk:
    """只管理专用目录内按摘要分片的压缩文件，按最后访问时间淘汰。"""

    def __init__(self, settings: Settings):
        """记录容量与有效期，不在关闭缓存的情况下创建目录。"""
        self.root = (ROOT / settings.cad_cache_dir).resolve()
        self.capacity = settings.cad_cache_disk_mb * MIB
        self.limit = settings.cad_preview_mb * MIB
        self.ttl = settings.cad_cache_ttl_hours * 3600
        self._lock = Lock()

    def _path(self, key: str) -> Path:
        """只允许内部生成的键，防止分片目录链接越过缓存根目录。"""
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid preview cache key.")
        path = self.root / key[:2] / (key + ".json.gz")
        if path.resolve() != path:
            raise OSError("Unexpected preview cache path.")
        return path

    def read(self, key: str) -> CachedPreview | None:
        """限制解压长度并验证摘要与模型，访问不延长生成时确定的有效期。"""
        if not self.capacity:
            return None
        try:
            path = self._path(key)
            with path.open("rb") as file:
                stat = os.fstat(file.fileno())
                expires = stat.st_mtime + self.ttl
                if expires <= time.time() or stat.st_size > self.capacity:
                    return None
                with gzip.GzipFile(fileobj=file) as stream:
                    checksum = stream.readline(66)
                    data = stream.read(self.limit + 1)
            tag = version(key, data)
            if len(data) > self.limit or checksum != (tag + "\n").encode("ascii"):
                raise ValueError("Invalid preview cache payload.")
            drawing = CadPreview.model_validate_json(data)
            # 部分文件系统不主动维护访问时间，显式记录磁盘淘汰顺序。
            try:
                os.utime(path, ns=(time.time_ns(), stat.st_mtime_ns))
            except OSError:
                # 只读挂载仍可复用校验通过的结果。
                pass
            return CachedPreview(drawing, tag, len(data), expires)
        except FileNotFoundError:
            return None
        except (OSError, EOFError, ValueError, zlib.error, OverflowError) as exc:
            logger.warning("预览缓存不可用，回退解析 reason=%s", type(exc).__name__)
            return None

    def save(self, key: str, drawing: CadPreview) -> CachedPreview:
        """先在同一分片写入临时文件，完整压缩后原子替换，失败不影响本次预览。"""
        data = drawing.model_dump_json().encode()
        result = CachedPreview(drawing, version(key, data), len(data), time.time() + self.ttl)
        if not self.capacity or len(data) > self.limit:
            return result
        try:
            path = self._path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
                with gzip.GzipFile(fileobj=temp, mode="wb", compresslevel=1) as stream:
                    stream.write((result.etag + "\n").encode("ascii"))
                    stream.write(data)
                size = temp.tell()
                temp.close()
                if size <= self.capacity:
                    os.replace(temp.name, path)
            self.cleanup()
        except OSError as exc:
            logger.warning("写入预览缓存失败 reason=%s", type(exc).__name__)
        return result

    def cleanup(self) -> None:
        """只清理本服务生成的分片文件，保留未过期且最近使用的副本。"""
        if not self.capacity:
            return
        with self._lock:
            cutoff = time.time() - self.ttl
            remaining = self.capacity
            removed = 0
            try:
                files = []
                for path in self.root.glob("[0-9a-f][0-9a-f]/*.json.gz"):
                    key = path.name.removesuffix(".json.gz")
                    if not re.fullmatch("[0-9a-f]{64}", key) or path.parent.name != key[:2] or path.resolve() != path:
                        continue
                    try:
                        stat = path.stat()
                    except FileNotFoundError:
                        continue
                    files.append((stat.st_atime_ns, path, stat))
                for _, path, stat in sorted(files, reverse=True):
                    if stat.st_mtime > cutoff and stat.st_size <= remaining:
                        remaining -= stat.st_size
                    else:
                        path.unlink(missing_ok=True)
                        removed += 1
                if removed:
                    logger.info("已清理预览缓存 removed=%s", removed)
            except OSError as exc:
                logger.warning("清理预览缓存失败 reason=%s", type(exc).__name__)
