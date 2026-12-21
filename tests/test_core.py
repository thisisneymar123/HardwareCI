from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hardwareci.diff.engine import diff_snapshots
from hardwareci.errors import RuleConfigError
from hardwareci.ir.normalize import parse_value
from hardwareci.repair.planner import make_plan
from hardwareci.rules.engine import check_snapshot, validate_rules_document


def snapshot(value: str = "4.7k") -> dict:
    return {
        "schema_version": 1,
        "project": {"name": "fixture", "board_id": "board-1"},
        "source": {"project_sha256": "a" * 64},
        "coverage": {"complete": True, "pages_expected": 1, "pages_loaded": 1, "unresolved": []},
        "components": [
            {
                "key": "board-1:R1",
                "refdes": "R1",
                "kind": "resistor",
                "value_raw": value,
                "value_si": parse_value(value, "resistor")[0],
                "value_unit": "ohm",
                "pins": [
                    {"number": "1", "net_id": "name:3V3", "net_name": "3V3"},
                    {"number": "2", "net_id": "name:I2C_SDA", "net_name": "I2C_SDA"},
                ],
            },
            {
                "key": "board-1:U1",
                "refdes": "U1",
                "kind": "ic",
                "value_raw": "MCU",
                "value_si": None,
                "value_unit": None,
                "pins": [
                    {"number": "8", "net_id": "name:I2C_SDA", "net_name": "I2C_SDA"},
                    {"number": "9", "net_id": "name:I2C_SCL", "net_name": "I2C_SCL"},
                ],
            },
        ],
        "nets": [
            {"id": "name:3V3", "name": "3V3", "endpoints": [{"component": "board-1:R1", "pin": "1"}]},
            {
                "id": "name:I2C_SDA",
                "name": "I2C_SDA",
                "endpoints": [{"component": "board-1:R1", "pin": "2"}, {"component": "board-1:U1", "pin": "8"}],
            },
            {"id": "name:I2C_SCL", "name": "I2C_SCL", "endpoints": [{"component": "board-1:U1", "pin": "9"}]},
        ],
    }


