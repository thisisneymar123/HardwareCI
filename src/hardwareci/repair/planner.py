"""Dry-run repair plan generation; no EDA write operation is implemented yet."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def make_plan(snapshot: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    operations: list[dict[str, Any]] = []
    components = {c.get("key"): c for c in snapshot.get("components") or []}
    for result in report.get("results", []):
        if result.get("status") != "FAIL" or result.get("rule_id") is None:
            continue
        expected = result.get("expected") or {}
        if expected.get("component") is None or result.get("rule_id") is None:
            continue
        matches = [c for c in snapshot.get("components") or [] if c.get("refdes") == expected.get("component")]
        value = expected.get("value") or {}
        if len(matches) != 1 or "equals" not in value:
            continue
        component = matches[0]
        operations.append({
            "op": "set_component_value",
            "target": {"refdes": component.get("refdes"), "component_id": component.get("key"), "page_id": component.get("page_id")},
            "precondition": {"kind": component.get("kind"), "value_raw": component.get("value_raw"), "value_si": component.get("value_si"), "unit": component.get("value_unit")},
            "new_value": {"value_si": float(value["equals"]), "unit": value.get("unit")},
            "reason": f"rule {result['rule_id']} failed",
            "linked_rule_ids": [result["rule_id"]],
        })
    plan = {
        "schema_version": 1,
        "plan_id": "plan-" + hashlib.sha256(json.dumps(operations, sort_keys=True).encode()).hexdigest()[:12],
        "base_project_hash": snapshot.get("source", {}).get("project_sha256"),
        "scope": {"board": snapshot.get("project", {}).get("board_id")},
        "operations": operations,
        "requires_approval": True,
        "status": "DRY_RUN_ONLY",
        "limitations": ["Only set_component_value is allow-listed; apply always uses an isolated project copy and rechecks the full rule set."],
    }
    plan["plan_sha256"] = hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return plan
