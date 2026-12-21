"""Only propose one unambiguous generic resistor substitution at a time."""

from __future__ import annotations

import hashlib
import json
import re

from ..ir.normalize import covered, parse_value


def digest(data: dict) -> str:
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _proposal(snapshot: dict, report: dict) -> list[dict]:
    if (
        not covered(snapshot)
        or snapshot["coverage"]["pages_expected"] != 1
        or report["summary"]["exit_code"] == 2
    ):
        return []
    candidates = []
    for result in report["results"]:
        if result["type"] != "component_value" or result["status"] != "FAIL":
            continue
        expected = result["expected"]
        value = expected["value"]
        if value["unit"] != "ohm" or "equals" not in value:
            continue
        matches = [c for c in snapshot["components"] if c["refdes"] == expected["component"]]
        if len(matches) != 1:
            return []
        c = matches[0]
        if not (
            c.get("kind") == "resistor"
            and c.get("device_name") == "HC_Resistor"
            and c.get("value_policy") == "generic-ohm-v1"
            and c.get("fixed_part") is False
            and all(c.get(k) for k in ("unique_id", "device_id", "page_id", "key"))
            and re.fullmatch(r"R[1-9][0-9]*", c["refdes"])
        ):
            return []
        new = float(value["equals"])
        raw = f"{new / 1000:g}k" if new >= 1000 else f"{new:g}"
        if parse_value(raw, "resistor") != (new, "ohm") or new <= 0:
            return []
        candidates.append(
            {
                "op": "set_component_value",
                "target": {"refdes": c["refdes"], "component_id": c["key"], "page_id": c["page_id"]},
                "precondition": {
                    k: c[k]
                    for k in ("unique_id", "device_id", "page_id", "value_raw", "value_si", "value_unit")
                },
                "new_value": {"raw": raw, "value_si": new, "unit": "ohm"},
                "linked_rule_ids": [result["rule_id"]],
            }
        )
    return candidates if len(candidates) == 1 else []


def make_plan(snapshot: dict, report: dict) -> dict:
    operations = _proposal(snapshot, report)
    expected = []
    if operations:
        op = operations[0]
        pre, target, new = op["precondition"], op["target"], op["new_value"]
        expected.append(
            {
                "type": "COMPONENT_VALUE_CHANGED",
                "object": f"{target['refdes']}@{target['page_id']}",
                "refdes": target["refdes"],
                "before": {"raw": pre["value_raw"], "si": pre["value_si"], "unit": "ohm"},
                "after": {"raw": new["raw"], "si": new["value_si"], "unit": "ohm"},
            }
        )
    plan = {
        "schema_version": 1,
        "base_project_hash": snapshot["source"]["project_sha256"],
        "rules_sha256": report["rules_sha256"],
        "scope": {"board": snapshot["project"].get("board_id")},
        "operations": operations,
        "expected_diff": expected,
        "requires_approval": True,
        "status": "DRY_RUN_ONLY" if operations else "BLOCKED",
    }
    plan["plan_id"] = "plan-" + digest(plan)[:12]
    plan["plan_sha256"] = digest(plan)
    return plan
