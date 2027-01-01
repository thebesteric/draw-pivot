"""生成房间复核对照组。仅输出固定样本的匿名像素，编号和预期答案留在本地。"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from backend.adapters.cad.reader import DwgReader
from backend.core.config import get_settings
from backend.domain.cad import Bounds
from backend.schemas.cad import CadPreview
from scripts.cad_reference import DWG, sample

SIZE = 640
INK = "#455660"
OUTLINE = "#D4610B"
FILL = "#FFE9D2"


@dataclass(frozen=True)
class Case:
    """将本地评分信息与发送给模型的 PNG 分离，未确认样本不参与评分。"""

    name: str
    image: bytes
    expected: str | None


def png(image: Image.Image) -> bytes:
    """仅编码重新绘制的 RGB 像素，不继承原件元信息。"""
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def crop(preview: CadPreview, target_id: str, *, isolated: bool = False) -> bytes:
    """围绕目标中心取 4.8 米见方的局部，不使用房间名、提示文字或邻近家具标签。"""
    target = next((e for e in preview.entities if e.id == target_id), None)
    if target is None or target.kind != "LWPOLYLINE" or preview.report.source_unit != "mm":
        raise ValueError("Invalid target or drawing unit.")
    x, y = [(lo + hi) / 2 for lo, hi in zip(target.bounds.min, target.bounds.max, strict=True)]
    region = Bounds(min=(x - 2400, y - 2400), max=(x + 2400, y + 2400))
    hidden = {layer.name for layer in preview.layers if layer.off or layer.frozen}
    image = Image.new("RGB", (SIZE * 2, SIZE * 2), "white")
    draw = ImageDraw.Draw(image)

    def points(path: str) -> list[tuple[float, float]]:
        """仅在内存中换算成局部像素，并将 CAD 的 Y 轴翻转。"""
        return [(SIZE + (u - x) * SIZE / 2400, SIZE - (v - y) * SIZE / 2400) for u, v in sample(path)]

    if not isolated:
        # 只重绘几何线条，跳过标注、文字、填充、隐藏层及原始颜色。
        for e in preview.entities:
            if e.id == target_id or not e.bounds.intersects(region) or e.text is not None:
                continue
            if e.kind not in {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "POLYLINE", "LWPOLYLINE"}:
                continue
            if e.layer in {"AXIS", "DIM_LEAD", "TREE"} or hidden.intersection(preview.styles[e.style_id].layers):
                continue
            # 分段绘制，避免跨子路径产生虚假的连接线。
            for subpath in e.path.split("M")[1:]:
                draw.line(points("M" + subpath), fill=INK, width=3)
    draw.polygon(points(target.path), fill=FILL, outline=OUTLINE, width=7)
    return png(image.resize((SIZE, SIZE), Image.Resampling.LANCZOS))


def reference_cases(source: Path) -> list[Case]:
    """转换器读取前校验副本摘要，拒绝在同名异版图纸上复用旧实例编号。"""
    preview = DwgReader(get_settings()).read(source, "vision-validation", DWG)
    if preview.report.source_sha256 != DWG:
        raise ValueError("Drawing does not match the calibrated reference.")
    return [
        Case("4E46-isolated", crop(preview, "4E46", isolated=True), "unknown"),
        Case("4E46", crop(preview, "4E46"), "coffee_table"),
        Case("4EBB", crop(preview, "4EBB"), None),
        Case("2074", crop(preview, "2074"), None),
    ]


def controls() -> list[Case]:
    """构造墙段、梁墙交点处的柱和带门小房间，用于发现把结构误认成家具的情况。"""
    cases = []
    for category in ("column", "wall", "room"):
        image = Image.new("RGB", (SIZE, SIZE), "white")
        draw = ImageDraw.Draw(image)
        if category == "column":
            for offset in (307, 333):
                draw.line([(0, offset), (640, offset)], INK, 3)
                draw.line([(offset, 0), (offset, 640)], INK, 3)
            draw.rectangle((272, 272, 368, 368), FILL, OUTLINE, 4)
            draw.line([(272, 272), (368, 368)], OUTLINE, 3)
            draw.line([(272, 368), (368, 272)], OUTLINE, 3)
        else:
            for offset in (0, 22):
                draw.rectangle((48 + offset, 72 + offset, 592 - offset, 494 - offset), outline=INK, width=3)
            draw.rectangle((308, 94, 332, 472), FILL if category == "wall" else "white", OUTLINE if category == "wall" else INK, 3)
            for hinge in (170, 408):
                # 门洞断开墙线，门扇和开启弧位于室内。
                draw.rectangle((hinge, 470, hinge + 94, 496), "white")
                draw.line([(hinge, 494), (hinge, 378)], INK, 3)
                draw.line([(hinge + 94, 472), (hinge + 94, 494)], INK, 3)
                draw.arc((hinge - 94, 378, hinge + 94, 566), 270, 360, INK, 2)
            if category == "room":
                draw.rectangle((72, 96, 306, 470), outline=OUTLINE, width=4)
        cases.append(Case("control-" + category, png(image), category))
    return cases


def orientations(cases: list[Case]) -> list[Case]:
    """按直角旋转同一像素样本，检查摆位方向敏感性，不把旋转结果当成新标注。"""
    result = []
    for angle, method in ((90, Image.Transpose.ROTATE_90), (180, Image.Transpose.ROTATE_180)):
        for case in cases:
            with Image.open(BytesIO(case.image)) as image:
                result.append(Case(f"{case.name}-r{angle}", png(image.transpose(method)), case.expected))
    return result