class CoreTests(unittest.TestCase):
    def test_parse_units(self):
        self.assertEqual(parse_value("4k7", "resistor"), (4700.0, "ohm"))
        self.assertEqual(parse_value("4.7kΩ", "resistor"), (4700.0, "ohm"))
        self.assertEqual(parse_value("100nF", "capacitor"), (1e-7, "farad"))
        self.assertEqual(parse_value("0.1uF", "capacitor"), (1e-7, "farad"))
        self.assertIsNone(parse_value("not-a-value", "resistor"))

    def test_rules_pass_and_fail(self):
        rules = {
            "schema_version": 1,
            "rules": [
                {
                    "id": "R1-VALUE",
                    "type": "component_value",
                    "component": "R1",
                    "component_kind": "resistor",
                    "value": {"equals": 4700, "unit": "ohm"},
                },
                {"id": "SDA", "type": "pin_connected_to", "component": "U1", "pin": "8", "net": "I2C_SDA"},
                {
                    "id": "PULLUP",
                    "type": "passive_between",
                    "component_kind": "resistor",
                    "nets": ["I2C_SDA", "3V3"],
                    "min_count": 1,
                    "value": {"min": 2200, "max": 10000, "unit": "ohm"},
                },
            ],
        }
        report = check_snapshot(snapshot(), rules)
        self.assertEqual(report["summary"]["exit_code"], 0)
        bad = snapshot("47k")
        bad_report = check_snapshot(bad, rules)
        statuses = {item["rule_id"]: item["status"] for item in bad_report["results"]}
        self.assertEqual(statuses["R1-VALUE"], "FAIL")
        self.assertEqual(bad_report["summary"]["exit_code"], 1)

    def test_incomplete_is_unknown(self):
        current = snapshot()
        current["coverage"]["complete"] = False
        report = check_snapshot(
            current,
            {
                "schema_version": 1,
                "rules": [
                    {
                        "id": "R",
                        "type": "component_value",
                        "component": "R1",
                        "value": {"equals": 4700, "unit": "ohm"},
                    }
                ],
            },
        )
        self.assertEqual(report["results"][0]["status"], "UNKNOWN")
        self.assertEqual(report["summary"]["exit_code"], 2)

    def test_diff_ignores_formatting_but_detects_value_and_pin(self):
        base = snapshot("4.7k")
        head = copy.deepcopy(base)
        head["components"][0]["value_raw"] = "4700"
        self.assertEqual(diff_snapshots(base, head)["events"], [])
        head["components"][0]["value_raw"] = "47k"
        head["components"][0]["value_si"] = 47000.0
        head["components"][1]["pins"][0]["net_id"] = "name:I2C_SCL"
        head["components"][1]["pins"][0]["net_name"] = "I2C_SCL"
        events = diff_snapshots(base, head)["events"]
        self.assertEqual(
            {event["type"] for event in events},
            {"COMPONENT_VALUE_CHANGED", "PIN_CONNECTION_CHANGED", "NET_ENDPOINTS_CHANGED"},
        )

    def test_repair_plan_is_dry_run(self):
        current = snapshot("47k")
        current["components"][0].update(
            device_name="HC_Resistor",
            device_id="generic",
            value_policy="generic-ohm-v1",
            fixed_part=False,
            unique_id="resistor-1",
            page_id="p1",
        )
        rules = {
            "schema_version": 1,
            "rules": [
                {
                    "id": "R1-VALUE",
                    "type": "component_value",
                    "component": "R1",
                    "value": {"equals": 4700, "unit": "ohm"},
                }
            ],
        }
        report = check_snapshot(current, rules)
        plan = make_plan(current, report)
        self.assertEqual(plan["status"], "DRY_RUN_ONLY")
        self.assertTrue(plan["requires_approval"])
        self.assertEqual(plan["operations"][0]["op"], "set_component_value")
        self.assertEqual(len(plan["plan_sha256"]), 64)

    def test_diff_matches_copied_projects_by_refdes(self):
        base = snapshot("4.7k")
        head = copy.deepcopy(base)
        for component in head["components"]:
            component["key"] = component["key"].replace("board-1", "copied-project")
        for net in head["nets"]:
            for endpoint in net["endpoints"]:
                endpoint["component"] = endpoint["component"].replace("board-1", "copied-project")
        head["components"][0]["value_raw"] = "47k"
        head["components"][0]["value_si"] = 47000.0
        result = diff_snapshots(base, head)
        self.assertEqual([event["type"] for event in result["events"]], ["COMPONENT_VALUE_CHANGED"])

    def test_native_drc_warning_can_be_explicitly_allowed(self):
        current = snapshot()
        current["evidence"] = {
            "native_drc": [{"page_id": "p1", "violations": [{"type": "warn", "rule": "OBJECTOUTSIDESHEET"}]}]
        }
        strict = check_snapshot(current, {"schema_version": 1, "rules": [{"id": "DRC", "type": "native_drc"}]})
        allowed = check_snapshot(
            current,
            {"schema_version": 1, "rules": [{"id": "DRC", "type": "native_drc", "allow_warnings": True}]},
        )
        self.assertEqual(strict["results"][0]["status"], "FAIL")
        self.assertEqual(allowed["results"][0]["status"], "PASS")

    def test_rules_document_validation_rejects_duplicate_ids(self):
        with self.assertRaises(RuleConfigError, msg="duplicate id"):
            validate_rules_document({"schema_version": 1, "rules": [{"id": "same", "type": "native_drc"}] * 2})


@unittest.skipUnless(
    os.environ.get("HARDWARECI_EDA_PROJECT"), "set HARDWARECI_EDA_PROJECT for a real EDA smoke test"
)
class RealEDASmokeTest(unittest.TestCase):
    def test_snapshot_command(self):
        project = Path(os.environ["HARDWARECI_EDA_PROJECT"]).resolve()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = Path(folder.name) / "hardwareci-smoke-snapshot.json"
        result = subprocess.run(
            [sys.executable, "-m", "hardwareci", "snapshot", "--project", str(project), "--out", str(out)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(data["coverage"]["pages_loaded"] >= 1)
