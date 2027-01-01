"""生成房间精度验算用的二进制样图，设计尺寸由独立基准表复核。"""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf

from backend.core.config import ROOT, CadToolSettings
from backend.core.platform_resolver import PlatformResolver


def partitions() -> ezdxf.document.Drawing:
    """绘制两间共墙房间、零层双扇门、分段窗和一处没有门窗依据的断口，单位毫米。"""
    doc = ezdxf.new("R2018", units=4)
    doc.header["$DIMSTYLE"] = "Standard"
    for name in ("A-PARTITION", "A-GLAZ", "A-WIND", "A-NOTE"):
        doc.layers.add(name)
    space = doc.modelspace()
    wall = {"layer": "A-PARTITION"}
    space.add_lwpolyline([(900, 4000), (0, 4000), (0, 0), (5700, 0)], dxfattribs=wall)
    space.add_line((6700, 0), (7300, 0), dxfattribs=wall)
    space.add_lwpolyline([(8300, 0), (9000, 0), (9000, 4000), (2700, 4000)], dxfattribs=wall)
    space.add_line((5000, 0), (5000, 1200), dxfattribs=wall)
    space.add_line((5000, 4000), (5000, 2800), dxfattribs=wall)
    # 左侧窗框同一块内分为两段，右侧两个独立窗洞之间保留 600 mm 实墙。
    block = doc.blocks.new("GLASS")
    block.add_line((0, 0), (800, 0))
    block.add_line((800, 0), (1800, 0))
    space.add_blockref("GLASS", (900, 4000), dxfattribs={"layer": "A-GLAZ"})
    for x in (5700, 7300):
        space.add_line((x, 0), (x + 1000, 0), dxfattribs={"layer": "A-WIND"})
    # 共墙两面审阅同一扇门时，端点顺序相反，开合几何和来源相同。
    for y, angle in ((1200, 0), (2800, 270)):
        space.add_arc((5000, y), 800, angle, angle + 90)
        bottom = y if y == 1200 else y - 50
        space.add_lwpolyline([(5000, bottom), (5800, bottom), (5800, bottom + 50), (5000, bottom + 50)], close=True)
        start = min(y, 2000)
        space.add_lwpolyline([(5000, start), (5050, start), (5050, start + 800), (5000, start + 800)], close=True)
    for x, label in ((2000, "会议室"), (7000, "办公室")):
        space.add_text(label, dxfattribs={"layer": "A-NOTE", "height": 120}).set_placement((x, 2300))
    space.add_lwpolyline([(16300, 0), (15000, 0), (15000, 4000), (20000, 4000), (20000, 0), (17200, 0)], dxfattribs=wall)
    return doc


def metric() -> ezdxf.document.Drawing:
    """绘制米制大坐标凹角、带斜墙的梯形和内部闭环，保留非整毫米设计尺寸。"""
    doc = ezdxf.new("R2018", units=6)
    doc.header["$DIMSTYLE"] = "Standard"
    for name in ("WALL", "DOOR", "WINDOW", "ROOM"):
        doc.layers.add(name)
    space = doc.modelspace()
    wall = {"layer": "WALL"}

    def at(x: float, y: float) -> tuple[float, float]:
        """保留小于构面网格的偏移，以检验毫米换算及舍入。"""
        return (382.0001254 + x, 18.0003754 + y)

    # L 形顶边留 0.6 mm 数值缝，底边和左侧分别开门、窗。
    for path in [
        [(1, 0), (0, 0), (0, 0.8)],
        [(0, 2.3), (0, 4), (2, 4)],
        [(2.0006, 4), (4, 4), (4, 2.5), (6, 2.5), (6, 0), (1.9, 0)],
    ]:
        space.add_lwpolyline([at(*p) for p in path], dxfattribs=wall)
    space.add_line(at(1, 0), at(1.9, 0), dxfattribs={"layer": "DOOR"})
    space.add_line(at(0, 0.8), at(0, 2.3), dxfattribs={"layer": "WINDOW"})
    space.add_text("起居室", dxfattribs={"layer": "ROOM", "height": 0.12}).set_placement(at(1, 2))
    # 梯形上下底与高度按原始小数验算，右边为斜墙。
    space.add_lwpolyline([at(15, 0), at(20.0002504, 0), at(19, 3.5001254), at(15, 3.5001254)], close=True, dxfattribs=wall)
    space.add_text("书房", dxfattribs={"layer": "ROOM", "height": 0.12}).set_placement(at(17, 2))
    for x, y, w, h in [(30, 0, 6, 4), (31, 1, 0.6, 1.2)]:
        space.add_lwpolyline([at(x, y), at(x + w, y), at(x + w, y + h), at(x, y + h)], close=True, dxfattribs=wall)
    return doc


def main() -> None:
    """仅重建本组样图，保留餐厅样图及其已有的原件摘要。"""
    converter = PlatformResolver(ROOT).find("libredwg", "dxf2dwg", CadToolSettings().cad_dxf2dwg_path)
    if converter is None:
        raise SystemExit("未找到 dxf2dwg，请检查 CAD_DXF2DWG_PATH 或平台目录。")
    with TemporaryDirectory() as tmp:
        for name, draw in (("room_partition", partitions), ("room_metric", metric)):
            draw().saveas(Path(tmp) / f"{name}.dxf")
            subprocess.run([converter, "--as", "r2018", "-y", f"{name}.dxf"], cwd=tmp, check=True)
            Path(__file__).with_name(f"{name}.dwg").write_bytes((Path(tmp) / f"{name}.dwg").read_bytes())


if __name__ == "__main__":
    main()
