"""Pure contract tests plus explicit opt-in real readback. No test approves PCB writes."""

import copy
import json
import os
from pathlib import Path

import pytest

from hardwareci import h618
from hardwareci.adapters.easyeda import EasyEDAAdapter
from hardwareci.errors import HardwareCIError
from hardwareci.native_ddr import review, trace
from hardwareci.pcb import (
    audit,
    design_hash,
    drc_report,
    isolated_copy,
    pin_check,
    script,
)
from hardwareci.pcb_references import prepare
from hardwareci.pcb_report import write_pcb_html
from hardwareci.repair.pcb import apply_widths, check_approval, verify_readback


def native(gate, detail, rats=0):
    return {"gate": gate, "detail": detail, "rats": {"total": rats, "items": [{}] * rats, "hasMore": False}}


def test_leaf_counts_and_gate():
    leaf = {"errorType": "Clearance Error", "errorObjType": "Track to Track"}
    tree = [{"list": [{"list": [leaf, leaf]}, {"list": [leaf]}]}]
    report = drc_report(native(False, tree))
    assert report["violations"] == 3 and report["by_category"] == {"Clearance Error": 3}
    assert report["status"] == "FAIL"
    assert drc_report(native(True, []))["status"] == "PASS"


@pytest.mark.parametrize(
    "gate, detail, rats",
    [
        (1, [], 0),
        (False, [], 0),
        (True, [], 1),
        (True, None, 0),
        (True, [{"list": []}], 0),
        (True, [{"garbage": True}], 0),
        (True, [{"errorType": "Physical Error", "errorObjType": "Track"}], 0),
    ],
)
def test_never_turn_partial_or_inconsistent_native_results_into_pass(gate, detail, rats):
    with pytest.raises(HardwareCIError, match="UNKNOWN"):
        drc_report(native(gate, detail, rats))


def test_schematic_multiunit_and_pad_disagreements():
    components = {
        "id": {
            "props": {"Designator": "U1"},
            "pinInfoMap": {"1": {"number": "1", "net": "DAC"}, "2": {"number": "2", "net": ""}},
        }
    }
    sheet = {"parts": [["id", "U1"]]}
    data = {
        "schematic": {"components": components, "sheets": [sheet, sheet]},
        "netlist": {"components": copy.deepcopy(components)},
        "components": [
            {
                "uid": "id",
                "ref": "U1",
                "pads": [{"padNumber": "1", "net": "DAC"}, {"padNumber": "2", "net": ""}],
            }
        ],
    }
    assert pin_check(data)["status"] == "PASS"
    data["components"][0]["pads"].pop()
    del data["netlist"]["components"]["id"]["pinInfoMap"]["2"]
    assert pin_check(data)["status"] == "REVIEW"
    data["components"][0]["pads"].append({"padNumber": "1", "net": "GND"})
    assert pin_check(data)["status"] == "FAIL" and pin_check(data)["matched_connected"] == 0
    data["components"].append(data["components"][0])
    assert pin_check(data)["status"] == "UNKNOWN"


def test_multidrop_per_sink_lengths_and_no_implicit_layer_jumps():
    lines = [["a", "CLK", 3, 0, 0, 100, 0, 1, False], ["b", "CLK", 3, 60, 0, 60, 20, 2, False]]
    via = ["v", "CLK", 60, 0, 3, 6, 0]
    pads = {
        ref: ["1", "CLK", x, y, layer, ["ELLIPSE", 4, 4]]
        for ref, x, y, layer in (("U1", 0, 0, 1), ("U3", 100, 0, 1), ("U4", 60, 20, 2))
    }
    assert trace(lines, [], pads)["status"] == "UNKNOWN"
    actual = trace(lines, [via], pads)
    assert actual["paths_mm"] == {"U3": 2.54, "U4": 2.032}
    assert trace(list(reversed(lines)), [via], pads) == actual
    assert trace(lines + lines[:1], [via], pads)["status"] == "UNKNOWN"
    via[6] = 1
    assert trace(lines, [via], pads)["status"] == "UNKNOWN"


