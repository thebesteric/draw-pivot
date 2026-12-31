"""本地原件存储，所有文件均在受控目录中按编号独立保存。"""

import hashlib
import re
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from agile.utils import LogHelper

from backend.services.errors import InvalidMaterial, StorageUnavailable, UploadTooLarge

logger = LogHelper.get_logger(title="[STORAGE]")
DOCUMENTS = {".txt", ".md", ".csv", ".pdf", ".docx", ".xlsx", ".pptx"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
FORMATS = {
    "main_dwg": {".dwg"},
    "render": IMAGES,
    "document": DOCUMENTS,
    "supplement": DOCUMENTS | IMAGES | {".dwg"},
}


def validate_file(name: str, category: str, header: bytes) -> None:
    """检查文件名、扩展名和基本文件头，完整图纸校验留给 CAD 预检。"""
    if not header:
        raise InvalidMaterial("EMPTY_FILE", "The uploaded file is empty.")
    suffix = Path(name).suffix.lower()
    if len(name) > 255 or re.search(r'[\x00-\x1f<>:"/\\|?*]', name) or suffix not in FORMATS[category]:
        raise InvalidMaterial("INVALID_FILE", "Invalid file name or category.")
    signatures = {
        ".pdf": b"%PDF-",
        ".png": b"\x89PNG\r\n\x1a\n",
        ".jpg": b"\xff\xd8\xff",
        ".jpeg": b"\xff\xd8\xff",
        ".docx": b"PK\x03\x04",
        ".xlsx": b"PK\x03\x04",
        ".pptx": b"PK\x03\x04",
    }
    if suffix in signatures:
        valid = header.startswith(signatures[suffix])
    elif suffix == ".dwg":
        valid = bool(re.match(rb"AC10[0-9]{2}", header))
    elif suffix == ".webp":
        valid = header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    else:
        valid = b"\x00" not in header
    if not valid:
        raise InvalidMaterial("INVALID_FILE", "The file header does not match its extension.")


class LocalFileStore:
    """按项目隔离原始文件，所有物理路径仅由服务端编号构建。"""

    def __init__(self, root: Path, max_bytes: int):
        """绑定存储根目录和单个文件允许的最大字节数。"""
        self.root = root.resolve()
        self.max_bytes = max_bytes

    def path(self, project_id: UUID, file_id: UUID) -> Path:
        """校验解析后的目录归属，防止符号链接将访问引向其他项目。"""
        path = self.root / str(project_id) / str(file_id)
        if path.resolve() != path:
            raise StorageUnavailable("STORAGE_UNAVAILABLE", "Unexpected storage path.")
        return path

    def save(self, path: Path, source: BinaryIO, name: str, category: str) -> tuple[int, str]:
        """分块写入全新文件并计算摘要，发生错误时清理本次创建的半成品。"""
        size = 0
        digest = hashlib.sha256()
        created = False
        try:
            chunk = source.read(1024 * 1024)
            validate_file(name, category, chunk[:4096])
            path.parent.mkdir(parents=True, exist_ok=True)
            # 独占创建使并发上传不会覆盖已有原件。
            with path.open("xb") as output:
                created = True
                while chunk:
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadTooLarge("FILE_TOO_LARGE", "Upload exceeds the configured limit.")
                    digest.update(chunk)
                    output.write(chunk)
                    chunk = source.read(1024 * 1024)
            return size, digest.hexdigest()
        except Exception as exc:
            if created:
                self.discard(path)
            if isinstance(exc, OSError):
                logger.error("写入原件失败 file_id=%s error=%s", path.name, type(exc).__name__)
                raise StorageUnavailable("STORAGE_UNAVAILABLE", "Unable to save file.") from exc
            raise

    @staticmethod
    def discard(path: Path) -> None:
        """数据库写入失败时移除本次上传的文件，保留原始异常。"""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.error("未能清理未提交的原件 file_id=%s", path.name)
