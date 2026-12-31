"""安装并验证仓库固定版本的 LibreDWG，使用 python -m scripts.install_libredwg 运行。"""

import hashlib
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.platform_resolver import PlatformResolver

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.15"
ARCHIVE = ROOT / "libs" / "libredwg" / f"libredwg-{VERSION}.tar.xz"
SHA256 = "fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d"
PROGRAMS = ("dwg2dxf", "dxf2dwg")


def build(work: Path) -> Path:
    """校验并解开固定版本的源码，仅在临时目录内编译所需的两个程序。"""
    with ARCHIVE.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
            raise ValueError("LibreDWG archive digest mismatch.")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:xz") as archive:
            archive.extractall(work, filter="data")

    source = work / f"libredwg-{VERSION}"
    # 静态链接 LibreDWG，避免移动转换器后仍要从临时构建目录加载它的动态库。
    subprocess.run(
        ["./configure", "--disable-shared", "--enable-static", "--disable-bindings", "--disable-docs", "--disable-werror"],
        cwd=source,
        check=True,
    )
    subprocess.run(["make", "-j2", "-C", "src"], cwd=source, check=True)
    subprocess.run(["make", "-j2", "-C", "programs", *PROGRAMS], cwd=source, check=True)
    return source / "programs"


def verify(directory: Path, work: Path, suffix: str) -> None:
    """验证版本与双向转换，所有输入输出均为临时副本。"""
    reader, writer = (directory / (name + suffix) for name in PROGRAMS)
    for program in (reader, writer):
        result = subprocess.run([program, "--version"], cwd=work, check=True, capture_output=True, timeout=15)
        if VERSION.encode() not in (result.stdout + result.stderr).split():
            raise ValueError("Unexpected LibreDWG version.")
    shutil.copyfile(ROOT / "backend/tests/fixtures/unitless.dwg", work / "source.dwg")
    subprocess.run([reader, "source.dwg"], cwd=work, check=True, timeout=30)
    (work / "source.dxf").rename(work / "result.dxf")
    subprocess.run([writer, "--as", "r2000", "-y", "result.dxf"], cwd=work, check=True, timeout=30)
    if not (work / "result.dwg").read_bytes().startswith(b"AC1015"):
        raise ValueError("Invalid DWG conversion result.")


def install(resolver: PlatformResolver) -> None:
    """已有目录只做验证，首次安装通过同一文件系统内的目录重命名发布。"""
    target = resolver.directory("libredwg")
    if target is None or resolver.platform_key not in {"windows-x64", "macos-arm64", "macos-x64", "linux-x64", "linux-arm64"}:
        raise ValueError("Unsupported LibreDWG build platform.")
    windows = resolver.system.casefold() == "windows"
    with TemporaryDirectory(prefix="draw-pivot-build-") as temp:
        work = Path(temp)
        if windows or target.exists():
            verify(target, work, ".exe" if windows else "")
            return
        # configure 强制检查 pkg-config，提前提示，避免解包后才发现缺少工具。
        for tool in ("make", "pkg-config"):
            if not shutil.which(tool):
                raise FileNotFoundError(2, "Required build tool is missing.", tool)
        binaries = build(work)
        # 只发布通过验证的可执行文件。已有目录不覆盖，避免误删手动部署的依赖。
        with TemporaryDirectory(dir=target.parent) as staging:
            candidate = Path(staging) / target.name
            candidate.mkdir()
            for name in PROGRAMS:
                shutil.copy2(binaries / name, candidate / name)
            verify(candidate, work, "")
            candidate.rename(target)


if __name__ == "__main__":
    platform = PlatformResolver(ROOT)
    print(f"检查 LibreDWG {VERSION}，当前平台 {platform.platform_key or '未知'}", flush=True)
    try:
        install(platform)
    except FileNotFoundError as exc:
        sys.exit(f"缺少构建工具或文件 {exc.filename}，请检查本机依赖和仓库文件，详见 libs/README.md。")
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError):
        sys.exit("LibreDWG 安装或验证失败。请核对平台、仓库文件、执行权限和本机编译环境，详见 libs/README.md。")
    print("LibreDWG 双向转换验证通过。")
