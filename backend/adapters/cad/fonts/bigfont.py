"""读取常规中文 BIGFONT 的索引和横排笔画，扩展组合字保留字体回退。"""

from struct import unpack_from

from ezdxf.fonts.shapefile import DataReader, ShapeFile, Symbol, parse_shape_codes


class BigFont:
    """用 GBK 双字节编码按需索引字形，不扫描或展开整个中文字符集。"""

    def __init__(self, data: bytes):
        """检查范围表、八字节索引项和字形正文边界，避免损坏偏移访问其他记录。"""
        start = data.index(b"\x1a") + 1
        _, count, ranges = unpack_from("<HHH", data, start)
        start += 6 + 4 * ranges
        end = start + 8 * count
        if not count or end > len(data):
            raise ValueError("Invalid BIGFONT index.")
        self.records = {}
        self.data = data
        for pos in range(start, end, 8):
            code, length, offset = unpack_from("<HHI", data, pos)
            if length and end <= offset <= len(data) - length:
                self.records[code] = (offset, length)
        name, _, metrics = self._record(0).partition(b"\0")
        metrics = metrics.lstrip(b"\0")
        # 常规记录为上伸、下伸、模式、结束符，双向大字体为字高、模式、结束符。
        self.dual = len(metrics) == 3 and metrics[1:] == bytes([2, 0])
        if len(metrics) not in (3, 4) or metrics[2] not in (0, 2) or (len(metrics) == 4 and metrics[3]):
            raise ValueError("Unsupported BIGFONT metrics.")
        self.face = ShapeFile(name, above=metrics[0], below=0 if self.dual else metrics[1])
        # 常规大字体将起笔、收笔及字宽保存在单字节子形中，记录名不一定是字符编码。
        for code in self.records:
            if 0 < code < 256:
                self._decode(code)

    def _decode(self, code: int) -> None:
        """按零结束的记录名定位笔画，子形保持调用方当前画笔状态。"""
        record = self._record(code)
        _, sep, body = record.partition(b"\0")
        if not sep or not body:
            raise ValueError("Missing BIGFONT stroke data.")
        codes = parse_shape_codes(DataReader(body))
        self.face.shapes[code] = Symbol(code, len(body), b"", (2, *codes) if code > 255 else codes)

    def _record(self, code: int) -> bytes:
        """按已校验的范围读取单个记录。"""
        start, length = self.records[code]
        return self.data[start : start + length]

    def lookup(self, char: str) -> tuple[ShapeFile, int]:
        """去掉可选的双字节字符前缀，交给普通 SHX 笔画解释器绘制。"""
        encoded = char.encode("gbk")
        code = int.from_bytes(encoded, "big")
        if code not in self.face.shapes:
            self._decode(code)
        return self.face, code
