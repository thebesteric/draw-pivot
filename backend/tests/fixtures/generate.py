import subprocess
import sys
from pathlib import Path

import ezdxf


def generate(folder: Path, converter: Path, name: str, units: int) -> None:
    """绘制已知尺寸的模型和两层嵌套块，导出供端到端测试使用的二进制 DWG。"""
    version = "R2018" if name == "dining" else "R2000"
    doc = ezdxf.new(version, units=units)
    doc.header["$INSUNITS"] = units
    space = doc.modelspace()
    for layer in ("A-WALL", "A-DOOR", "A-FURN", "A-NOTE"):
        doc.layers.add(layer)
    wall = {"layer": "A-WALL"}
    space.add_lwpolyline([(0, 0), (6000, 0), (6000, 4200), (0, 4200)], close=True, dxfattribs=wall)
    space.add_lwpolyline([(150, 150), (150, 4050), (5850, 4050), (5850, 150), (2100, 150), (2100, 0)], dxfattribs=wall)
    space.add_lwpolyline([(150, 150), (1200, 150), (1200, 0)], dxfattribs=wall)
    space.add_line((1200, 150), (1200, 1050), dxfattribs={"layer": "A-DOOR"})
    space.add_arc((1200, 150), 900, 0, 90, dxfattribs={"layer": "A-DOOR"})
    seat = doc.blocks.new("CHAIR")
    seat.add_lwpolyline([(0, 0), (480, 0), (480, 480), (0, 480)], close=True)
    seat.add_line((60, 60), (420, 60))
    desk = doc.blocks.new("TABLE")
    desk.add_lwpolyline([(0, 0), (900, 0), (900, 1800), (0, 1800)], close=True)
    for y in (120, 840):
        desk.add_blockref("CHAIR", (-550, y))
        desk.add_blockref("CHAIR", (1450, y), dxfattribs={"xscale": -1})
    space.add_blockref("TABLE", (4900, 1500), dxfattribs={"layer": "A-FURN", "rotation": 90})
    space.add_circle((1000, 3100), 420, dxfattribs={"layer": "A-FURN"})
    label = "餐厅 01" if version == "R2018" else "01 / DINING"
    space.add_text(label, dxfattribs={"layer": "A-NOTE", "height": 135}).set_placement((2300, 3400))
    doc.saveas(folder / f"{name}.dxf")
    subprocess.run([converter, "--as", version.lower(), "-y", f"{name}.dxf"], cwd=folder, check=True)


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    target = Path(__file__).resolve().parent
    # 同时支持直接运行脚本与 python -m 调用，不依赖启动时所在目录。
    if not __package__:
        sys.path.insert(0, str(target.parents[2]))
    from backend.core.config import ROOT, CadToolSettings
    from backend.core.platform_resolver import PlatformResolver

    converter = PlatformResolver(ROOT).find("libredwg", "dxf2dwg", CadToolSettings().cad_dxf2dwg_path)
    if converter is None:
        sys.exit("未找到可执行的 dxf2dwg，请检查 CAD_DXF2DWG_PATH、平台目录或系统 PATH。")
    with TemporaryDirectory() as tmp:
        for filename, unit in (("dining", 4), ("unitless", 0)):
            generate(Path(tmp), converter, filename, unit)
            (target / f"{filename}.dwg").write_bytes((Path(tmp) / f"{filename}.dwg").read_bytes())
