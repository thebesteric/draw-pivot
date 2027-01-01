"""用已知尺寸和隔离项目验证房间识别、校正及确认版本。"""

import asyncio
import hashlib
from itertools import pairwise
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.schema import CreateSchema
from uuid_utils.compat import uuid7

from backend.core.config import get_settings
from backend.domain.cad import Bounds
from backend.domain.room import Calibration, Opening, RoomScope, RoomShape, Wall
from backend.domain.room_recognition import Evidence, RoomError, Symbol, analyze
from backend.storage.database import create_engine
from backend.storage.schema import ProjectMember, User
from backend.storage.sync import sync_room_scopes
from backend.tests.test_cad import FIXTURES
from backend.tests.test_projects import PROJECTS, project_api, requires_db


def sample():
    """5 米乘 4 米矩形，底边有 900 毫米缺口。"""
    scope = RoomScope(sha256="a" * 64, unit="mm", selection=Bounds(min=(-10, -10), max=(5010, 4010)))
    points = [(1900, 0), (5000, 0), (5000, 4000), (0, 4000), (0, 0), (1000, 0)]
    walls = [Wall(start=a, end=b, source=f"A/{i}") for i, (a, b) in enumerate(pairwise(points))]
    return scope, Evidence(walls=walls, labels=[("书房", (2000, 3000), "T")])


def test_room_gaps_and_calibration():
    """无证据不补线，未定单位不计算面积，标定后核对正逆变换及门窗证据。"""
    scope, evidence = sample()
    result = analyze(scope, evidence)
    assert result.area_mm2 is None and "OPEN_BOUNDARY" in result.notices
    evidence.symbols = [
        Symbol("door", Bounds(min=(1000, 0), max=(1900, 900)), "D/1"),
        Symbol("window", Bounds(min=(2000, 3950), max=(3500, 4050)), "W/1"),
    ]
    scope.unit = None
    result = analyze(scope, evidence)
    assert result.area_mm2 is None and "UNKNOWN_UNIT" in result.notices
    assert result.name_source == "T" and sorted(result.opening_sources) == [["D/1"], ["W/1"]]
    with pytest.raises(RoomError, match="ROOM_UNIT"):
        analyze(scope, evidence, result.shape)
    scope.unit = "custom"
    scope.calibration = Calibration(entity_id="A/0", length_mm=6200)
    with pytest.raises(RoomError, match="ROOM_CALIBRATION"):
        analyze(scope, evidence)
    evidence.reference_length = 3100
    calibrated = analyze(scope, evidence)
    assert calibrated.to_mm == (2, 20, 20) and calibrated.to_source == (0.5, -10, -10)
    assert calibrated.area_mm2 == pytest.approx(80000000)


def test_invalid_corrections():
    """自交、越界、重复顶点及相交洞口均不可确认。"""
    scope, evidence = sample()
    for boundary in [[(0, 0), (4, 4), (4, 0), (0, 4)], [(0, 0), (6000, 0), (0, 20)], [(0, 0), (2, 1), (2, 1)]]:
        with pytest.raises(RoomError, match="ROOM_BOUNDARY"):
            analyze(scope, evidence, RoomShape(name="书房", boundary=boundary))
    door = Opening(kind="door", edge=0, start=0.1, end=0.5)
    with pytest.raises(RoomError, match="ROOM_OPENING"):
        analyze(scope, evidence, RoomShape(name="书房", boundary=[(0, 0), (5000, 0), (0, 4000)], openings=[door, door]))


