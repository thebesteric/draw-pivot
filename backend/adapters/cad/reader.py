"""在独立临时目录内完成 DWG 转换与二维图元提取。"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil
from pydantic import ValidationError

from backend.core.config import ROOT, CadToolSettings, Settings
from backend.core.platform_resolver import PlatformResolver
from backend.schemas.cad import CadPreview
from backend.services.errors import Conflict, InvalidMaterial, StorageUnavailable

MIB = 1024**2
WORKER_LIMITS = {3: "CAD_MEMORY_LIMIT", 4: "CAD_BLOCK_LIMIT", 5: "CAD_ENTITY_LIMIT", 6: "CAD_POINT_LIMIT"}


def converter(settings: CadToolSettings) -> Path:
    """在当前平台定位预览程序，显式路径错误或工具缺失时返回统一业务错误。"""
    path = PlatformResolver(ROOT).find("libredwg", "dwg2dxf", settings.cad_dwg2dxf_path)
    if path is None:
        raise StorageUnavailable("CAD_UNAVAILABLE", "DWG converter is not installed.")
    return path


class DwgReader:
    """为本机转换器和几何解析进程分配统一的时间与资源预算。"""

    def __init__(self, settings: Settings):
        """使用应用配置，单次调用的状态仅保留在临时目录中。"""
        self.settings = settings

    def _run(self, args: list[str], cwd: Path, output: Path, limit: int, deadline: float) -> None:
        """不经命令行解释器启动程序，轮询工作集和输出大小，异常时回收子进程。"""
        # 仅继承运行时必需的环境变量，避免将数据库和认证配置交给外部程序。
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "HOME"}
        }
        env.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR", "USERPROFILE", "HOME"), str(output.parent)))
        with subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            try:
                while proc.poll() is None:
                    if time.monotonic() >= deadline:
                        raise InvalidMaterial("CAD_TIMEOUT", "Drawing conversion timed out.")
                    try:
                        if psutil.Process(proc.pid).memory_info().rss > self.settings.cad_memory_mb * MIB:
                            raise InvalidMaterial("CAD_MEMORY_LIMIT", "Drawing conversion exceeds the memory budget.")
                    except psutil.NoSuchProcess:
                        break
                    if output.exists() and output.stat().st_size > limit:
                        raise InvalidMaterial("CAD_LIMIT", "Drawing output exceeds the size limit.")
                    time.sleep(0.05)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            # 只对几何提取进程解释约定的退出码，避免误判外部转换器的错误。
            if output.suffix == ".json" and proc.returncode in WORKER_LIMITS:
                raise InvalidMaterial(WORKER_LIMITS[proc.returncode], "Drawing exceeds the extraction budget.")
            if output.exists() and output.stat().st_size > limit:
                raise InvalidMaterial("CAD_LIMIT", "Drawing exceeds the preview budget.")
            if proc.returncode or not output.is_file() or not output.stat().st_size:
                raise InvalidMaterial("CAD_INVALID", "Drawing conversion failed.")

    def check_font(self, path: Path, digest: str) -> None:
        """通过受限子进程试绘字形，只有内容摘要匹配才允许启用。"""
        try:
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise StorageUnavailable("FONT_STORAGE", "Font content changed.")
            with TemporaryDirectory(prefix="draw-font-") as temp:
                result = Path(temp) / "check.txt"
                self._run(
                    [sys.executable, "-m", "backend.adapters.cad.fonts.check", str(path), str(result)],
                    ROOT,
                    result,
                    32,
                    time.monotonic() + min(15, self.settings.cad_timeout_seconds),
                )
        except InvalidMaterial as exc:
            raise InvalidMaterial("FONT_INVALID", "Font validation failed.") from exc
        except (OSError, psutil.Error) as exc:
            raise StorageUnavailable("FONT_STORAGE", "Font validation unavailable.") from exc

    def read(self, path: Path, source: str, digest: str, fonts: dict | None = None) -> CadPreview:
        """比对副本与上传摘要，转换器永远只接收固定名称的副本。"""
        binary = converter(self.settings)
        deadline = time.monotonic() + self.settings.cad_timeout_seconds
        try:
            with TemporaryDirectory(prefix="draw-pivot-") as temp:
                folder = Path(temp)
                dwg, dxf, preview = folder / "source.dwg", folder / "source.dxf", folder / "preview.json"
                shutil.copyfile(path, dwg)
                with dwg.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise Conflict("CAD_CHANGED", "Source checksum mismatch.")
                dwg.chmod(0o400)
                self._run([str(binary), "source.dwg"], folder, dxf, 256 * MIB, deadline)
                # 用独立文件传递可信清单，明确区分空字体库和直接调用时的配置目录。
                if fonts is not None:
                    (folder / "fonts.json").write_text(json.dumps(fonts), encoding="utf-8")
                self._run(
                    [
                        sys.executable,
                        "-m",
                        "backend.adapters.cad.worker",
                        temp,
                        source,
                        str(self.settings.cad_max_entities),
                        str(self.settings.cad_max_points),
                        str(ROOT / self.settings.cad_font_dir),
                        "catalog" if fonts is not None else "directory",
                    ],
                    ROOT,
                    preview,
                    self.settings.cad_preview_mb * MIB,
                    deadline,
                )
                result = CadPreview.model_validate_json(preview.read_bytes())
                # 以复制后核验的原件摘要绑定诊断快照，不能用 DWG 格式版本代替文件版本。
                result.report.source_sha256 = digest
                return result
        except ValidationError as exc:
            raise InvalidMaterial("CAD_INVALID", "Invalid drawing result.") from exc
        except (OSError, psutil.Error) as exc:
            raise StorageUnavailable("CAD_UNAVAILABLE", "Drawing conversion unavailable.") from exc
