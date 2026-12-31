"""在独立进程内解析由 LibreDWG 导出的临时 DXF，禁止解析外部引用文件。"""

import json
import sys
from pathlib import Path

from .adapter import DrawingLimit, LibreDwgAdapter


def main() -> None:
    """以临时文件传递解析结果，退出码区分内存、块展开、图元和控制点上限。"""
    folder = Path(sys.argv[1])
    with (folder / "source.dwg").open("rb") as stream:
        version = stream.read(6).decode("ascii")
    try:
        fonts = Path(sys.argv[5]) if len(sys.argv) > 5 else None
        if len(sys.argv) > 6 and sys.argv[6] == "catalog":
            fonts = json.loads((folder / "fonts.json").read_text(encoding="utf-8"))
        adapter = LibreDwgAdapter(
            folder / "source.dxf",
            version,
            int(sys.argv[3]),
            int(sys.argv[4]),
            include_hidden=True,
            font_dir=fonts,
        )
        document = adapter.extract(sys.argv[2], None)
        result = adapter.render_preview(document, "Model")
        (folder / "preview.json").write_text(result.model_dump_json(), encoding="utf-8")
    except DrawingLimit as exc:
        sys.exit(exc.status)
    except MemoryError:
        sys.exit(3)


if __name__ == "__main__":
    main()
