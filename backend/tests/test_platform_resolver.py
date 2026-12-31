"""验证本机工具选择、部署优先级和各平台的安装边界。"""

from pathlib import Path

import pytest

from backend.core.config import CadToolSettings
from backend.core.platform_resolver import PlatformResolver
from scripts import install_libredwg


def executable(path: Path) -> Path:
    """创建用于测试查找顺序的文件，不执行模拟程序。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"test")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize(
    "system,machine,key,suffix",
    [
        ("Windows", "AMD64", "windows-x64", ".exe"),
        ("Darwin", "arm64", "macos-arm64", ""),
        ("Darwin", "x86_64", "macos-x64", ""),
        ("Linux", "x86_64", "linux-x64", ""),
        ("Linux", "aarch64", "linux-arm64", ""),
    ],
)
def test_tool_priority(tmp_path, monkeypatch, system, machine, key, suffix):
    """在各平台模拟内置程序、配置覆盖、无效覆盖与 PATH 回退。"""
    resolver = PlatformResolver(tmp_path, system, machine)
    assert resolver.platform_key == key
    name = "dwg2dxf" + suffix
    installed = executable(tmp_path / "external" / name)
    monkeypatch.setattr("shutil.which", lambda value: str(installed) if value == name else None)
    executable(tmp_path / "libs/libredwg" / name)
    assert resolver.find("libredwg", "dwg2dxf") == installed
    bundled = executable(tmp_path / "libs/libredwg" / key / name)
    assert resolver.find("libredwg", "dwg2dxf") == bundled
    override = executable(tmp_path / "other tools" / name)
    assert resolver.find("libredwg", "dwg2dxf", override.relative_to(tmp_path)) == override
    assert resolver.find("libredwg", "dwg2dxf", tmp_path / "missing") is None
    assert resolver.find("libredwg", "dwg2dxf", tmp_path) is None


def test_platform_isolation(tmp_path, monkeypatch):
    """未知平台和不同处理器都不能误用已存在的 x64 工具。"""
    monkeypatch.setattr("shutil.which", lambda _: None)
    executable(tmp_path / "libs/libredwg/linux-x64/dxf2dwg")
    for system, machine in (("Linux", "arm64"), ("Linux", "unknown"), ("unknown", "AMD64")):
        assert PlatformResolver(tmp_path, system, machine).find("libredwg", "dxf2dwg") is None


def test_tool_permissions(tmp_path, monkeypatch):
    """不可执行的显式路径必须报缺失，不交给子进程。"""
    resolver = PlatformResolver(tmp_path, "Darwin", "arm64")
    tool = executable(tmp_path / "dwg2dxf")
    monkeypatch.setattr("os.access", lambda *_: False)
    assert resolver.find("libredwg", "dwg2dxf", tool) is None


def test_cad_tool_settings(tmp_path, monkeypatch):
    """两个转换方向独立配置，无需依赖后端数据库及 JWT 配置。"""
    env = tmp_path / ".env"
    env.write_text("CAD_DWG2DXF_PATH=tools/reader\nCAD_DXF2DWG_PATH=tools/writer\n", encoding="utf-8")
    monkeypatch.delenv("CAD_DWG2DXF_PATH", raising=False)
    monkeypatch.delenv("CAD_DXF2DWG_PATH", raising=False)
    settings = CadToolSettings(_env_file=env)
    assert settings.cad_dwg2dxf_path == Path("tools/reader")
    assert settings.cad_dxf2dwg_path == Path("tools/writer")


def test_reject_corrupt_archive(tmp_path, monkeypatch):
    """源码摘要不符时必须在解包和运行构建脚本之前中止。"""
    archive = tmp_path / "invalid.tar.xz"
    archive.write_bytes(b"invalid")
    monkeypatch.setattr(install_libredwg, "ARCHIVE", archive)
    with pytest.raises(ValueError, match="digest mismatch"):
        install_libredwg.build(tmp_path)


def test_publish_only_verified_tools(tmp_path, monkeypatch):
    """模拟本地构建，只发布通过验证的程序，重复安装沿用原目录。"""
    resolver = PlatformResolver(tmp_path, "Darwin", "arm64")
    source = tmp_path / "built"
    target = tmp_path / "libs/libredwg/macos-arm64"
    target.parent.mkdir(parents=True)
    for name in install_libredwg.PROGRAMS:
        executable(source / name)
    monkeypatch.setattr("shutil.which", lambda name: name)
    monkeypatch.setattr(install_libredwg, "build", lambda _: source)

    def reject(*_):
        """模拟构建产物不能独立运行。"""
        raise ValueError("Invalid program.")

    monkeypatch.setattr(install_libredwg, "verify", reject)
    with pytest.raises(ValueError, match="Invalid program"):
        install_libredwg.install(resolver)
    assert not target.exists()
    monkeypatch.setattr(install_libredwg, "verify", lambda *_: None)
    install_libredwg.install(resolver)
    assert {p.name for p in target.iterdir()} == set(install_libredwg.PROGRAMS)
    monkeypatch.setattr(install_libredwg, "build", reject)
    install_libredwg.install(resolver)
