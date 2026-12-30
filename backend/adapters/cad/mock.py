from backend.domain.cad import Bounds, InspectionReport, Issue

from . import CadAdapter


class MockCadAdapter(CadAdapter):
    """仅返回固定开发样例，不访问真实文件。"""

    def inspect(self, source: str) -> InspectionReport:
        """返回包含单位待确认问题的固定预检结果，供开发时验证阻断流程。"""
        return InspectionReport(
            source_id=source,
            adapter="mock",
            dwg_version="AC1032",
            source_unit=None,
            bounds_source=Bounds(min=(0, 0), max=(6000, 4200)),
            layers=["0", "A-WALL", "A-DOOR"],
            layouts=["Model", "A-01"],
            entity_counts={"LINE": 12, "INSERT": 1},
            dependencies=[],
            unsupported_objects=[],
            issues=[
                Issue(
                    code="UNIT_UNCONFIRMED",
                    message="模拟预检。请确认图纸单位，或选择一段已知长度进行标定。",
                    blocks=["measure", "generate", "finalize_dwg"],
                )
            ],
        )