@requires_db
def test_room_api(tmp_path, monkeypatch):
    """使用真实图纸和隔离数据库核对主图、账号与并发版本。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CAD_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    asyncio.run(check_room(monkeypatch))


async def check_room(monkeypatch):
    """从未确认的候选到跨账号恢复，换图后旧请求必须失效。"""
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        pid = (await owner.post(PROJECTS, json={"name": "识别餐厅"})).json()["data"]["id"]
        base = f"{PROJECTS}/{pid}/files"
        content = (FIXTURES / "dining.dwg").read_bytes()

        async def upload():
            """每次上传产生独立的主图版本。"""
            result = await owner.post(base, files={"file": ("餐厅.dwg", content)}, data={"category": "main_dwg"})
            return base + "/" + result.json()["data"]["id"] + "/rooms"

        url = await upload()
        assert (await other.get(url)).status_code == 404
        scope = {"sha256": hashlib.sha256(content).hexdigest(), "unit": "mm", "selection": {"min": [0, 0], "max": [6000, 4200]}}
        # 点选走相同的权限、主图和摘要检查，搜索范围不能由客户端控制。
        point_url = url + "/recognize-point"
        point = {"sha256": scope["sha256"], "unit": "mm", "point": [2200, 1700]}
        assert (await other.post(point_url, json=point)).status_code == 404
        assert (await owner.post(point_url, json={**point, "sha256": "a" * 64})).status_code == 409
        assert (await owner.post(point_url, json={**point, "selection": scope["selection"]})).status_code == 422
        response = await owner.post(point_url, json=point)
        assert response.status_code == 200, response.text[:300]
        candidate = response.json()["data"]
        assert candidate["scope"]["seed"] == point["point"] and candidate["area_mm2"] == pytest.approx(22230000)
        assert candidate["opening_sources"] == [["37"]] and candidate["name_source"] == "4C"
        assert (await owner.post(point_url, json=point)).json()["data"] == candidate
        assert not (await owner.get(url)).json()["data"]["rooms"]
        result = await owner.post(url + "/recognize", json=scope)
        assert result.status_code == 200, result.text[:300]
        data = result.json()["data"]
        assert data["area_mm2"] == pytest.approx(22230000)
        assert data["shape"]["name"] == "餐厅 01" and data["name_source"] == "4C"
        (door,) = data["shape"]["openings"]
        assert door["kind"] == "door" and (door["end"] - door["start"]) * 5700 == pytest.approx(900)
        assert data["opening_sources"] == [["37"]]
        assert not (await owner.get(url)).json()["data"]["rooms"]
        body = {"scope": scope, "shape": data["shape"], "expected_version": 0}
        body["shape"]["name"] = "餐厅校正"
        body["shape"]["boundary"][0][0] += 100
        async with sessions() as db:
            uid = await db.scalar(select(User.id).where(User.username == "other"))
            db.add(ProjectMember(project_id=UUID(pid), user_id=uid, role="viewer"))
            await db.commit()
        assert (await other.post(url, json=body)).status_code == 403
        assert (await owner.post(url, json={**body, "scope": {**scope, "sha256": "a" * 64}})).status_code == 409
        response = await owner.post(url, json=body)
        assert response.status_code == 200, response.text[:200]
        saved = response.json()["data"]["saved"]
        address = url + "/" + saved["id"]
        assert (await other.get(address)).json()["data"] == saved
        assert saved["version"] == 1 and saved["result"]["shape"]["name"] == "餐厅校正"
        assert saved["result"]["area_mm2"] == pytest.approx(22035000)
        assert saved["result"]["name_source"] is None
        group = (await owner.get(url)).json()["data"]["groups"][0]
        assert group["basis"]["to_mm"][0] == 1
        edit = {**body, "expected_version": 1, "group_id": group["id"], "group_version": group["version"]}
        responses = await asyncio.gather(owner.put(address, json=edit), owner.put(address, json=edit))
        assert sorted(r.status_code for r in responses) == [200, 409]

        # 重叠待确认时不落库。即使重名也需要独立编号，旧确认不能覆盖新版本。
        second = {**edit, "expected_version": 0}
        # 与右墙共边允许保存，跨过墙线 50 mm 后只提示实际相交部分。
        adjacent = {"name": "相邻区域", "boundary": [[5850, 150], [5850, 4050], [6000, 4050], [6000, 150]], "openings": []}
        neighbor = (await owner.post(url, json={**second, "shape": adjacent})).json()["data"]["saved"]
        assert neighbor and neighbor["result"]["area_mm2"] == pytest.approx(585000)
        adjacent["boundary"][0][0] = adjacent["boundary"][1][0] = 5800
        neighbor_url = url + "/" + neighbor["id"]
        partial = (await owner.put(neighbor_url, json={**edit, "shape": adjacent})).json()["data"]
        assert not partial["saved"] and partial["overlaps"][0]["area_mm2"] == pytest.approx(195000)
        assert (await owner.delete(neighbor_url, params={"expected_version": 1})).status_code == 200
        scaled = {**scope, "unit": "custom", "calibration": {"entity_id": "36", "length_mm": 1800}}
        mismatch = await owner.post(url, json={**second, "scope": scaled})
        assert mismatch.status_code == 409 and mismatch.json()["data"]["code"] == "SCOPE_SCALE"
        result = (await owner.post(url, json=second)).json()["data"]
        assert not result["saved"] and result["overlaps"][0]["area_mm2"] == pytest.approx(22035000)
        assert len((await owner.get(url)).json()["data"]["rooms"]) == 1
        second["acknowledged"] = {saved["id"]: 1}
        assert not (await owner.post(url, json=second)).json()["data"]["saved"]
        second["acknowledged"] = {saved["id"]: 2}
        duplicate = (await owner.post(url, json=second)).json()["data"]["saved"]
        assert duplicate["id"] != saved["id"]
        other_room = url + "/" + duplicate["id"]
        assert (await other.delete(other_room, params={"expected_version": 1})).status_code == 403
        assert (await owner.delete(other_room, params={"expected_version": 2})).status_code == 409
        assert (await owner.delete(other_room, params={"expected_version": 1})).status_code == 200
        assert (await owner.get(other_room)).status_code == 404
        assert (await owner.get(address)).json()["data"]["version"] == 2

        groups = url.removesuffix("rooms") + "room-scopes"
        labels = {"floor": "10层", "zone": "东区", "scheme": "方案 B"}
        created = (await owner.post(groups, json=labels)).json()["data"]
        assert (await owner.post(groups, json=labels)).status_code == 409
        group_url = groups + "/" + created["id"]
        assert (await owner.put(group_url, json={**labels, "zone": "西区", "expected_version": 1})).status_code == 200
        second = {**body, "group_id": created["id"], "group_version": 2}
        another = (await owner.post(url, json=second)).json()["data"]["saved"]
        assert another and len((await other.get(url)).json()["data"]["rooms"]) == 2
        assert (await owner.delete(group_url, params={"expected_version": 2})).status_code == 409
        assert (await owner.delete(url + "/" + another["id"], params={"expected_version": 1})).status_code == 200
        assert (await owner.delete(group_url, params={"expected_version": 2})).status_code == 200
        latest = await upload()
        assert (await owner.post(point_url, json=point)).status_code == 409
        assert not (await owner.get(latest)).json()["data"]["rooms"]
        stale_group = await owner.post(latest, json={**second, "group_id": group["id"], "group_version": group["version"]})
        assert stale_group.status_code == 404 and stale_group.json()["data"]["code"] == "SCOPE_NOT_FOUND"
        assert not (await owner.get(url)).json()["data"]["current"]
        assert (await owner.get(latest + "/" + saved["id"])).status_code == 404
        assert (await owner.put(address, json=edit)).status_code == 409
        assert (await owner.get(url.removesuffix("/rooms"))).content == content
        # 换图后的标定必须从当前文件重新查找直线，不能沿用客户端的旧换算结果。
        calibrated = {**scope, "unit": "custom", "calibration": {"entity_id": "36", "length_mm": 1800}}
        confirmed = await owner.post(latest, json={**body, "scope": calibrated})
        assert confirmed.status_code == 200
        latest_room = latest + "/" + confirmed.json()["data"]["saved"]["id"]
        restored = (await other.get(latest_room)).json()["data"]["result"]
        assert restored["scope"]["calibration"] == calibrated["calibration"]
        assert restored["to_mm"][0] == 2 and restored["to_source"][0] == 0.5
        assert restored["area_mm2"] == 88140000
        completed = await owner.patch(f"{PROJECTS}/{pid}", json={"expected_version": 1, "is_completed": True})
        assert completed.status_code == 200
        blocked = await owner.post(latest, json={**body, "expected_version": 1})
        assert blocked.status_code == 409 and blocked.json()["data"]["code"] == "PROJECT_COMPLETED"


@requires_db
def test_room_upgrade():
    """在独立事务中验证旧表升级幂等且不覆盖房间快照。"""
    asyncio.run(check_upgrade())


async def check_upgrade():
    """临时模式中的旧单房间表带有真实唯一约束，整个测试结束时回滚。"""
    engine = create_engine(get_settings())
    schema = "old_rooms_" + uuid4().hex
    try:
        async with engine.connect() as conn:
            await conn.execute(CreateSchema(schema))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE b_projects (id uuid primary key)"))
            await conn.execute(text("CREATE TABLE b_project_files (project_id uuid, id uuid, primary key (project_id,id))"))
            await conn.execute(
                text("""
                CREATE TABLE b_project_rooms (
                    id uuid primary key, project_id uuid, file_id uuid, version integer, snapshot jsonb,
                    created_by varchar(64), updated_by varchar(64), created_at timestamptz, updated_at timestamptz,
                    UNIQUE(project_id, file_id))
            """)
            )
            pid, fid, rid = uuid7(), uuid7(), uuid7()
            await conn.execute(text("INSERT INTO b_projects VALUES (:p)"), {"p": pid})
            await conn.execute(text("INSERT INTO b_project_files VALUES (:p,:f)"), {"p": pid, "f": fid})
            await conn.execute(
                text("""
                INSERT INTO b_project_rooms (id, project_id, file_id, version, snapshot, updated_by)
                VALUES (:r,:p,:f,7,cast(:snapshot as jsonb),'owner')
            """),
                {"p": pid, "f": fid, "r": rid, "snapshot": '{"scope":{"unit":"mm"},"to_mm":[1,0,0],"to_source":[1,0,0]}'},
            )
            before = await conn.scalar(text("SELECT snapshot FROM b_project_rooms"))
            await conn.run_sync(sync_room_scopes)
            await conn.run_sync(sync_room_scopes)
            row = (
                await conn.execute(
                    text("""
                SELECT r.id, r.version, r.updated_by, r.snapshot, g.basis, g.id AS group_id
                FROM b_project_rooms r JOIN b_drawing_scopes g ON r.scope_id=g.id
            """)
                )
            ).one()
            assert row.id == rid and row.version == 7 and row.snapshot == before and row.updated_by == "owner"
            assert row.basis["unit"] == "mm" and row.group_id.version == 7
            assert not await conn.run_sync(lambda c: inspect(c).get_unique_constraints("b_project_rooms"))
    finally:
        await engine.dispose()


@requires_db
def test_room_exclusion_api(tmp_path, monkeypatch):
    """在隔离项目中验证点选、框选、确认保存与撤销的图元隔离。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CAD_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    asyncio.run(check_room_exclusions(monkeypatch))


