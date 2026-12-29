"""Contracts for the local workbench. No native EDA process or design write in CI."""

import hashlib
import io
import json
import threading
from http.client import HTTPConnection
from pathlib import Path
from zipfile import ZipFile

import pytest

from hardwareci import examples, inputs, pcb, pcb_references, review, ui
from hardwareci.cli import build_parser
from hardwareci.errors import HardwareCIError
from hardwareci.ir.normalize import project_files
from hardwareci.native_ddr import trace

ROOT = Path(__file__).parents[1]
USB = next((ROOT / "examples/scenarios/05-usb2-highspeed/good").glob("*.eprj3"))


def packet(items):
    header = (
        json.dumps([[k, len(v)] for k, v in items], ensure_ascii=False).encode() + b"\n"
    )
    return header + b"".join(v for _, v in items)


def receive(tmp_path, items):
    data = packet(items)
    return inputs.receive(io.BytesIO(data), len(data), tmp_path / "source")


def test_real_folder_transfer_and_index_identity(tmp_path):
    items = [
        (p.relative_to(USB.parent).as_posix(), p.read_bytes())
        for p in project_files(USB)
    ]
    name = receive(tmp_path, items)
    before = pcb.design_hash(USB)
    assert pcb.design_hash(name) == before
    project, boards = inputs.inspect(name, tmp_path, None)
    assert project == name and len(boards) == 1
    (target,) = ui._choices(project, boards)
    assert target.uuid == boards[0]["uuid"] and target.sha == before
    preview = inputs.layout_preview(project, target.uuid, before)
    assert preview and set(preview) == {"LINE", "VIA", "COMPONENT"}
    assert preview["LINE"] and all(type(v) in (int, float) for line in preview["LINE"] for v in line)
    assert not inputs.layout_preview(project, "wrong-uuid", before)
    index = json.loads(name.read_text("utf-8-sig"))
    index["profile"]["pcbs"][target.uuid]["uuid"] = "different-pcb"
    name.write_text(json.dumps(index), "utf-8")
    assert not inputs.layout_preview(project, target.uuid, before)
    with pytest.raises(HardwareCIError, match="PCB"):
        inputs.folder_boards(name)
    assert pcb.design_hash(USB) == before


@pytest.mark.parametrize(
    "name",
    [
        "../outside.eprj2",
        "pcb/../../outside.epcb2",
        "/abs.eprj2",
        "C:/abs.eprj2",
        "a\\b.eprj2",
        "aux.eprj2",
        "COM1.eprj2",
        "x:alternate.eprj2",
        "sch/.. /a.esch2",
        "x.eprj3.",
        "a\0b.eprj2",
    ],
)
def test_paths_never_escape_the_staging_area(name):
    with pytest.raises(HardwareCIError):
        inputs._path(name)


@pytest.mark.parametrize(
    "items",
    [
        [("板.eprj3", b"index only")],
        [("test.eprj2", b"not a database")],
        [("x.epro2", b"not an archive")],
        [("a.eprj2", b"1"), ("b.eprj2", b"1")],
        [("a.eprj3", b"i"), ("pcb/a.epcb2", b"a"), ("pcb/A.epcb2", b"b")],
        [("a.eprj3", b"i"), ("pcb/a.epcb2", b"a"), ("pcb/tool.exe", b"bad")],
    ],
)
def test_incomplete_or_ambiguous_drops_are_blocked(tmp_path, items):
    with pytest.raises(HardwareCIError):
        receive(tmp_path, items)


def test_transfer_limits_and_truncation(tmp_path):
    for count in (-1, 0, inputs.MAX_MANIFEST + inputs.MAX_INPUT + 1):
        with pytest.raises(HardwareCIError):
            inputs.receive(io.BytesIO(), count, tmp_path / "empty")
    data = packet([("board.eprj2", b"SQLite format 3\0")])
    with pytest.raises(HardwareCIError, match="中断"):
        inputs.receive(io.BytesIO(data[:-1]), len(data), tmp_path / "interrupted")
    with pytest.raises(HardwareCIError):
        inputs.receive(io.BytesIO(data), len(data) + 1, tmp_path / "wrong-size")