def width_inputs():
    data = native(False, [])
    top = {"defaultValue": 5.9, "minValue": 4, "maxValue": 5.9}
    rule = {"form": {"data": {"1": top}, "status": 1}, "unit": "mil"}
    data["cfg"] = {"config": {"Physics": {"Track": {"50": rule}}}}
    data["netrules"] = [
        {
            "type": "netClass",
            "name": f"SDC{i}_50R",
            "Track": "50",
            "sub": [{"name": f"SDC{i}_CMD", "type": "net", "Track": "50"}],
        }
        for i in range(2)
    ]
    data["lines"] = []
    errors = []
    for i in range(19):
        width = 6 if i < 14 else 10
        data["lines"].append([str(i), "SDC0_CMD" if i < 14 else "SDC1_CMD", width, i, 0, i + 1, 0, 1, False])
        errors.append(
            {
                "errorType": "Physical Error",
                "errorObjType": "Track",
                "ruleName": "50",
                "objs": [str(i)],
                "explanation": {"param": {"width": f"{width}mil", "type": "TrackError"}},
            }
        )
    return data, errors


def make_width_plan(data, errors):
    return h618.width_plan(h618.FILES[h618.PROJECT], h618.PCB, data, errors)


def test_plan_bound_to_source_rules_and_geometry():
    data, errors = width_inputs()
    plan = make_width_plan(data, errors)
    assert plan["status"] == "DRY_RUN_ONLY"
    assert plan == make_width_plan(data, list(reversed(errors)))
    assert {op["after_mil"] for op in plan["operations"]} == {5.9}
    for digest, source in (
        (plan["plan_sha256"][:12], plan["base_project_hash"]),
        (plan["plan_sha256"], "wrong"),
    ):
        with pytest.raises(HardwareCIError):
            check_approval(plan, digest, source)
    plan["operations"][0]["geometry_mil"][2] = 9999
    with pytest.raises(HardwareCIError):
        check_approval(plan, plan["plan_sha256"], plan["base_project_hash"])


@pytest.mark.parametrize(
    "case",
    [
        "locked",
        "wrong_layer",
        "ddr",
        "other_rule",
        "missing",
        "duplicate",
        "changed_width",
        "net_class",
        "ratline",
        "wrong_gate",
        "relaxed_rule",
    ],
)
def test_reject_unsafe_width_requests(case):
    data, errors = width_inputs()
    line = data["lines"][0]
    if case == "locked":
        line[8] = True
    elif case == "wrong_layer":
        line[7] = 2
    elif case == "ddr":
        line[1] = "SDQ0"
    elif case == "other_rule":
        errors[0]["ruleName"] = "Clearance"
    elif case == "missing":
        data["lines"].pop()
    elif case == "duplicate":
        errors[1] = errors[0]
    elif case == "changed_width":
        line[2] = 6.2
    elif case == "net_class":
        data["netrules"][0]["sub"][0]["Track"] = "default"
    elif case == "ratline":
        data["rats"]["total"] = 1
    elif case == "wrong_gate":
        data["gate"] = True
    else:
        data["cfg"]["config"]["Physics"]["Track"]["50"]["form"]["data"]["1"]["maxValue"] = 12
    with pytest.raises(HardwareCIError):
        make_width_plan(data, errors)


def test_only_top_refill_and_exact_width_diff_permitted():
    before, errors = width_inputs()
    plan = make_width_plan(before, errors)
    before.update(
        pcb={},
        layers=[],
        components=[],
        netlist={},
        schematic={},
        nets=[],
        vias=[],
        ddrPads=[],
        arcs=[],
        pours=[["p1", "GND", 1], ["p2", "VCC_DRAM", 18]],
        fills=[],
        copper=[["p1", 1, 2], ["p2", 18, 1]],
        copper_geometry=[["p1", 1, "top"], ["p2", 18, "inner"]],
    )
    after = copy.deepcopy(before)
    for line in after["lines"]:
        line[2] = 5.9
    after["copper_geometry"][0][2] = "changed top"
    assert verify_readback(plan, before, after)["matches"]
    for key, value in [
        ("netlist", {"unexpected": 1}),
        ("cfg", {}),
        ("copper", []),
        ("copper_geometry", [["p1", 1, "top"], ["p2", 18, "changed inner"]]),
    ]:
        assert not verify_readback(plan, before, {**after, key: value})["matches"]
    after["lines"][0][3] += 0.1
    assert not verify_readback(plan, before, after)["matches"]


