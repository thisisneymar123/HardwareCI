import io
import json
import os

import pytest

from hardwareci.adapters.kicad5 import measure_paths, read_netlist
from hardwareci.agent.provider import AIProviderError, validate_targets
from hardwareci.ddr3 import fetch, run_ddr3, score
from hardwareci.errors import HardwareCIError, RuleConfigError
from hardwareci.ir.normalize import snapshot_from_payload
from hardwareci.rules.engine import check_snapshot, validate_rules_document


@pytest.fixture
def lane():
    names = ["P", "N", *(f"D{i}" for i in range(8)), "DM"]
    rule = {"id": "L0", "type": "ddr_byte_lane", "dqs": names[:2], "nets": names[2:], "max_skew_mm": 2}
    parts = [
        {"refdes": r, "key": r, "kind": "ic", "pins": [{"number": n, "net_name": n} for n in names]}
        for r in ("controller", "memory")
    ]
    nets = [
        {"name": n, "length_mm": 20, "endpoints": [{"component": p["key"], "pin": n} for p in parts]}
        for n in names
    ]
    nets[0]["length_mm"], nets[1]["length_mm"] = 19, 21
    return {
        "components": parts,
        "nets": nets,
        "coverage": {"complete": True, "pages_expected": 1, "pages_loaded": 1, "unresolved": []},
    }, {"schema_version": 1, "rules": [rule]}


def test_lane_checks_mask_and_inclusive_limit(lane):
    snap, rules = lane
    snap["nets"][-1]["length_mm"] = 22
    assert check_snapshot(snap, rules)["summary"]["exit_code"] == 0
    snap["nets"][-1]["length_mm"] = 17.99
    row = check_snapshot(snap, rules)["results"][0]
    assert row["status"] == "FAIL" and row["observed"]["worst_net"] == "DM"
    assert row["observed"]["offsets_mm"]["DM"] == -2.01


@pytest.mark.parametrize(
    "field,invalid",
    [
        ("length_mm", 0),
        ("length_mm", float("nan")),
        ("length_mm", True),
        ("path_status", "UNKNOWN"),
        ("endpoints", []),
        ("endpoints", [{"component": "bad", "pin": "N"}, {"component": "memory", "pin": "N"}]),
    ],
)
def test_lane_does_not_invent_coverage(lane, field, invalid):
    snap, rules = lane
    snap["nets"][1][field] = invalid
    assert check_snapshot(snap, rules)["results"][0]["status"] == "UNKNOWN"


def test_cross_device_lane_is_not_valid_even_if_lengths_match(lane):
    snap, rules = lane
    pin = snap["components"][1]["pins"].pop()
    snap["components"].append({"key": "U3", "refdes": "U3", "pins": [pin]})
    snap["nets"][-1]["endpoints"][1]["component"] = "U3"
    assert check_snapshot(snap, rules)["results"][0]["status"] == "FAIL"


def test_model_must_name_the_real_strobes(lane):
    snap, rules = lane
    rules["rules"][0]["dqs"][0] = "missing"
    with pytest.raises(AIProviderError):
        validate_targets(rules, snap)
    rules["rules"][0]["dqs"][0] = "D0"
    with pytest.raises(RuleConfigError):
        validate_rules_document(rules)


def test_pair_must_not_verify_unrelated_or_duplicate_anchors():
    anchors = [{"component": "U1", "pin": "1", "net": "P"}, {"component": "U1", "pin": "2", "net": "X"}]
    doc = {
        "schema_version": 1,
        "rules": [{"id": "pair", "type": "differential_pair", "nets": ["P", "N"], "anchors": anchors}],
    }
    with pytest.raises(RuleConfigError):
        validate_rules_document(doc)
    anchors[1].update(pin="1", net="N")
    with pytest.raises(RuleConfigError):
        validate_rules_document(doc)


