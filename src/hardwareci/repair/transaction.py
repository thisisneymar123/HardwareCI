"""An approval is valid for one exact plan, source state and rule set."""

from __future__ import annotations

import json
from pathlib import Path

from ..diff.engine import diff_snapshots
from ..errors import HardwareCIError
from ..ir.normalize import copy_design, project_sha256
from ..rules.engine import check_snapshot
from .planner import digest, make_plan


def verify_approval(plan: dict, approval: str, expected: dict) -> None:
    if not isinstance(plan, dict) or not isinstance(approval, str) or not approval:
        raise HardwareCIError("missing repair approval")
    unsigned = {k: v for k, v in plan.items() if k != "plan_sha256"}
    if digest(unsigned) != approval or approval != plan.get("plan_sha256"):
        raise HardwareCIError("--approve must match the full plan_sha256; review and regenerate the plan")
    if (
        plan != expected
        or plan["status"] != "DRY_RUN_ONLY"
        or len(plan["operations"]) != 1
        or plan["operations"][0]["op"] != "set_component_value"
    ):
        raise HardwareCIError("stale, ambiguous or unsupported plan; no changes applied")


def verify_result(plan: dict, before: dict, after: dict, diff: dict) -> list[str]:
    reasons = []
    if not diff["comparable"] or diff["events"] != plan["expected_diff"]:
        reasons.append("observed diff is not exactly the approved change")
    targets = set(plan["operations"][0]["linked_rule_ids"])
    statuses = {r["rule_id"]: r["status"] for r in after["results"]}
    for row in before["results"]:
        rule_id = row["rule_id"]
        if (row["status"] == "PASS" or rule_id in targets) and statuses.get(rule_id) != "PASS":
            reasons.append("failed or regressed after reopening: " + rule_id)
    if not targets.issubset(statuses) or after["summary"]["exit_code"] == 2:
        reasons.append("incomplete verification after reopening")
    return reasons


def apply_approved(
    adapter, source: Path, output: Path, report: Path, rules: dict, plan: dict, approval: str
) -> dict:
    source, output, report = (p.absolute() for p in (source, output, report))
    if (
        output.suffix.lower() != ".eprj3"
        or output.parent.exists()
        or output.is_symlink()
        or output.resolve().is_relative_to(source.parent.resolve())
    ):
        raise HardwareCIError("output must be in a new folder outside the source")
    if (
        report.suffix.lower() != ".json"
        or report.exists()
        or report.is_symlink()
        or any(report.resolve().is_relative_to(p.parent.resolve()) for p in (source, output))
    ):
        raise HardwareCIError("use a new .json report outside both projects")
    if not isinstance(plan, dict) or plan.get("base_project_hash") != project_sha256(source):
        raise HardwareCIError("invalid plan or source changed")
    original = adapter.extract(source)
    before = check_snapshot(original, rules, strict=True)
    verify_approval(plan, approval, make_plan(original, before))
    native = {"schema_version": 1, "rules": [{"id": "DRC", "type": "native_drc"}]}
    if check_snapshot(original, native)["summary"]["exit_code"] != 0:
        raise HardwareCIError("source has missing or failed native DRC")
    # Reserve the report before any persistent copy or write. Never truncate an existing file.
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("x", encoding="utf-8", newline="\n") as stream:
        result = {
            "schema_version": 1,
            "status": "REPAIR_FAILED",
            "plan_sha256": approval,
            "source_project": source.name,
            "isolated_project": output.name,
            "source_hash_before": plan["base_project_hash"],
            "original_check": before,
            "reasons": [],
        }
        try:
            clone = copy_design(source, output.parent / source.name)
            if project_sha256(clone) != plan["base_project_hash"]:
                raise HardwareCIError("isolated copy is not identical")
            if clone != output:
                clone.rename(output)
            result["mutation"] = adapter.apply_operation(output, plan["operations"][0])
            repaired = adapter.extract(output)
            result["reopen"] = repaired["evidence"]
            result["repaired_check"] = check_snapshot(repaired, rules, strict=True)
            result["diff"] = diff_snapshots(original, repaired)
            result["reasons"].extend(verify_result(plan, before, result["repaired_check"], result["diff"]))
            if check_snapshot(repaired, native)["summary"]["exit_code"] != 0:
                raise HardwareCIError("missing or failed native DRC after repair")
        except (HardwareCIError, OSError, ValueError, KeyError, TypeError) as exc:
            result["reasons"].append(str(exc))
        try:
            result["source_hash_after"] = project_sha256(source)
            if result["source_hash_after"] != plan["base_project_hash"]:
                result["reasons"].append("source project hash changed")
        except (HardwareCIError, OSError) as exc:
            result["reasons"].append(f"source verification failed: {exc}")
        if not result["reasons"]:
            result["status"] = "VERIFIED_FIX"
        json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")
    return result
