"""用自制二进制 DWG 验证预检、源坐标、文件隔离及原件完整性。"""

import asyncio
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import ezdxf
import pytest
from ezdxf.fonts.font_manager import FontManager

from backend.adapters.cad.adapter import LibreDwgAdapter
from backend.adapters.cad.reader import DwgReader, converter
from backend.core.config import ROOT, Settings, get_settings
from backend.domain.cad import Bounds
from backend.services.errors import Conflict, InvalidMaterial, StorageUnavailable
from backend.tests.test_projects import PROJECTS, project_api, requires_db

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def reader():
    """真实解析测试需要本地安装 LibreDWG，普通框架测试可独立运行。"""
    settings = Settings()
    try:
        converter(settings)
    except StorageUnavailable:
        pytest.skip("未安装 LibreDWG")
    return DwgReader(settings)


def test_converter_absent(tmp_path):
    """显式配置错误应提示缺少转换器，不能静默切换到模拟数据。"""
    with pytest.raises(StorageUnavailable, match="not installed"):
        converter(Settings(cad_dwg2dxf_path=tmp_path / "missing"))


@pytest.mark.parametrize("name,unit", [("dining", "mm"), ("unitless", None)])
def test_dwg(reader, name, unit):
    """检查嵌套块镜像和旋转后的几何，缺失单位时禁止自动推断毫米。"""
    path = FIXTURES / f"{name}.dwg"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = reader.read(path, "fixture", digest)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    report = result.report
    assert report.source_sha256 == digest
    assert report.dwg_version == ("AC1032" if name == "dining" else "AC1015") and report.source_unit == unit
    assert report.bounds_source.min == (0, 0) and report.bounds_source.max == (6000, 4200)
    assert report.entity_counts["INSERT"] == 1 and "A-FURN" in report.layers
    assert ("measure" in {b for issue in report.issues for b in issue.blocks}) == (unit is None)
    entities = {e.id: e for e in result.entities}
    assert len(entities) == len(result.entities) == 16
    chair = entities["49/3/1"]
    assert chair.handle == "49" and chair.layer == "A-FURN"
    assert chair.bounds.min == (4300, 2470) and chair.bounds.max == (4780, 2950)
    assert entities["36"].path == "M1200,150 1200,1050"
    assert entities["4C"].text == ("餐厅 01" if name == "dining" else "01 / DINING")


def test_dense_curves_use_control_points(tmp_path):
    """重复圆弧使用贝塞尔控制点，保留曲线及准确边界，避免离散采样耗尽预算。"""
    doc = ezdxf.new()
    block = doc.blocks.new("curves")
    block.add_circle((0, 0), radius=10)
    block.add_arc((0, 0), radius=10, start_angle=0, end_angle=90)
    for index in range(100):
        doc.modelspace().add_blockref("curves", (index * 30, 0))
    path = tmp_path / "curves.dxf"
    doc.saveas(path)
    adapter = LibreDwgAdapter(path, "AC1032", max_entities=200, max_points=1700)
    preview = adapter.render_preview(adapter.extract("sample", None), "Model")
    assert len(preview.entities) == 200
    assert adapter.vertices == 1700
    circle, arc = preview.entities[:2]
    assert circle.path.count("C") == 4 and arc.path.count("C") == 1
    assert circle.bounds.min == pytest.approx((-10, -10))
    assert arc.bounds.min == pytest.approx((0, 0))
    assert arc.bounds.max == pytest.approx((10, 10))
    assert preview.report.bounds_source.max == pytest.approx((2980, 10))


@pytest.mark.parametrize(
    "setting, code", [("cad_max_points", "CAD_POINT_LIMIT"), ("cad_max_entities", "CAD_ENTITY_LIMIT")]
)
def test_worker_reports_specific_limit(reader, setting, code):
    """校验服务端设置能控制独立进程的预算，区分图元和控制点超限。"""
    reader.settings = reader.settings.model_copy(update={setting: 1})
    path = FIXTURES / "dining.dwg"
    with pytest.raises(InvalidMaterial) as error:
        reader.read(path, "sample", hashlib.sha256(path.read_bytes()).hexdigest())
    assert error.value.code == code


def test_extract_visible_geometry(tmp_path):
    """选区相交时保留原坐标并忽略关闭图层，未知对象和外参阻断后续设计。"""
    path = tmp_path / "drawing.dxf"
    doc = ezdxf.new()
    space = doc.modelspace()
    doc.layers.add("hidden").off()
    space.add_line((-8, 3), (12, 3))
    space.add_circle((100, 100), radius=2)
    space.add_line((1, 1), (2, 2), dxfattribs={"layer": "hidden"})
    space.add_xline((0, 0), (1, 0))
    doc.add_xref_def("unavailable.dwg", "EXT")
    doc.saveas(path)
    adapter = LibreDwgAdapter(path, "AC1032")
    document = adapter.extract("sample", Bounds(min=(0, 0), max=(10, 10)))
    assert len(document.entities) == 1
    assert document.entities[0].points == [(-8, 3), (12, 3)]
    assert document.report.dependencies == ["EXT"]
    assert document.report.unsupported_objects == ["XLINE"]
    assert {i.code for i in document.report.issues if "generate" in i.blocks} == {"XREF_UNRESOLVED", "PARTIAL_GEOMETRY"}