@pytest.mark.parametrize(
    "path,title",
    [("../board.epru", "板"), ("board.epru", "../out"), ("a.epru", "C:/dir")],
)
def test_archive_path_and_title_are_checked_before_import(tmp_path, path, title):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("project2.json", json.dumps({"title": title}))
        archive.writestr(path, b"content")
    with pytest.raises(HardwareCIError):
        receive(tmp_path, [("board.epro2", data.getvalue())])


def test_package_import_does_not_fall_back_to_cloud(tmp_path):
    calls = []

    class ModeOnly:
        def _json(self, args):
            calls.append(args)
            return {"value": {"mode": "ONLINE"}}

    with pytest.raises(HardwareCIError, match="云工程"):
        pcb_references.import_local_archive(ModeOnly(), tmp_path / "a.epro2", tmp_path)
    assert calls == [["mode", "query"]] and not list(tmp_path.iterdir())


def test_multi_board_choices_are_bound_to_hash_and_uuid():
    entries = [{"uuid": str(i), "name": "PCB"} for i in range(17)]
    choices = ui._choices(USB, entries[:4])
    assert choices[-1].kind == "batch" and choices[-1].members == tuple(choices[:-1])
    assert len({c.uuid for c in choices[:-1]}) == 4
    assert len({c.title for c in choices[:-1]}) == 4
    assert {c.sha for c in choices} == {pcb.design_hash(USB)}
    assert all(t.kind == "pcb" for t in ui._choices(USB, entries))


def test_project_folder_and_skipped_documents(tmp_path):
    target = ui._targets([USB.parent], ROOT, tmp_path / "runs")[0]
    assert target.project == USB and target.sha == pcb.design_hash(USB)
    assert target.skipped == 0
    with pytest.raises(HardwareCIError):
        ui._choices(USB, [])
    with pytest.raises(HardwareCIError):
        ui._targets([tmp_path], ROOT, tmp_path / "runs")


def test_unknown_or_incomplete_native_record_is_not_visible_as_success(tmp_path):
    (tmp_path / "native.json").write_text("{}", encoding="utf-8")
    db = review.catalog(tmp_path, [], tmp_path)
    assert not db["boards"] and not db["suite"] and len(db["notices"]) == 1


def contract_data():
    """Small schema-only input, not an EDA measurement."""
    return {
        "pcb": {"uuid": "board", "name": "Example"},
        "pcbCount": 1,
        "gate": True,
        "detail": [],
        "rats": {"total": 0, "items": [], "hasMore": False},
        "schematic": None,
        "schError": "unlinked",
        "layers": [
            {"id": n, "type": "SIGNAL", "layerStatus": v}
            for n, v in [(1, 1), (2, 2), (15, 0)]
        ],
        "components": [{}],
        "nets": [{"net": "p", "length": 150}, {"net": "n", "length": 100}],
        "lines": [["a", "p"], ["b", "n"]],
        "arcs": [],
        "pours": [],
        "fills": [],
        "vias": [],
        "netlist": {
            "netClass": {},
            "differentialPair": {
                "z": {"positiveNet": "p", "negativeNet": "n"},
                "a": {"positiveNet": "p", "negativeNet": "missing"},
            },
            "equalLengthNetGroup": {"bus": {"nets": ["p", "n"]}},
        },
    }


def test_hidden_copper_is_present_and_missing_schematic_never_passes():
    data = contract_data()
    report = pcb.summarize(data, "0" * 64, {})
    assert [layer["id"] for layer in report["copper_layers"]] == [1, 2]
    assert report["pin_check"]["status"] == report["schematic"]["status"] == "UNKNOWN"
    assert report["exit_code"] == 2 and report["pcb_drc"]["status"] == "PASS"
    data["lines"] = []
    with pytest.raises(HardwareCIError, match="routed"):
        pcb.summarize(data, "0" * 64, {})
    data.update(
        gate=False, detail=[{"errorType": "Connection Error", "errorObjType": "Net"}]
    )
    data["rats"].update(total=1, hasMore=True)
    report = pcb.summarize(data, "0" * 64, {})
    assert report["pcb_drc"]["violations"] == report["pcb_drc"]["ratlines"] == 1
    assert report["signal_groups"]["groups"][0]["status"] == "UNKNOWN"