async def check_room_exclusions(monkeypatch):
    """使用米制内环和真实接口校验来源、权限、快照与并发版本。"""
    async with project_api(monkeypatch) as (owner, other, _, _):
        pid = (await owner.post(PROJECTS, json={"name": "排除图元"})).json()["data"]["id"]
        base = f"{PROJECTS}/{pid}/files"
        content = (FIXTURES / "room_metric.dwg").read_bytes()
        uploaded = await owner.post(base, files={"file": ("room_metric.dwg", content)}, data={"category": "main_dwg"})
        url = base + "/" + uploaded.json()["data"]["id"] + "/rooms"
        point = {"sha256": hashlib.sha256(content).hexdigest(), "point": [415, 20], "unit": "m"}
        endpoint = url + "/recognize-point"
        raw = (await owner.post(endpoint, json=point)).json()["data"]
        assert raw["issues"][0]["sources"] == ["3C"] and raw["area_mm2"] is None
        excluded = {**point, "excluded_sources": ["3C"]}
        assert (await other.post(endpoint, json=excluded)).status_code == 404
        assert (await owner.post(endpoint, json={**excluded, "sha256": "b" * 64})).status_code == 409
        invalid = await owner.post(endpoint, json={**point, "excluded_sources": ["bad"]})
        assert invalid.json()["data"]["code"] == "ROOM_EXCLUSION"
        assert (await owner.post(endpoint, json={**point, "excluded_sources": ["3C", "3C"]})).status_code == 422
        candidate = (await owner.post(endpoint, json=excluded)).json()["data"]
        assert candidate["area_mm2"] == pytest.approx(24_000_000)
        assert len(candidate["excluded_walls"]) == 4
        assert all(w["source"] == "3B" for w in candidate["walls"])
        scope = {**candidate["scope"], "seed": None}
        frame = (await owner.post(url + "/recognize", json=scope)).json()["data"]
        assert frame["area_mm2"] == candidate["area_mm2"]
        assert not (await owner.get(url)).json()["data"]["rooms"]
        body = {"expected_version": 0, "scope": candidate["scope"], "shape": {**candidate["shape"], "name": "排除内环"}}
        forged = await owner.post(url, json={**body, "scope": {**scope, "excluded_sources": ["fake"]}})
        assert forged.json()["data"]["code"] == "ROOM_EXCLUSION"
        saved = (await owner.post(url, json=body)).json()["data"]["saved"]
        address = url + "/" + saved["id"]
        restored = (await owner.get(address)).json()["data"]
        assert restored["result"]["scope"]["excluded_sources"] == ["3C"]
        assert restored["result"]["excluded_walls"] == candidate["excluded_walls"]
        # 批量识别不能把内环排除推广给其他房间，也不再把已校正的点报成冲突。
        batch_input = {"sha256": point["sha256"], "unit": "m", "group_id": saved["group_id"]}
        batch = (await owner.post(url + "/recognize-batch", json=batch_input)).json()["data"]
        assert batch["existing_count"] == 1
        assert sorted(item["name"] for item in batch["items"]) == ["书房", "起居室"]
        # 同一文件重新点选时不沿用其他房间的排除状态，缓存也不能被校正污染。
        assert (await owner.post(endpoint, json=point)).json()["data"] == raw
        assert (await owner.put(address, json=body)).status_code == 409
        assert (await owner.get(address)).json()["data"] == restored