def test_worker_isolates_font_cache(tmp_path, monkeypatch):
    """用新进程验证导入 ezdxf 前已隔离字体索引，升级后仍能识别空索引格式。"""
    host_cache = tmp_path / "host-cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(host_cache))
    (tmp_path / "source.dwg").write_bytes(b"AC1032")
    doc = ezdxf.new()
    doc.modelspace().add_text("餐厅")
    doc.saveas(tmp_path / "source.dxf")
    subprocess.run(
        [sys.executable, "-m", "backend.adapters.cad.worker", str(tmp_path), "fixture", "100", "1000"],
        cwd=ROOT,
        check=True,
        timeout=30,
    )
    assert not (host_cache / "ezdxf").exists()
    cache = tmp_path / ".cache" / "ezdxf" / "font_manager_cache.json"
    assert json.loads(cache.read_text(encoding="utf-8")) == json.loads(FontManager().dumps())
    assert json.loads((tmp_path / "preview.json").read_bytes())["entities"][0]["text"] == "餐厅"


def test_worker_limits(tmp_path):
    """超时和超量输出都需终止并回收子进程，避免请求持续占用解析名额。"""
    reader = DwgReader(Settings())
    output = tmp_path / "out"
    for cmd, budget, code in (
        ("import time; time.sleep(5)", 0.1, "CAD_TIMEOUT"),
        ("open('out','w').write('123')", 10, "CAD_LIMIT"),
    ):
        with pytest.raises(InvalidMaterial) as error:
            reader._run([sys.executable, "-c", cmd], tmp_path, output, 2, time.monotonic() + budget)
        assert error.value.code == code


def test_invalid_drawing(reader, tmp_path):
    """同尺寸内容篡改或仅有合法文件头的损坏文件都应明确失败。"""
    path = tmp_path / "fake.dwg"
    path.write_bytes(b"AC1015broken")
    with pytest.raises(Conflict) as changed:
        reader.read(path, "fixture", "0" * 64)
    assert changed.value.code == "CAD_CHANGED"
    with pytest.raises(InvalidMaterial) as invalid:
        reader.read(path, "fixture", hashlib.sha256(path.read_bytes()).hexdigest())
    assert invalid.value.code == "CAD_INVALID"


@requires_db
def test_cad_preview_api(reader, tmp_path, monkeypatch):
    """通过真实鉴权接口上传图纸并预览，验证跨项目和跨账号访问被拒绝。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CAD_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    asyncio.run(check_preview(monkeypatch))


async def check_preview(monkeypatch):
    """通过相同下载接口核对预览前后的原件字节。"""
    async with project_api(monkeypatch) as (owner, other, _, _):
        project = (await owner.post(PROJECTS, json={"name": "图纸"})).json()["data"]["id"]
        second = (await owner.post(PROJECTS, json={"name": "其他"})).json()["data"]["id"]
        base = f"{PROJECTS}/{project}/files"
        content = (FIXTURES / "dining.dwg").read_bytes()
        upload = await owner.post(base, files={"file": ("平面.DWG", content)}, data={"category": "main_dwg"})
        assert upload.status_code == 201
        file_id = upload.json()["data"]["id"]
        url = f"{base}/{file_id}/preview"
        assert (await other.get(url)).status_code == 404
        assert (await owner.get(url.replace(project, second))).status_code == 404
        response = await owner.get(url)
        assert response.status_code == 200, response.text[:300]
        data = response.json()["data"]
        assert data["report"]["source_id"] == file_id and len(data["entities"]) == 16
        assert data["report"]["source_sha256"] == hashlib.sha256(content).hexdigest()
        assert data["entities"][0]["path"].startswith("M0,0")
        assert response.headers["X-Preview-Cache"] == "miss"
        headers = {"If-None-Match": response.headers["ETag"]}
        assert (await other.get(url, headers=headers)).status_code == 404
        again = await owner.get(url, headers=headers)
        assert again.status_code == 304 and not again.content
        assert again.headers["X-Preview-Cache"] == "memory"
        refreshed = await owner.get(url, headers=headers, params={"refresh": True})
        assert refreshed.status_code == 200 and refreshed.headers["X-Preview-Cache"] == "refresh"
        assert refreshed.json()["data"] == data
        system = await owner.get(url, headers=headers, params={"system_fonts_only": True})
        assert system.status_code == 200 and system.headers["ETag"] != response.headers["ETag"]
        original = await owner.get(f"{base}/{file_id}")
        assert original.content == content
        conditional = {"If-None-Match": original.headers["ETag"]}
        assert (await owner.get(f"{base}/{file_id}", headers=conditional)).status_code == 304
        assert (await other.get(f"{base}/{file_id}", headers=conditional)).status_code == 404
        assert (await owner.get(f"{base}/{file_id}?refresh=true", headers=conditional)).content == content
        text = await owner.post(base, files={"file": ("说明.txt", b"note")}, data={"category": "document"})
        assert (await owner.get(f"{base}/{text.json()['data']['id']}/preview")).status_code == 422
