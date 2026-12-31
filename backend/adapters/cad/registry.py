from collections.abc import Iterable

from .parsers.base import EntityParser
from .parsers.block import BlockParser
from .parsers.curve import CurveParser
from .parsers.dimension import DimensionParser
from .parsers.hatch import HatchParser
from .parsers.point import PointParser
from .parsers.text import TextParser
from .parsers.wipeout import WipeoutParser


class ParserRegistry:
    """按 DXF 类型选择解析策略，禁止重复注册导致解析行为被静默覆盖。"""

    def __init__(self, parsers: Iterable[EntityParser]):
        """为每种对象类型绑定一个策略实例。"""
        self._parsers: dict[str, EntityParser] = {}
        for parser in parsers:
            for kind in parser.kinds:
                if kind in self._parsers:
                    raise ValueError(f"Duplicate CAD parser for {kind}.")
                self._parsers[kind] = parser

    def get(self, kind: str) -> EntityParser | None:
        """未知类型交由统一预检处理。"""
        return self._parsers.get(kind)


def default_registry() -> ParserRegistry:
    """装配当前支持的几何、文字和容器策略。"""
    return ParserRegistry(
        [CurveParser(), TextParser(), BlockParser(), DimensionParser(), HatchParser(), WipeoutParser(), PointParser()]
    )
