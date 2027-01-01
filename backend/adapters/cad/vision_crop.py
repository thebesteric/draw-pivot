"""按原图比例重绘匿名局部线稿，不包含文字、项目标识或原始文件。"""

from io import BytesIO

from PIL import Image, ImageDraw

from backend.adapters.cad.path_sampling import sample
from backend.domain.cad import Bounds
from backend.schemas.cad import CadPreview

SIZE = 640
INK = "#455660"
OUTLINE = "#D4610B"
FILL = "#FFE9D2"


def png(image: Image.Image) -> bytes:
    """仅编码重新绘制的 RGB 像素，不继承原件元信息。"""
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def crop(preview: CadPreview, target_id: str, *, scale: float = 1, isolated: bool = False) -> bytes:
    """按每源图单位对应的毫米数重绘 4.8 米见方的局部，不使用房间名、提示文字或邻近家具标签。"""
    target = next((e for e in preview.entities if e.id == target_id), None)
    if target is None or target.kind not in {"LWPOLYLINE", "POLYLINE"} or not 1e-9 <= scale <= 1e9:
        raise ValueError("Invalid target or drawing unit.")
    x, y = [(lo + hi) / 2 for lo, hi in zip(target.bounds.min, target.bounds.max, strict=True)]
    radius = 2400 / scale
    # 不向模型展示被裁断的目标，也不随特大对象扩大外发范围。
    if max(b - a for a, b in zip(target.bounds.min, target.bounds.max, strict=True)) >= 2 * radius:
        raise ValueError("Target exceeds the local review window.")
    region = Bounds(min=(x - radius, y - radius), max=(x + radius, y + radius))
    hidden = {layer.name for layer in preview.layers if layer.off or layer.frozen}
    if hidden.intersection(preview.styles[target.style_id].layers) or target.text is not None:
        raise ValueError("Target is not visible geometry.")
    image = Image.new("RGB", (SIZE * 2, SIZE * 2), "white")
    draw = ImageDraw.Draw(image)

    remaining = 1_500_000

    def points(path: str) -> list[tuple[float, float]]:
        """仅在内存中换算成局部像素，并将 CAD 的 Y 轴翻转。"""
        nonlocal remaining
        pixels = []
        for u, v in sample(path):
            remaining -= 1
            if remaining < 0:
                raise ValueError("Local drawing exceeds the sampling budget.")
            pixels.append((SIZE + (u - x) * SIZE / radius, SIZE - (v - y) * SIZE / radius))
        return pixels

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
    outline = points(target.path)
    if len(outline) < 4 or outline[0] != outline[-1] or "M" in target.path[1:]:
        raise ValueError("Expected one closed target.")
    draw.polygon(outline, fill=FILL, outline=OUTLINE, width=7)
    return png(image.resize((SIZE, SIZE), Image.Resampling.LANCZOS))
