from abc import ABC, abstractmethod
from pathlib import Path

from backend.domain.cad import Bounds, InspectionReport


class CadAdapter(ABC):
    """输入引用均由服务端解析。未接入的能力必须显式失败。"""

    @abstractmethod
    def inspect(self, source: str) -> InspectionReport: ...

    def extract(self, source: str, selection: Bounds | None) -> dict:
        raise NotImplementedError("尚未接入图元提取")

    def render_preview(
        self, document: dict, sheet_id: str
    ) -> tuple[str, dict[str, str]]:
        raise NotImplementedError("尚未接入 SVG 预览")

    def write_dwg(self, source_copy: Path, document: dict) -> Path:
        raise NotImplementedError("尚未接入 DWG 写入")

    def reopen_and_check(self, dwg: Path, manifest: dict) -> list:
        raise NotImplementedError("尚未接入 DWG 回读")

    def plot(self, dwg: Path, sheet_ids: list[str], profile: dict) -> list[Path]:
        raise NotImplementedError("尚未接入布局打印")
