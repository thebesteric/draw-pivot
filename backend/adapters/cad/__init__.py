from abc import ABC, abstractmethod
from pathlib import Path

from backend.domain.cad import Bounds, CadDocument, InspectionReport
from backend.schemas.cad import CadPreview


class CadAdapter(ABC):
    """输入引用均由服务端解析。未接入的能力必须显式失败。"""

    @abstractmethod
    def inspect(self, source: str) -> InspectionReport:
        """预检源图，返回图纸元数据和影响后续操作的问题。"""

    def extract(self, source: str, selection: Bounds | None) -> CadDocument:
        """提取指定范围内的图元，未指定范围时处理整张图纸。"""
        raise NotImplementedError("Entity extraction is not implemented.")

    def render_preview(self, document: CadDocument, sheet_id: str) -> CadPreview:
        """生成指定图纸的 SVG 参数，每个元素内嵌源图映射。"""
        raise NotImplementedError("SVG preview rendering is not implemented.")

    def write_dwg(self, source_copy: Path, document: dict) -> Path:
        """将设计内容写入源图副本并返回生成文件的路径。"""
        raise NotImplementedError("DWG writing is not implemented.")

    def reopen_and_check(self, dwg: Path, manifest: dict) -> list:
        """回读生成的 DWG 并按清单检查差异。"""
        raise NotImplementedError("DWG read-back validation is not implemented.")

    def plot(self, dwg: Path, sheet_ids: list[str], profile: dict) -> list[Path]:
        """按打印配置输出选定布局并返回文件路径列表。"""
        raise NotImplementedError("Layout plotting is not implemented.")