def test_multiboard_names_never_take_the_last_length(tmp_path):
    index = tmp_path / "test.eprj3"
    index.write_text("{}", encoding="utf8")
    pcbs = [{"uuid": str(i), "nets": [{"net": "CK", "length": i}]} for i in (10, 20, 30)]
    pcbs[0]["nets"].append({"net": "DQ", "length": True})
    snap = snapshot_from_payload({"pcbs": pcbs}, index, "test")
    assert all("length_mm" not in n for n in snap["nets"])
    assert snap["nets"][0]["length_source"] == "ambiguous-pcb-net"


def test_clock_fanout_uses_sink_paths_not_total_copper():
    tracks = [((0, 0), (2, 0), "top"), ((2, 0), (2, 4), "inner"), ((2, 0), (5, 0), "inner")]
    balls = {"cpu": (0, 0, "top"), "a": (2, 4, "inner"), "b": (5, 0, "inner")}
    assert measure_paths(tracks, {}, balls, "cpu")["status"] == "UNKNOWN"
    result = measure_paths(tracks, {(2, 0): 0.24}, balls, "cpu")
    assert result["paths_mm"] == {"a": 6, "b": 5}
    tracks.append(((5, 0), (2, 4), "inner"))
    assert measure_paths(tracks, {(2, 0): 0.24}, balls, "cpu")["status"] == "UNKNOWN"


def test_via_contact_cannot_span_a_gap():
    tracks = [((0, 0), (2, 0), "top"), ((2.1, 0), (4, 0), "inner")]
    balls = {"cpu": (0, 0, "top"), "ram": (4, 0, "inner")}
    assert measure_paths(tracks, {(2, 0): 0.05}, balls, "cpu")["status"] == "UNKNOWN"
    assert measure_paths(tracks, {(2, 0): 0.24}, balls, "cpu")["paths_mm"]["ram"] == 3.9


def test_ambiguous_netlist_endpoint_refused():
    with pytest.raises(HardwareCIError, match="ambiguous"):
        read_netlist(
            b"(export (version D) (components (comp (ref U1) (value cpu)))"
            b" (nets (net (name A) (node (ref U1) (pin 1)) (node (ref U1) (pin 1)))))"
        )


def test_existing_warnings_and_unrelated_unknown_cannot_score():
    assert not score({"lane": "FAIL"}, {"lane": "FAIL"}, {"lane": "FAIL"})
    assert not score({"lane": "PASS"}, {"lane": "UNKNOWN"}, {"lane": "FAIL"})
    assert not score({"lane": "FAIL"}, {"lane": "UNKNOWN"}, {"lane": "UNKNOWN"})


def test_input_integrity_and_output_conflicts(tmp_path, monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: io.BytesIO(b"wrong revision"))
    with pytest.raises(HardwareCIError, match="SHA-256"):
        fetch(tmp_path / "source")
    with pytest.raises(HardwareCIError, match="new output"):
        run_ddr3(tmp_path)


@pytest.mark.skipif(os.getenv("HARDWARECI_RUN_DDR3") != "1", reason="downloads the pinned KiCad board")
def test_live_ddr3(tmp_path):
    out = tmp_path / "reference"
    result = run_ddr3(out)
    assert result["exit_code"] == 0 and result["traced"] == 71
    assert result["detected"] == 8 and all(result["combined"].values()) and result["order_control"]
    assert result["baseline"]["counts"]["FAIL"] == 4
    assert result["clock"]["U16"]["skew_mm"] == pytest.approx(1.508176)
    assert result["memory_identity"]["U16"]["mpn"] == "MT41K256M16TW-107"
    assert result["memory_identity"]["U15"]["status"] == "REVIEW"
    assert result["screening"]["LANE-1"]["observed"]["worst_net"] == "DDR3_DQ11"
    gap = json.loads((out / "variants/clock-via.json").read_text("utf-8"))
    assert {e["field"] for e in gap["diff"]["events"]} == {"path_status", "via_count"}
    assert "__REPORT__" not in (out / "index.html").read_text("utf-8")