def test_group_measurements_are_order_stable_and_do_not_guess():
    data = contract_data()
    groups = pcb.signal_groups(data)
    assert groups == pcb.signal_groups(json.loads(json.dumps(data, sort_keys=True)))
    missing, pair = groups["pairs"]
    assert missing["status"] == "UNKNOWN" and missing["spread_mm"] is None
    assert pair["spread_mm"] == groups["groups"][0]["spread_mm"] == 1.27
    assert pair["status"] == "MEASURED"
    data["netlist"]["equalLengthNetGroup"]["bus"]["nets"] = ["n", "n"]
    data["nets"].append({"net": "p", "length": 160})
    updated = pcb.signal_groups(data)
    assert all(g["status"] == "UNKNOWN" for k in updated for g in updated[k])


def test_index_page_gap_keeps_independent_board_findings():
    index = json.loads(USB.read_text("utf-8-sig"))["profile"]
    data = contract_data()
    data["pcb"]["uuid"] = next(iter(index["pcbs"]))
    data["schematic"] = {"uuid": next(iter(index["schematics"])), "sheets": []}
    pcb.check_index(USB, data)
    report = pcb.summarize(data, "0" * 64, {})
    assert report["schematic"]["missing_pages"] == ["P1"]
    assert report["pin_check"]["status"] == "UNKNOWN" and report["exit_code"] == 2
    assert report["pcb_drc"]["status"] == "PASS"
    data["pcb"]["uuid"] = "wrong"
    with pytest.raises(HardwareCIError, match="PCB"):
        pcb.check_index(USB, data)


def test_branch_overlay_preserves_per_receiver_lengths():
    lines = [
        ["a", "CLK", 3, 0, 0, 100, 0, 1, False],
        ["b", "CLK", 3, 60, 0, 60, 20, 2, False],
    ]
    via = ["v", "CLK", 60, 0, 3, 6, 0]
    pads = {
        ref: ["1", "CLK", x, y, layer, ["ELLIPSE", 4, 4]]
        for ref, x, y, layer in (("U1", 0, 0, 1), ("U3", 100, 0, 1), ("U4", 60, 20, 2))
    }
    branches = {}
    actual = trace(lines, [via], pads, geometry=branches)
    assert actual == trace(lines, [via], pads)
    assert {s[-1] for s in branches["U3"]} == {1}
    assert {s[-1] for s in branches["U4"]} == {1, 2}