@requires_db
def test_room_batch_api(tmp_path, monkeypatch):
    """在隔离数据库中验证批量扫描不改变房间及分组。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CAD_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    asyncio.run(check_room_batch(monkeypatch))


async def check_room_batch(monkeypatch):
    """覆盖权限、原件版本、区域过滤、跨方案与确认后的轮廓去重。"""
    async with project_api(monkeypatch) as (owner, other, _, _):
        pid = (await owner.post(PROJECTS, json={"name": "批量扫描"})).json()["data"]["id"]
        base = f"{PROJECTS}/{pid}/files"
        content = (FIXTURES / "room_partition.dwg").read_bytes()
        uploaded = await owner.post(base, files={"file": ("room_partition.dwg", content)}, data={"category": "main_dwg"})
        url = base + "/" + uploaded.json()["data"]["id"] + "/rooms"
        endpoint = url + "/recognize-batch"
        data = {"sha256": hashlib.sha256(content).hexdigest(), "unit": "mm"}
        assert (await other.post(endpoint, json=data)).status_code == 404
        assert (await owner.post(endpoint, json={**data, "sha256": "c" * 64})).status_code == 409
        assert (await owner.post(endpoint, json={**data, "excluded_sources": ["3C"]})).status_code == 422
        initial = (await owner.get(url)).json()["data"]
        plans = url + "/detect-plans"
        assert (await other.post(plans, json=data)).status_code == 404
        assert (await owner.post(plans, json={**data, "sha256": "a" * 64})).status_code == 409
        assert (await owner.post(plans, json={**data, "group_id": None})).status_code == 422
        assert (await owner.post(plans, json={**data, "unit": None})).json()["data"]["code"] == "ROOM_UNIT"
        regions = (await owner.post(plans, json=data)).json()["data"]
        left, right = regions["regions"]
        assert not regions["limited"] and left["bounds"]["max"][0] < right["bounds"]["min"][0]
        assert left["label_count"] == 2 and right["label_count"] == 0
        # 已有分组与否不影响物理分区。按建议范围检索时不能带入相邻平面的疑点。
        partition = (await owner.post(endpoint, json={**data, "selection": left["bounds"]})).json()["data"]
        assert sorted(i["name"] for i in partition["items"]) == ["会议室", "办公室"]
        batch = (await owner.post(endpoint, json=data)).json()["data"]
        assert sorted(i["area_mm2"] for i in batch["items"] if not i["reason"]) == [16_000_000, 20_000_000]
        assert [i["reason"] for i in batch["items"] if i["reason"]] == ["POINT_SEARCH_LIMIT"]
        assert not batch["truncated"] and not initial["groups"] and (await owner.get(url)).json()["data"] == initial
        selected = {**data, "selection": {"min": [0, 0], "max": [5100, 4100]}}
        items = (await owner.post(endpoint, json=selected)).json()["data"]["items"]
        assert len(items) == 1 and items[0]["name"] == "会议室"
        single = (await owner.post(url + "/recognize-point", json={**data, "point": items[0]["seed"]})).json()["data"]
        assert single["shape"] == items[0]["shape"]
        body = {"expected_version": 0, "scope": single["scope"], "shape": single["shape"]}
        saved = (await owner.post(url, json=body)).json()["data"]["saved"]
        group_id = saved["group_id"]
        assert (await owner.post(plans, json=data)).json()["data"] == regions
        assert (await owner.post(endpoint, json=data)).status_code == 404
        mismatch = await owner.post(endpoint, json={**data, "unit": "m", "group_id": group_id})
        assert mismatch.status_code == 409 and mismatch.json()["data"]["code"] == "SCOPE_SCALE"
        restricted = (await owner.post(endpoint, json={**data, "group_id": group_id})).json()["data"]
        assert restricted["existing_count"] == 1
        assert [i["name"] for i in restricted["items"] if not i["reason"]] == ["办公室"]
        groups = url.removesuffix("rooms") + "room-scopes"
        for floor, scheme, count in [("未指定楼层", "方案 A", 1), ("未指定楼层", "方案 B", 0), ("二楼", "方案 A", 0)]:
            group = (await owner.post(groups, json={"floor": floor, "scheme": scheme, "zone": "北区"})).json()["data"]
            result = (await owner.post(endpoint, json={**selected, "group_id": group["id"]})).json()["data"]
            assert result["existing_count"] == count and len(result["items"]) == 1 - count
        assert (await owner.get(url + "/" + saved["id"])).json()["data"] == saved
        # 对同一分区并发确认，只能有一个人成功。同一张图内的其他区域和分组保持原状。
        review_url = url + "/plan-review"
        review = {**data, "key": left["key"], "title": "修正名称", "expected_version": 0}
        before = (await owner.get(url)).json()["data"]
        assert (await other.put(review_url, json=review)).status_code == 404
        assert (await owner.put(review_url, json={**review, "title": " "})).status_code == 422
        assert (await owner.put(review_url, json={**review, "key": "c" * 64})).status_code == 409
        changes = await asyncio.gather(owner.put(review_url, json=review), owner.put(review_url, json=review))
        assert sorted(c.status_code for c in changes) == [200, 409]
        current = (await owner.post(plans, json=data)).json()["data"]["regions"]
        assert current[0]["version"] == 1 and current[0]["confirmed_title"] == "修正名称"
        assert current[0]["title"] is None and current[1] == right
        undo = await owner.put(review_url, json={**review, "expected_version": 1, "title": None})
        assert undo.json()["data"]["confirmed_title"] is None and undo.json()["data"]["version"] == 2
        assert (await owner.get(url)).json()["data"] == before
        await owner.post(base, files={"file": ("next.dwg", content)}, data={"category": "main_dwg"})
        assert (await owner.post(endpoint, json={**data, "group_id": group_id})).status_code == 409
        assert (await owner.post(plans, json=data)).status_code == 409
        assert (await owner.put(review_url, json={**review, "expected_version": 2})).status_code == 409
