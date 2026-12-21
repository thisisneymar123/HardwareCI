import copy
import json
from pathlib import Path

import pytest

from hardwareci.cli import main
from hardwareci.diff.engine import diff_snapshots
from hardwareci.errors import HardwareCIError, RuleConfigError
from hardwareci.examples import read_json, run_examples
from hardwareci.ir.normalize import parse_value
from hardwareci.repair.planner import digest, make_plan
from hardwareci.repair.transaction import verify_approval, verify_result
from hardwareci.rules.engine import check_snapshot, load_rules, validate_rules_document


def fixture(name: str, variant: str = "bad") -> dict:
    return read_json(Path("examples") / name / f"snapshot-{variant}.json")


def test_strict_scenario_suite_and_no_stale_output(tmp_path):
    out = tmp_path / "suite"
    result = run_examples(out, offline=True)
    assert len(result["cases"]) == 6
    assert sum(c["good"]["report"]["summary"]["counts"]["PASS"] for c in result["cases"]) == 34
    assert sum(c["bad"]["report"]["summary"]["counts"]["FAIL"] for c in result["cases"]) == 10
    assert (out / "index.html").stat().st_size > 10_000
    with pytest.raises(FileExistsError):
        run_examples(out, offline=True)


@pytest.mark.parametrize("raw,expected", [("1mΩ", 0.001), ("1MΩ", 1e6), ("4R7", 4.7), ("2m2", .0022), ("0", 0), ("4K7", 4700), ("4k7xyz", None), ("1e999", None), ("1e-999", None), ("100nF", None)])
def test_values(raw, expected):
    assert parse_value(raw, "resistor") == (None if expected is None else (expected, "ohm"))


def test_invalid_constraints():
    rule = load_rules(Path("examples/01-resistor-value/rules.yaml"))["rules"][0]
    for change in ({"severity": "off"}, {"exec": "shell"}, {"type": "unknown"}, {"component": " "}, {"value": {"unit": "ohm", "equals": True}}, {"value": {"unit": "ohm", "min": -1}}, {"value": {"unit": "ohm", "min": 4, "max": 3}}, {"value": {"unit": "farad", "min": 0}}):
        with pytest.raises(RuleConfigError):
            validate_rules_document({"schema_version": 1, "rules": [{**rule, **change}]})


def test_duplicate_yaml_and_empty_rules_are_rejected(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text("schema_version: 1\nrules: []\nrules: []", encoding="utf-8")
    with pytest.raises(RuleConfigError, match="duplicate key"):
        load_rules(path)
    with pytest.raises(RuleConfigError):
        validate_rules_document({"schema_version": 1, "rules": []})


def test_high_speed_rules_are_deterministic():
    usb_rules = load_rules(Path("examples/05-usb2-highspeed/rules.yaml"))
    good = check_snapshot(fixture("05-usb2-highspeed", "good"), usb_rules, strict=True)
    bad = check_snapshot(fixture("05-usb2-highspeed"), usb_rules, strict=True)
    assert good["summary"]["exit_code"] == 0
    assert {r["rule_id"] for r in bad["results"] if r["status"] == "FAIL"} == {"USB-IMPEDANCE", "USB-SKEW"}
    pcie = load_rules(Path("examples/06-pcie-x1-carrier/rules.yaml"))
    assert check_snapshot(fixture("06-pcie-x1-carrier", "good"), pcie, strict=True)["summary"]["exit_code"] == 0
    assert {r["rule_id"] for r in check_snapshot(fixture("06-pcie-x1-carrier"), pcie, strict=True)["results"] if r["status"] == "FAIL"} == {"RX-PAIR", "RX-SKEW"}


def test_incomplete_or_missing_high_speed_fields_are_unknown():
    current = fixture("05-usb2-highspeed", "good")
    current["coverage"]["pages_loaded"] = 0
    rules = load_rules(Path("examples/05-usb2-highspeed/rules.yaml"))
    assert check_snapshot(current, rules)["summary"]["exit_code"] == 2
    current = fixture("05-usb2-highspeed", "good")
    current["nets"][0].pop("length_mm")
    report = check_snapshot(current, rules)
    assert report["results"][1]["status"] == "UNKNOWN" or any(r["status"] == "UNKNOWN" for r in report["results"])


def test_diff_rename_and_high_speed_property_changes():
    base = fixture("02-i2c-pullups", "good")
    head = copy.deepcopy(base)
    for component in head["components"]:
        for pin in component["pins"]:
            if pin["net_name"] == "I2C_SDA":
                pin.update(net_name="SDA", net_id="name:SDA")
    for net in head["nets"]:
        if net["name"] == "I2C_SDA":
            net.update(name="SDA", id="name:SDA")
    assert [event["type"] for event in diff_snapshots(base, head)["events"]] == ["NET_RENAMED"]
    usb_good, usb_bad = fixture("05-usb2-highspeed", "good"), fixture("05-usb2-highspeed")
    assert {event["type"] for event in diff_snapshots(usb_good, usb_bad)["events"]} == {"NET_PROPERTY_CHANGED"}


def test_approval_hash_and_exact_diff():
    current = fixture("01-resistor-value")
    rules = load_rules(Path("examples/01-resistor-value/rules.yaml"))
    report = check_snapshot(current, rules, strict=True)
    plan = make_plan(current, report)
    assert plan["status"] == "DRY_RUN_ONLY"
    verify_approval(plan, plan["plan_sha256"], plan)
    for approval in (None, "", plan["plan_id"], "other"):
        with pytest.raises(HardwareCIError):
            verify_approval(plan, approval, plan)
    changed = copy.deepcopy(plan)
    changed["operations"][0]["new_value"]["raw"] = "2k"
    with pytest.raises(HardwareCIError):
        verify_approval(changed, plan["plan_sha256"], plan)
    good = fixture("01-resistor-value", "good")
    repaired_report = check_snapshot(good, rules, strict=True)
    diff = diff_snapshots(current, good)
    assert not verify_result(plan, report, repaired_report, diff)
    assert digest({k: v for k, v in plan.items() if k != "plan_sha256"}) == plan["plan_sha256"]


def test_full_offline_mode_rejects_native_replay(tmp_path):
    with pytest.raises(HardwareCIError, match="全离线"):
        run_examples(tmp_path / "native", offline=False)


def test_cli_paths_and_safe_html(tmp_path):
    snap = fixture("01-resistor-value")
    snap["project"]["name"] = "</script><script>bad()</script>"
    src = tmp_path / "test.json"
    src.write_text(json.dumps(snap), encoding="utf-8")
    rules = Path("examples/01-resistor-value/rules.yaml")
    assert main(["check", "--snapshot", str(src), "--rules", str(rules), "--out", str(src)]) == 2
    html = tmp_path / "result.html"
    assert main(["check", "--snapshot", str(src), "--rules", str(rules), "--out", str(html)]) == 1
    assert "<script>bad()" not in html.read_text("utf-8")
