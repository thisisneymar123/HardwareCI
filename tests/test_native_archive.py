"""Folder materialization contracts only. These fixtures are not DRC results."""

import hashlib
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from hardwareci import cli, inputs, native_archive, pcb, pcb_references
from hardwareci.errors import HardwareCIError


def row(tag, body=None, **header):
    return (
        json.dumps({"type": tag, **header})
        + "||"
        + ("" if body is None else json.dumps(body))
    )


def doc(kind, uid, **meta):
    record = row("DOCHEAD", {"docType": kind, "uuid": uid, "version": "v1"})
    if meta:
        record += "|\n" + row("META", meta)
    return record


def package(tmp_path, *records, cbb=0):
    source = tmp_path / "board.epro2"
    with ZipFile(source, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("project2.json", json.dumps({"title": "测试", "cbb_project": cbb}))
        z.writestr("design.epru", "|\n".join(records).encode("utf-8-sig"))
        z.writestr("IMAGE/preview.webp", b"not design data")
    return source


def test_design_profile_libraries_and_coordinates(tmp_path):
    layout = "|\n".join(
        [
            doc("PCB", "pcb1", title="PCB1", board="board"),
            row("COMPONENT", {"y": -12, "attrs": {"Device": "d1"}}),
            row("LINE", {"startY": 7, "endY": 8, "width": 6}, firstTicket=42),
            row("ATTR", {"key": "Remark", "value": "pipe||in string"}),
            row("LINE", id="removed"),
        ]
    )
    source = package(
        tmp_path,
        doc("BOARD", "board", title="demo"),
        doc("CONFIG", "config"),
        doc("SCH", "sch", title="CPU/IO", board="board"),
        doc("SCH_PAGE", "page", schematic="sch", title="Keys/RGB"),
        row("ATTR", {"key": "Device", "value": "d1", "y": -7}),
        row("LINE", {"startY": 1, "endY": -5, "yAxisDirection": "up"}),
        row("POLY", {"points": [{"x": 8, "y": -4}]}),
        row("BEZIER", {"controls": [12, -5, 4, 7]}),
        row("BUS", {"busEntry": [{"pointY": 14}]}),
        row("RECT", {"dotY1": 15, "dotY2": -8, "text": {"y": 6}}),
        doc("PANEL", "panel1", title="Panel"),
        doc("DEVICE", "d1", attributes={"Symbol": "s1", "Footprint": "f1"}),
        doc("FOOTPRINT", "f1"),
        row("PAD", {"y": 9}),
        doc("SYMBOL", "s1"),
        row("PIN", {"y": 8}),
        row("OBJ", {"content": "blob:asset", "startY": 62}),
        doc("SYMBOL", "unused"),
        doc("BLOB", "resources"),
        row("BLOB", {"content": "image"}, id="asset"),
        doc("FONT", "font"),
        row("FONT", {"path": []}, id="text"),
        doc("PCB", "empty", title="PCB2"),
        row("LINE", id="removed"),
        layout,
    )
    digest = inputs.input_hash(source)
    out = tmp_path / "import"
    project, boards = inputs.inspect(source, out, None)
    assert boards == [{"uuid": "pcb1", "name": "PCB1", "board": "board"}]
    assert project.is_relative_to(out / "local-import")
    profile = json.loads(project.read_text("utf8"))["profile"]
    assert profile["sheets"]["page"]["title"] == "Keys/RGB"
    assert profile["sheets"]["page"]["schematic_uuid"] == "sch"
    assert profile["schematics"]["sch"]["board"] == "board"
    assert set(profile["pcbs"]) == {"pcb1", "empty"}
    assert (project.parent / "panel/Panel.epan2").is_file()
    assert not list(out.rglob("*.webp"))
    board = project.parent / "pcb/PCB1.epcb2"
    raw = board.read_bytes()
    assert raw.endswith(layout.encode())
    assert b"unused" not in raw and b'"docType": "FONT"' in raw
    page = project.parent / "sch/CPUIO/KeysRGB.esch2"
    values = {}
    for line in page.read_text("utf8").split("|\n"):
        h, body = line.split("||", 1)
        values[json.loads(h)["type"]] = json.loads(body)
    assert values["PIN"]["y"] == -8 and values["PAD"]["y"] == 9
    assert values["OBJ"]["startY"] == -62 and values["ATTR"]["y"] == 7
    assert values["ATTR"]["yAxisDirection"] == "up"
    assert values["LINE"]["startY"] == 1 and values["LINE"]["endY"] == -5
    assert values["POLY"]["points"] == [{"x": 8, "y": 4}]
    assert values["BEZIER"]["controls"] == [12, 5, 4, -7]
    assert values["BUS"]["busEntry"] == [{"pointY": -14}]
    assert values["RECT"]["dotY2"] == 8 and values["RECT"]["text"]["y"] == -6
    receipt = json.loads((out / "import.json").read_text("utf8"))
    assert receipt["archive_sha256"] == digest == inputs.input_hash(source)
    assert receipt["project_sha256"] == pcb.design_hash(project)
    assert (
        receipt["files"]["pcb/pcb1.epcb2"]["sha256"] == hashlib.sha256(raw).hexdigest()
    )
    assert receipt["files"]["pcb/pcb1.epcb2"]["records"]["LINE"] == 1
    with pytest.raises(HardwareCIError, match="未覆盖"):
        native_archive.unpack(source, out)
    assert board.read_bytes() == raw


@pytest.mark.parametrize(
    "bad",
    [
        doc("PCB", "x", title="../outside"),
        doc("PCB", "x", title="fail/../outside"),
        doc("PCB", "x", title="C:/outside"),
        doc("PCB", "x", title="aux"),
        doc("PCB", "invalid/uuid", title="other"),
        doc("PCB", "x", title="TEST/1"),  # case-insensitive path collision
        doc("PCB", "main", title="Duplicate"),
        doc("SCH_PAGE", "missing", title="orphan", schematic="missing"),
        doc("SCH", "orphan", title="SCH", board="missing"),
        doc("PCB", "missing-title"),
        doc("UNKNOWN", "other"),
        row("DELETE_DOC", {"isDelete": True}),
        row("ATTR", {"key": "Footprint", "value": "unknown"}),
        row("OBJ", {"path": "blob:missing"}),
        row("META", {"title": "changed"}),
        row("LINE", {"endY": float("nan")}),
        "malformed",
    ],
)
def test_no_partial_tree_for_incomplete_or_unsafe_data(tmp_path, bad):
    source = package(tmp_path, doc("PCB", "main", title="test1"), row("LINE", {}), bad)
    out = tmp_path / "out"
    with pytest.raises(HardwareCIError):
        inputs.inspect(source, out, None)
    assert not list(tmp_path.rglob("*.epcb2"))
    assert not (out / "local-import").exists() and not (out / "import.json").exists()


def test_only_tombstones_or_libraries_do_not_make_a_board(tmp_path):
    source = package(
        tmp_path,
        doc("FOOTPRINT", "f"),
        row("LINE", {"width": 6}),
        doc("PCB", "pcb", title="Empty"),
        row("COMPONENT", id="gone"),
    )
    with pytest.raises(HardwareCIError, match="未找到有器件或布线"):
        inputs.inspect(source, tmp_path / "out", None)


def test_changed_input_and_expansion_limit_do_not_publish(tmp_path, monkeypatch):
    source = package(tmp_path, doc("PCB", "main", title="PCB1"), row("LINE", {}))
    out = tmp_path / "out"
    with monkeypatch.context() as mp:
        mp.setattr(native_archive, "MAX_INPUT", 8)
        with pytest.raises(HardwareCIError, match="大小"):
            inputs.inspect(source, out, None)
    assert not (out / "local-import").exists()
    hashes = iter([inputs.input_hash(source), "bad"])
    monkeypatch.setattr(native_archive, "input_hash", lambda _: next(hashes))
    with pytest.raises(HardwareCIError, match="发生变化"):
        inputs.inspect(source, out, None)
    assert not list(out.iterdir())


def test_crc_checked_even_for_non_design_members(tmp_path):
    source = package(tmp_path, doc("PCB", "main", title="PCB1"), row("LINE", {}))
    with ZipFile(source, "a") as z:
        z.writestr("IMAGE/extra", "tamper me")
    source.write_bytes(source.read_bytes().replace(b"tamper me", b"tamper Me"))
    with pytest.raises(HardwareCIError, match="CRC"):
        inputs.inspect(source, tmp_path / "out", None)
    assert not list(tmp_path.rglob("*.eprj3"))


def test_cli_selects_only_explicit_or_unique_populated_board(
    tmp_path, monkeypatch, capsys
):
    src = tmp_path / "src"
    src.mkdir()
    main = [doc("PCB", "main", title="First"), row("LINE", {"width": 5})]
    source = package(
        src, *main, doc("PCB", "other", title="Second"), row("COMPONENT", {})
    )
    calls = []

    def invoked(adapter, project, out, selected, *, view):
        assert project.suffix == ".eprj3" and project.is_relative_to(
            out.parent / "local-import"
        )
        assert selected in {b["uuid"] for b in inputs.folder_boards(project)}
        calls.append(selected)
        raise HardwareCIError("test stops before native inspection")

    monkeypatch.setattr(cli, "_adapter", lambda args: object())
    monkeypatch.setattr(pcb, "audit", invoked)
    args = ["pcb-drc", "--project", str(source), "--out"]
    assert cli.main([*args, str(tmp_path / "multi")]) == 2
    err = capsys.readouterr().err
    assert "--pcb" in err and "main" in err and "other" in err and not calls
    assert cli.main([*args, str(tmp_path / "pick"), "--pcb", "other"]) == 2
    assert calls == ["other"]
    package(src, *main, doc("PCB", "empty", title="Empty"))
    assert cli.main([*args, str(tmp_path / "bad"), "--pcb", "empty"]) == 2
    assert calls == ["other"]
    assert cli.main([*args, str(tmp_path / "auto")]) == 2
    assert calls == ["other", "main"]
    assert cli.main([*args, str(tmp_path / "conflict.epro2")]) == 2
    assert not (tmp_path / "conflict.epro2").exists()


@pytest.mark.parametrize("missing", [False, True])
def test_online_reference_never_falls_back_to_cloud(tmp_path, monkeypatch, missing):
    class Client:
        def _json(self, command):
            assert command == ["mode", "query"]
            return {"value": {"mode": "ONLINE"}}

    last = (
        row("ATTR", {"key": "Device", "value": "missing"})
        if missing
        else row("LINE", {})
    )
    archive = package(tmp_path, doc("PCB", "main", title="First"), last)
    files = {
        "README.md": b"fixture",
        "LICENSE": b"fixture",
        "board.epro2": archive.read_bytes(),
    }
    spec = {
        "source": "board.epro2",
        "repository": "test/fixture",
        "revision": "example",
        "license_sha256": hashlib.sha256(files["LICENSE"]).hexdigest(),
        "readme_sha256": hashlib.sha256(files["README.md"]).hexdigest(),
        "sha256": inputs.input_hash(archive),
    }
    monkeypatch.setitem(pcb_references.REFERENCES, "fixture", spec)
    monkeypatch.setattr(
        pcb_references.urllib.request,
        "urlopen",
        lambda url, timeout: io.BytesIO(files[url.split("/")[-1]]),
    )
    if missing:
        with pytest.raises(HardwareCIError, match="DEVICE"):
            pcb_references.prepare(Client(), "fixture", tmp_path / "result")
        assert not (tmp_path / "result/local-import").exists()
        return
    project = pcb_references.prepare(Client(), "fixture", tmp_path / "result")
    assert inputs.folder_boards(project)[0]["uuid"] == "main"
    assert project.is_relative_to(tmp_path / "result/local-import")
