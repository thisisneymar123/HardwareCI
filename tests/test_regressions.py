import copy
import json
import os

import pytest

from hardwareci.cli import main
from hardwareci.diff.engine import diff_snapshots
from hardwareci.errors import HardwareCIError, RuleConfigError
from hardwareci.examples import run_examples
from hardwareci.ir.normalize import parse_value
from hardwareci.repair.planner import digest, make_plan
from hardwareci.repair.transaction import verify_approval, verify_result
from hardwareci.rules.engine import check_snapshot, load_rules, validate_rules_document


def unit_snapshot(value: str = "4.7k") -> dict:
    return {
        "schema_version": 1,
        "project": {"name": "unit", "board_id": "unit-board"},
        "source": {"project_sha256": "a" * 64},
        "coverage": {"complete": True, "pages_expected": 1, "pages_loaded": 1, "unresolved": []},
        "components": [
            {
                "key": "unit-board:R1",
                "refdes": "R1",
                "kind": "resistor",
                "device_name": "HC_Resistor",
                "device_id": "generic",
                "value_policy": "generic-ohm-v1",
                "fixed_part": False,
                "unique_id": "resistor-1",
                "page_id": "p1",
                "value_raw": value,
                "value_si": parse_value(value, "resistor")[0],
                "value_unit": "ohm",
                "pins": [
                    {"number": "1", "net_id": "name:3V3", "net_name": "3V3"},
                    {"number": "2", "net_id": "name:I2C_SDA", "net_name": "I2C_SDA"},
                ],
            },
            {
                "key": "unit-board:U1",
                "refdes": "U1",
                "kind": "ic",
                "value_raw": "MCU",
                "pins": [
                    {"number": "8", "net_id": "name:I2C_SDA", "net_name": "I2C_SDA"},
                    {"number": "9", "net_id": "name:I2C_SCL", "net_name": "I2C_SCL"},
                ],
            },
        ],
        "nets": [
            {"id": "name:3V3", "name": "3V3", "endpoints": [["unit-board:R1", "1"]]},
            {"id": "name:I2C_SDA", "name": "I2C_SDA", "endpoints": [["unit-board:R1", "2"], ["unit-board:U1", "8"]]},
            {"id": "name:I2C_SCL", "name": "I2C_SCL", "endpoints": [["unit-board:U1", "9"]]},
        ],
    }


VALUE_RULES = {"schema_version": 1, "rules": [{"id": "R1-VALUE", "type": "component_value", "component": "R1", "component_kind": "resistor", "value": {"equals": 4700, "unit": "ohm"}}]}


@pytest.mark.skipif(os.environ.get("HARDWARECI_RUN_ONLINE") != "1", reason="requires Windows EDA bridge")
def test_online_scenario_suite_and_no_stale_output(tmp_path):
    out = tmp_path / "suite"
    result = run_examples(out)
    assert result["mode"] == "online"
    assert len(result["cases"]) == 10
    assert sum(c["good"]["report"]["summary"]["counts"]["PASS"] for c in result["cases"]) == 66
    assert (out / "index.html").stat().st_size > 10_000
    with pytest.raises(FileExistsError):
        run_examples(out)


@pytest.mark.parametrize("raw,expected", [("1mΩ", 0.001), ("1MΩ", 1e6), ("4R7", 4.7), ("2m2", 0.0022), ("0", 0), ("4K7", 4700), ("4k7xyz", None), ("1e999", None), ("1e-999", None), ("100nF", None)])
def test_values(raw, expected):
    assert parse_value(raw, "resistor") == (None if expected is None else (expected, "ohm"))


def test_invalid_constraints():
    rule = VALUE_RULES["rules"][0]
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


def test_diff_rename_and_pin_changes():
    base = unit_snapshot()
    head = copy.deepcopy(base)
    for component in head["components"]:
        for pin in component["pins"]:
            if pin["net_name"] == "I2C_SDA":
                pin.update(net_name="SDA", net_id="name:SDA")
    for net in head["nets"]:
        if net["name"] == "I2C_SDA":
            net.update(name="SDA", id="name:SDA")
    assert [event["type"] for event in diff_snapshots(base, head)["events"]] == ["NET_RENAMED"]


def test_approval_hash_and_exact_diff():
    current = unit_snapshot("47k")
    report = check_snapshot(current, VALUE_RULES, strict=True)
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
    good = unit_snapshot("4.7k")
    repaired_report = check_snapshot(good, VALUE_RULES, strict=True)
    diff = diff_snapshots(current, good)
    assert not verify_result(plan, report, repaired_report, diff)
    assert digest({key: value for key, value in plan.items() if key != "plan_sha256"}) == plan["plan_sha256"]


def test_examples_command_has_no_offline_switch():
    with pytest.raises(SystemExit):
        main(["examples", "--offline", "--out", "runs/invalid"])


def test_cli_paths_and_safe_html(tmp_path):
    snap = unit_snapshot("47k")
    snap["project"]["name"] = "</script><script>bad()</script>"
    src = tmp_path / "test.json"
    src.write_text(json.dumps(snap), encoding="utf-8")
    rules = tmp_path / "rules.yaml"
    rules.write_text("schema_version: 1\nrules:\n  - id: R1-VALUE\n    type: component_value\n    component: R1\n    component_kind: resistor\n    value: {equals: 4700, unit: ohm}\n", encoding="utf-8")
    assert main(["check", "--snapshot", str(src), "--rules", str(rules), "--out", str(src)]) == 2
    html = tmp_path / "result.html"
    assert main(["check", "--snapshot", str(src), "--rules", str(rules), "--out", str(html)]) == 1
    assert "<script>bad()" not in html.read_text("utf-8")