def test_no_writes_to_unapproved_or_live_database(tmp_path):
    source = tmp_path / "src" / "board.eprj2"
    source.parent.mkdir()
    source.write_bytes(b"unit")
    sha = design_hash(source)
    plan = make_width_plan(*width_inputs())
    with pytest.raises(HardwareCIError, match="wrong H618"):
        apply_widths(None, source, tmp_path / "output", plan, plan["plan_sha256"])
    assert not (tmp_path / "output").exists()
    with pytest.raises(HardwareCIError):
        isolated_copy(source, source.parent / "copy", sha)
    target = isolated_copy(source, tmp_path / "target", sha)
    assert design_hash(target) == sha
    with pytest.raises(FileExistsError):
        isolated_copy(source, tmp_path / "target", sha)
    Path(str(source) + "-wal").touch()
    with pytest.raises(HardwareCIError, match="close"):
        design_hash(source)


def test_unsupported_mode_stops_before_downloading_reference(tmp_path):
    class Offline:
        def _json(self, args):
            assert args == ["mode", "query"]
            return {"value": {"mode": "OFFLINE"}}

    with pytest.raises(HardwareCIError, match="unsupported EDA mode"):
        prepare(Offline(), "usb3", tmp_path / "new")
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("origin", ["user", "cli"])
def test_session_ownership_before_invocation(tmp_path, origin):
    actions = []

    class WrongSession(EasyEDAAdapter):
        def __init__(self):
            self.timeout = 1000

        def probe(self):
            return {"status": "VERIFIED"}

        def _json(self, args, timeout=None):
            actions.append(args[0])
            if args[0] == "open":
                return {"value": {"sessionId": "s1"}}
            if args[:2] == ["session", "list"]:
                return {
                    "value": [
                        {
                            "sessionId": "s1",
                            "origin": origin,
                            "headless": True,
                            "status": "alive",
                            "path": str(tmp_path / "wrong.eprj2"),
                        }
                    ]
                }
            assert origin == "cli" and args[:2] == ["session", "close"]
            return {"value": {"sessionId": "s1", "status": "closed"}}

    with pytest.raises(HardwareCIError):
        WrongSession()._invoke(tmp_path / "right.eprj2", "unused", verify_session=True)
    assert actions == ["open", "session"] + (["session"] if origin == "cli" else [])


def test_packaged_js_and_untrusted_labels(tmp_path):
    label = "</script><script>alert(1)</script>"
    assert "pcb_Drc.check(true, false, true)" in script("pcb_read.js", {})
    assert "rebuildCopperRegionsByLayer(1)" in script("pcb_width.js", {})
    path = tmp_path / "index.html"
    write_pcb_html(path, {"note": label}, {"pcb": {"uuid": "x", "board": label}, "lines": [], "vias": []})
    assert label not in path.read_text("utf-8")


@pytest.mark.skipif(
    not os.getenv("HARDWARECI_H618"), reason="set HARDWARECI_H618 to pinned .eprj2 for live read"
)
def test_pinned_native_baseline_and_controlled_faults(tmp_path):
    source = Path(os.environ["HARDWARECI_H618"])
    report, data = audit(EasyEDAAdapter(timeout=300000), source, tmp_path / "native", h618.PCB)
    assert report["pcb_drc"]["violations"] == 19 and report["exit_code"] == 1
    assert report["ddr3l"]["receiver_paths"] == 72 and len(report["ddr3l"]["warnings"]) == 5
    assert report["evidence"]["session_close"]["value"]["status"] == "closed"
    assert (
        report["plan_sha256"] == json.loads((tmp_path / "native/plan.json").read_text("utf8"))["plan_sha256"]
    )
    # Faults below affect only the decoded measurement, never the EDA project.
    broken = copy.deepcopy(data)
    broken["lines"].remove(next(line for line in broken["lines"] if line[1] == "SDQ6"))
    assert review(broken)["status"] == "UNKNOWN"
    wrong_group = copy.deepcopy(data)
    wrong_group["netlist"]["equalLengthNetGroup"]["DATAG1"]["nets"].remove("SDQ0")
    with pytest.raises(HardwareCIError, match="group membership"):
        review(wrong_group)
    assert design_hash(source) == h618.FILES[h618.PROJECT]
