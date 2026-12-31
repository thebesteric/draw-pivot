"""跨平台定位项目自带的命令行工具以及系统安装的程序。"""

import os
import platform
import shutil
from dataclasses import dataclass, field
from pathlib import Path

_SYSTEMS = {"windows": "windows", "darwin": "macos", "linux": "linux"}
_MACHINES = {"amd64": "x64", "x86_64": "x64", "x64": "x64", "arm64": "arm64", "aarch64": "arm64"}


@dataclass(frozen=True)
class PlatformResolver:
    """按当前进程的平台选择工具，不跨架构借用其他目录中的二进制文件。"""

    root: Path
    system: str = field(default_factory=platform.system)
    machine: str = field(default_factory=platform.machine)

    @property
    def platform_key(self) -> str | None:
        """统一系统与架构别名，未知组合跳过项目内置目录。"""
        system = _SYSTEMS.get(self.system.casefold())
        machine = _MACHINES.get(self.machine.casefold())
        if not system or not machine:
            return None
        return f"{system}-{machine}"

    def directory(self, library: str) -> Path | None:
        """定位指定依赖的本机目录，供安装和运行共用。"""
        key = self.platform_key
        return self.root / "libs" / library / key if key else None

    @staticmethod
    def _executable(path: Path) -> Path | None:
        """拒绝目录和失去执行权限的文件，子进程切换目录前转为绝对路径。"""
        if path.is_file() and os.access(path, os.X_OK):
            return path.absolute()
        return None

    def find(self, library: str, program: str, configured: Path | None = None) -> Path | None:
        """按显式路径、平台目录、系统 PATH 顺序定位，程序名由项目内部提供。"""
        if configured is not None:
            # 运维显式指定版本时，配置错误不允许悄悄换用其他程序。
            return self._executable(self.root / configured)
        name = program + ".exe" if self.system.casefold() == "windows" else program
        directory = self.directory(library)
        if directory:
            bundled = self._executable(directory / name)
            if bundled:
                return bundled
        installed = shutil.which(name)
        return self._executable(Path(installed)) if installed else None
