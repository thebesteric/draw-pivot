"""区分部署目录与上传目录，上传路径由服务端生成。"""

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from backend.core.config import ROOT, Settings
from backend.services.errors import InvalidMaterial, StorageUnavailable, UploadTooLarge
from backend.storage.schema import CadFont, CadFontScope

MAX_BYTES = 32 * 1024 * 1024
SUFFIXES = {".shx", ".ttf", ".ttc", ".otf"}


def font_name(name: str) -> str:
    """校验字体文件名，拒绝路径、控制字符和伪造扩展名。"""
    normalized = name.casefold()
    if (
        not name
        or name.strip() != name
        or len(normalized) > 255
        or re.search(r'[\x00-\x1f<>:"/\\|?*]', name)
        or Path(normalized).suffix not in SUFFIXES
    ):
        raise InvalidMaterial("FONT_INVALID", "Invalid font file name.")
    return normalized


def font_type(name: str, header: bytes) -> str:
    """核对扩展名和二进制文件签名，区分普通形字体与大字体。"""
    suffix = Path(name).suffix.lower()
    if suffix == ".shx":
        if header.startswith(b"AutoCAD-86 bigfont 1.0"):
            return "BIGFONT"
        if header.startswith((b"AutoCAD-86 shapes 1.", b"AutoCAD-86 unifont 1.")):
            return "SHX"
    elif header[:4] in {
        ".ttf": (b"\x00\x01\x00\x00", b"true"),
        ".ttc": (b"ttcf",),
        ".otf": (b"OTTO", b"\x00\x01\x00\x00"),
    }.get(suffix, ()):
        return suffix[1:].upper()
    raise InvalidMaterial("FONT_INVALID", "Font signature mismatch.")


class FontStore:
    """从可控根目录读取字体，上传时独占写入并计算文件摘要。"""

    def __init__(self, settings: Settings):
        """字体上传和项目原件分目录保存，预置目录永远只读。"""
        self.local = (ROOT / settings.cad_font_dir).resolve()
        self.uploads = (ROOT / settings.cad_font_upload_dir).resolve()

    def path(self, row: CadFont) -> Path:
        """仅从服务器记录解析路径，拒绝目录外路径和符号链接。"""
        base = self.local if row.source == "local" else self.uploads
        path = base / row.storage_key
        if path.parent != base or path.resolve() != path:
            raise StorageUnavailable("FONT_STORAGE", "Unexpected font path.")
        return path

    def missing_upload(self, font: CadFont) -> bool:
        """只有明确缺失的上传副本可以恢复，访问受限或路径异常时保留原定位。"""
        if font.source != "upload":
            return False
        try:
            self.path(font).lstat()
        except FileNotFoundError:
            return True
        except (OSError, StorageUnavailable):
            return False
        return False

    def sources(self, rows: Iterable[tuple[CadFontScope, CadFont]]) -> dict[str, tuple[str, str, str] | None]:
        """按项目、个人、系统的顺序匹配，停用项由后续同名可用字体接替。"""
        sources = {}
        disabled = {}
        for scope, font in rows:
            name = scope.font_name
            if sources.get(name):
                continue
            if not scope.is_enabled or not font.is_enabled:
                # 停用项不能抢占有效字体的匹配顺序，尤其是省略扩展名的同名 SHX / TTF。
                disabled[name] = None
                continue
            try:
                path = self.path(font)
            except StorageUnavailable:
                path = self.local / ".invalid"
            sources[name] = (str(path), font.sha256, scope.scope_type)
        for name in disabled:
            sources.setdefault(name, None)
        return sources

    def discover(self, known: set[str]) -> list[dict]:
        """读取可信目录顶层文件，对新登记和待恢复的文件计算摘要，异常文件不阻止服务启动。"""
        items = []
        # 避免目录配置重叠时把个人上传文件登记为系统字体。
        if not self.local.is_dir() or self.local == self.uploads.resolve():
            return items
        for file in sorted(self.local.iterdir()):
            try:
                name = font_name(file.name)
                if name in known or not file.is_file() or file.resolve() != file:
                    continue
                size = file.stat().st_size
                if not 0 < size <= MAX_BYTES:
                    continue
                with file.open("rb") as stream:
                    kind = font_type(name, stream.read(48))
                    stream.seek(0)
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                items.append(
                    {
                        "file_name": name,
                        "font_type": kind,
                        "storage_key": file.name,
                        "size_bytes": size,
                        "sha256": digest,
                        "source": "local",
                        "is_enabled": True,
                    }
                )
                known.add(name)
            except (OSError, InvalidMaterial):
                continue
        return items

    def save(self, file_id: UUID, name: str, stream: BinaryIO) -> CadFont:
        """分块写入本次上传，验证失败仅清理本次创建的文件。"""
        name = font_name(name)
        file = self.uploads / (str(file_id) + Path(name).suffix)
        if file.resolve() != file:
            raise StorageUnavailable("FONT_STORAGE", "Invalid font storage path.")
        digest = hashlib.sha256()
        size = 0
        created = False
        try:
            self.uploads.mkdir(exist_ok=True, parents=True)
            chunk = stream.read(1024 * 1024)
            kind = font_type(name, chunk[:48])
            with file.open("xb") as out:
                created = True
                while chunk:
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise UploadTooLarge("FONT_TOO_LARGE", "Font file exceeds its size limit.")
                    out.write(chunk)
                    digest.update(chunk)
                    chunk = stream.read(1024 * 1024)
            return CadFont(
                id=file_id,
                file_name=name,
                font_type=kind,
                storage_key=file.name,
                size_bytes=size,
                sha256=digest.hexdigest(),
                source="upload",
                is_enabled=True,
            )
        except Exception as exc:
            if created:
                file.unlink(missing_ok=True)
            if isinstance(exc, OSError):
                raise StorageUnavailable("FONT_STORAGE", "Unable to store font.") from exc
            raise
