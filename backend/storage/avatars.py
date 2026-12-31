"""用户头像本地存储，按独立目录保存并校验图片文件头与大小限制。"""

from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from agile.utils import LogHelper

from backend.core.config import ROOT, Settings
from backend.services.errors import InvalidMaterial, StorageUnavailable, UploadTooLarge

logger = LogHelper.get_logger(title="[AVATARS]")
MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def validate_avatar(name: str, header: bytes) -> str:
    """校验头像文件扩展名与文件头魔数，拒绝 SVG 等脚本化格式，返回标准化扩展名。"""
    if not header:
        raise InvalidMaterial("AVATAR_INVALID", "The uploaded avatar file is empty.")
    suffix = Path(name).suffix.lower()
    if suffix not in MEDIA_TYPES:
        raise InvalidMaterial("AVATAR_INVALID", "Unsupported avatar image format.")
    if suffix == ".png":
        valid = header.startswith(b"\x89PNG\r\n\x1a\n")
    elif suffix in {".jpg", ".jpeg"}:
        valid = header.startswith(b"\xff\xd8\xff")
    else:
        valid = header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    if not valid:
        raise InvalidMaterial("AVATAR_INVALID", "Avatar file header does not match its extension.")
    return ".jpg" if suffix == ".jpeg" else suffix


class AvatarStore:
    """将用户头像保存在独立受控目录中，每次上传生成新文件名以隔离并发读写。"""

    def __init__(self, settings: Settings):
        """解析头像存储根目录和单文件大小上限。"""
        self.root = (ROOT / settings.avatar_storage_dir).resolve()
        self.max_bytes = settings.avatar_max_mb * 1024 * 1024

    def path(self, key: str) -> Path:
        """根据存储键解析物理路径，拦截路径遍历与符号链接越界。"""
        if not key or "/" in key or "\\" in key or key in {".", ".."}:
            raise StorageUnavailable("AVATAR_STORAGE", "Unexpected avatar storage key.")
        target = (self.root / key).resolve()
        if target.parent != self.root:
            raise StorageUnavailable("AVATAR_STORAGE", "Unexpected avatar storage path.")
        return target

    @staticmethod
    def media_type(key: str) -> str:
        """按受控后缀返回安全的图片响应类型。"""
        return MEDIA_TYPES.get(Path(key).suffix.lower(), "application/octet-stream")

    def save(self, avatar_id: UUID, filename: str, source: BinaryIO) -> str:
        """分块写入新头像并限制体积，失败时清理半成品文件。"""
        chunk = source.read(65536)
        suffix = validate_avatar(filename, chunk[:64])
        key = f"{avatar_id}{suffix}"
        target = self.root / key
        created = False
        size = 0
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            # 独占创建确保新头像不会覆盖已有文件，替换旧头像在事务提交后单独清理。
            with target.open("xb") as output:
                created = True
                while chunk:
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadTooLarge("AVATAR_TOO_LARGE", "Avatar exceeds the size limit.")
                    output.write(chunk)
                    chunk = source.read(65536)
            return key
        except Exception as exc:
            if created:
                self.discard(key)
            if isinstance(exc, OSError):
                logger.error("写入头像失败 avatar_id=%s error=%s", avatar_id, type(exc).__name__)
                raise StorageUnavailable("AVATAR_STORAGE", "Unable to save avatar file.") from exc
            raise

    def discard(self, key: str | None) -> None:
        """安全删除旧头像或未提交的临时头像，忽略不存在的文件。"""
        if not key:
            return
        try:
            self.path(key).unlink(missing_ok=True)
        except (OSError, StorageUnavailable):
            logger.warning("清理头像文件失败 key=%s", key)
