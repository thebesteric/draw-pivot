"""在独立进程内解析由 LibreDWG 导出的临时 DXF，禁止解析外部引用文件。"""

import json
import os
import sys
from pathlib import Path


def main() -> None:
    """以临时文件传递解析结果，退出码区分内存、块展开、图元和控制点上限。"""
    folder = Path(sys.argv[1])
    # ezdxf 导入时会在空目录下扫描所有系统字体，macOS 上可能额外占用数百 MiB。
    # 本进程只用 FontRegistry 提供的字体，在请求目录预置 ezdxf 的空索引，避免扫描宿主机。
    cache = folder / ".cache"
    os.environ["XDG_CACHE_HOME"] = str(cache)
    font_cache = cache / "ezdxf" / "font_manager_cache.json"
    font_cache.parent.mkdir(parents=True, exist_ok=True)
    font_cache.write_text('{"version": 2, "font-faces": []}', encoding="utf-8")

    from .adapter import DrawingLimit, LibreDwgAdapter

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
