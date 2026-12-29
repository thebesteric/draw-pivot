import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend import cad
from backend.__main__ import main
from backend.cad import Dimension, DrawingPlan, Wall, prepare

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def plan():
    return DrawingPlan.model_validate_json((ROOT.parent / "examples/room.json").read_bytes())


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "原始样图.dwg"
    path.write_bytes(b"AC1032-test")
    return path


def test_oblique_segments():
    wall = Wall(kind="wall", start=(0, 0), end=(300, 400), thickness=200)
    assert wall.points() == [(-80, 60), (220, 460), (380, 340), (80, -60)]
    dim = Dimension(kind="dimension", start=(0, 0), end=(300, 400), offset=-100)
    assert dim.points()[-1] == (230, 140)


@pytest.mark.parametrize("updates", [
    {"kind": "command"}, {"thickness": 0}, {"thickness": float("inf")},
    {"end": [0, 0]}, {"end": [float("nan"), 0]}, {"start": ["100", 0]},
    {"script": "(command)"}, {"kind": "dimension", "offset": 0, "thickness": 2},
])
def test_reject_invalid_operations(updates):
    op = {"kind": "wall", "start": [0, 0], "end": [10, 0], "thickness": 10}
    with pytest.raises(ValidationError):
        DrawingPlan(units="mm", operations=[op | updates])


def test_plan_and_copies(tmp_path, source, plan):
    first = prepare(source, plan, output=tmp_path)
    second = prepare(source, plan, output=tmp_path)
    assert first.parent != second.parent
    assert first.read_bytes() == second.read_bytes() == source.read_bytes()
    assert len(first.name) == 39
    assert not (first.parent / "ready").exists()
    lines = first.with_suffix(".dpp").read_text("ascii").splitlines()
    assert lines[0] == "DP1 6"
    assert [line.split()[0] for line in lines[1:]] == ["W"] * 4 + ["D"] * 2
    assert [len(line.split()) for line in lines[1:]] == [9] * 4 + [7] * 2
    assert lines[-1].endswith("6600.000000 2000.000000")


def test_invalid_input(tmp_path, source, plan):
    source.write_bytes(b"not a dwg")
    with pytest.raises(ValueError):
        prepare(source, plan, output=tmp_path)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize(("system", "options", "queued"), [
    ("Windows", [], True),
    ("Darwin", [], False),
    ("Windows", ["--autolisp"], False),
    ("Windows", ["--output", "jobs"], False),
    ("Windows", ["--submit"], True),
    ("Linux", ["--autolisp"], False),
])
def test_cli_platform(tmp_path, monkeypatch, source, capsys, system, options, queued):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cad.platform, "system", lambda: system)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [
        "backend", str(source), str(ROOT.parent / "examples/room.json"), *options
    ])
    main()
    message = capsys.readouterr().out
    [drawing] = tmp_path.rglob("dp-*.dwg")
    assert drawing.parent.parent == (tmp_path / "DrawPivot/jobs" if queued else tmp_path / "jobs")
    assert drawing.with_suffix(".dpp").is_file()
    assert (drawing.parent / "ready").exists() == queued
    assert ("DPSTART" if queued else "DPDRAW") in message


@pytest.mark.parametrize(("system", "submit"), [
    ("Linux", None), ("Darwin", True), ("Windows", None),
])
def test_no_job_on_unavailable_route(tmp_path, monkeypatch, source, plan, system, submit):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cad.platform, "system", lambda: system)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(ValueError):
        prepare(source, plan, submit=submit)
    assert list(tmp_path.iterdir()) == [source]


def test_lisp_portability():
    # Static sanity check only. Host-dependent commands require an AutoCAD session.
    code = (ROOT / "plugins/autolisp/DrawPivot.lsp").read_text("ascii").lower()
    assert "(defun c:dpdraw " in code
    assert not any(op in code for op in ("(eval ", "(load ", "(vl-", "(vla-", "(vlax-"))
    depth = 0
    for line in code.splitlines():
        if line.startswith("(defun "):
            assert depth == 0
        depth += line.count("(") - line.count(")")
        assert depth >= 0
    assert depth == 0


@pytest.mark.skipif(not shutil.which("dotnet"), reason="requires .NET 8 SDK")
def test_dotnet_queue(tmp_path, monkeypatch, source, plan):
    monkeypatch.setattr(cad, "queue_directory", lambda: tmp_path)
    good, bad, existing = [prepare(source, plan, submit=True) for _ in range(3)]
    bad.with_suffix(".dpp").write_text("DP1 1\nX 0 0\n")
    (existing.parent / "result.dwg").write_text("keep")
    subprocess.run(["dotnet", "run", "--project", str(ROOT / "tests/queue"),
                    "--", str(tmp_path)], check=True, timeout=120)
    for job in (good, bad, existing):
        status = json.loads((job.parent / "status.json").read_bytes())
        assert status["ok"] == (job == good)
        assert not (job.parent / "running").exists()
        assert not (job.parent / "ready").exists()
    assert (good.parent / "result.dwg").read_text() == "queue-test"
    assert not (bad.parent / "result.dwg").exists()
    assert (existing.parent / "result.dwg").read_text() == "keep"