def test_file_transport_is_size_and_digest_bound(tmp_path):
    path = tmp_path / "isolated.json"
    raw = json.dumps({"pcb": {"name": "大板"}}).encode()
    path.write_bytes(raw)
    meta = {
        "transport": "temporary-json",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    evidence = {}
    assert pcb._native_payload(meta, path, evidence) == pcb._native_payload(
        {"asciiJson": raw.decode()}, path, {}
    )
    assert evidence["transport"]["sha256"] == meta["sha256"]
    for mutation in [
        {"bytes": len(raw) - 1},
        {"bytes": True},
        {"sha256": "wrong"},
        {"bytes": pcb.RESULT_LIMIT + 1},
    ]:
        with pytest.raises(HardwareCIError, match="UNKNOWN"):
            pcb._native_payload({**meta, **mutation}, path, {})
    with pytest.raises(HardwareCIError):
        pcb._native_payload({**meta, "path": str(path)}, tmp_path / "missing", {})
    with pytest.raises(HardwareCIError):
        pcb._native_payload({"asciiJson": r'{"pcb":{"name":"\ufffd"}}'}, path, {})


def test_catalog_only_uses_verified_sessions_and_keeps_scripts_inert(tmp_path):
    db = review.catalog(tmp_path, [], ROOT)
    assert not db["notices"] and not db["boards"]
    assert [case["name"] for case in db["suite"]["cases"]] == list(examples.CASES)
    sample = db["suite"]["cases"][0]["good"]
    assert sample["image"].startswith("iVBOR") and review._session(sample["evidence"])
    with pytest.raises(HardwareCIError):
        review._session(
            {
                **sample["evidence"],
                "cli": {**sample["evidence"]["cli"], "commands": ["doctor"]},
            }
        )
    sample["evidence"]["session_close"]["value"]["sessionId"] = "different"
    with pytest.raises(HardwareCIError):
        review._session(sample["evidence"])
    html = ui.render(
        {"boards": [], "notices": ["</script><script>bad()</script>"], "suite": None}
    )
    assert b"<script>bad()" not in html and b"connect-src 'none'" in html
    assert b'"token":""' in html and b"{{DATA}}" not in html


def test_cases_fetch_only_requested_png_without_altering_the_export(tmp_path):
    app = ui.Workshop(tmp_path / "runs", [], [], root=ROOT)
    revision, data = app.snapshot
    suite_index = app.detail(revision, "suite")
    preview = json.loads(suite_index)["cases"][1]["bad"]
    assert "image" not in preview and preview["r1Focus"] is True
    assert preview["imageKey"] == "c1-bad"
    png = json.loads(app.detail(revision, preview["imageKey"]))["image"]
    assert png == data["suite"]["cases"][1]["bad"]["image"]
    assert len(suite_index) + len(png) < len(json.dumps(data["suite"])) // 8
    assert png.encode() in ui.render(data)
    for invalid in ("c10-good", "c1-any", "c-1-good", "c1-bad/../"):
        assert app.detail(revision, invalid) is None
    app._publish({"boards": [], "suite": None, "notices": []})
    assert app.detail(revision, "c1-bad") is None


def test_loopback_rejects_paths_cross_origin_and_busy_jobs(tmp_path):
    app = ui.Workshop(tmp_path / "runs", [], [USB], root=tmp_path)
    revision = app.snapshot[0]
    app._publish({"boards": [], "suite": {"cases": []}, "notices": []})
    assert app.detail(revision, "suite") is None
    with ui.ReviewServer(app, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            headers = {
                "Origin": "http://" + server.host,
                "X-HardwareCI": app.token,
                "Content-Type": "application/json",
            }

            def request(route, body=None, **overrides):
                client = HTTPConnection(server.host, timeout=3)
                try:
                    client.request(
                        "POST" if body is not None else "GET",
                        route,
                        body,
                        headers={**headers, **overrides},
                    )
                    reply = client.getresponse()
                    return reply.status, reply.read()
                finally:
                    client.close()

            status, body = request("/")
            assert (
                status == 200
                and app.token.encode() in body
                and b'"deferred":true' in body
            )
            assert request("/", Host="example.org")[0] == 403
            assert request("/api/job", Origin="https://external.invalid")[0] == 403
            assert request("/api/job", **{"X-HardwareCI": "wrong"})[0] == 403
            assert json.loads(request("/api/job")[1]) == {"state": "idle"}
            data_path = "/api/data/" + app.snapshot[0] + "/suite"
            assert json.loads(request(data_path)[1]) == {"cases": []}
            assert request(data_path, **{"X-HardwareCI": "bad"})[0] == 403
            image_path = "/api/data/" + app.snapshot[0] + "/c1-bad"
            assert request(image_path, **{"X-HardwareCI": "bad"})[0] == 403
            assert request(image_path)[0] == 404
            assert request("/api/data/" + revision + "/suite")[0] == 404
            route = "/api/job"
            for payload in (
                {"target": True},
                {"target": 0, "path": "local"},
                {"target": -1},
                {"target": "cmd"},
                {},
            ):
                assert request(route, json.dumps(payload))[0] == 400
            assert request(route, "{}", Origin="null")[0] == 403
            assert request("/api/project", "data")[0] == 400
            assert request("/api/project", "")[0] == 413
            assert app._reserve("unit", "test")
            assert request(route, '{"target":0}')[0] == 409
            assert (
                request(
                    "/api/project",
                    "data",
                    **{"Content-Type": "application/octet-stream"},
                )[0]
                == 409
            )
            assert not (tmp_path / "runs").exists()
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_cli_supports_registered_projects_and_never_overwrites_exports(tmp_path):
    parser = build_parser()
    args = parser.parse_args(["ui", "--project", str(USB), "--port", "0"])
    assert args.port == 0 and args.project == [USB]
    page = tmp_path / "review.html"
    args = parser.parse_args(["ui", "--runs", str(tmp_path), "--export", str(page)])
    assert ui.launch(args) == 0 and page.stat().st_size > 1000
    with pytest.raises(FileExistsError):
        ui.launch(args)
