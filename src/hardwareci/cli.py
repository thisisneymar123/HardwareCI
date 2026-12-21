from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from .agent.provider import AnthropicCompatibleProvider
from .adapters.easyeda import EasyEDAAdapter
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .repair.planner import make_plan
from .reporting import write_check_markdown, write_diff_markdown, write_json
from .rules.engine import check_snapshot, load_rules


def _path(value: str) -> Path:
    return Path(value).expanduser()


def _adapter(args: argparse.Namespace) -> EasyEDAAdapter:
    return EasyEDAAdapter(getattr(args, "executable", None), timeout=int(getattr(args, "timeout", 120000)))


def _load_snapshot(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HardwareCIError(f"invalid snapshot JSON {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise HardwareCIError(f"unsupported snapshot schema: {path}")
    return value


def _plan_hash(plan: dict[str, Any]) -> str:
    unsigned = {key: value for key, value in plan.items() if key != "plan_sha256"}
    return hashlib.sha256(json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _clone_isolated_project(source: Path, destination: Path) -> Path:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if not source.exists() or source.suffix.lower() != ".eprj3":
        raise HardwareCIError(f"source project is not an .eprj3 file: {source}")
    if destination.suffix.lower() != ".eprj3":
        raise HardwareCIError("--output must end in .eprj3; its parent directory must not already exist")
    if destination.exists() or destination.parent.exists():
        raise HardwareCIError(f"repair output directory must not already exist: {destination.parent}")
    destination.parent.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source.parent, destination.parent, dirs_exist_ok=True)
    copied_index = destination.parent / source.name
    if not copied_index.exists():
        raise HardwareCIError(f"copied project index missing: {copied_index}")
    if copied_index != destination:
        copied_index.replace(destination)
    return destination


def _blocking_rule_ids(report: dict[str, Any]) -> set[str]:
    return {
        str(result.get("rule_id"))
        for result in report.get("results", [])
        if result.get("status") in {"UNKNOWN", "ERROR"} or (result.get("status") == "FAIL" and result.get("severity", "error") == "error")
    }


def _verify_repair(base_snapshot: dict[str, Any], base_report: dict[str, Any], repaired_snapshot: dict[str, Any], repaired_report: dict[str, Any], plan: dict[str, Any], diff: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    operations = plan.get("operations") or []
    target_refdes = {str((op.get("target") or {}).get("refdes")) for op in operations}
    linked_rule_ids = {str(rule_id) for op in operations for rule_id in (op.get("linked_rule_ids") or [])}
    statuses = {str(item.get("rule_id")): item.get("status") for item in repaired_report.get("results", [])}
    for rule_id in sorted(linked_rule_ids):
        if statuses.get(rule_id) != "PASS":
            reasons.append(f"target rule did not pass after reopen: {rule_id}={statuses.get(rule_id)}")
    base_blocking = _blocking_rule_ids(base_report)
    repaired_blocking = _blocking_rule_ids(repaired_report)
    unexpected = repaired_blocking - base_blocking
    if unexpected:
        reasons.append(f"new blocking rules appeared: {sorted(unexpected)}")
    base_statuses = {str(item.get("rule_id")): item.get("status") for item in base_report.get("results", [])}
    for rule_id, status in base_statuses.items():
        if status == "PASS" and statuses.get(rule_id) != "PASS":
            reasons.append(f"previous PASS regressed: {rule_id}={statuses.get(rule_id)}")
    unexpected_events = []
    for event in diff.get("events", []):
        if event.get("type") == "COMPONENT_VALUE_CHANGED" and str(event.get("refdes")) in target_refdes:
            continue
        unexpected_events.append(event.get("type"))
    if unexpected_events:
        reasons.append(f"unexpected semantic changes: {sorted(unexpected_events)}")
    if not diff.get("comparable"):
        reasons.append("base and repaired snapshots are not comparable")
    if not operations:
        reasons.append("repair plan contains no operations")
    return not reasons, reasons


def _snapshot_from_args(args: argparse.Namespace) -> dict[str, Any]:
    if bool(args.snapshot) == bool(args.project):
        raise HardwareCIError("provide exactly one of --snapshot or --project")
    if args.snapshot:
        return _load_snapshot(_path(args.snapshot))
    return _adapter(args).extract(_path(args.project))


def _write_check(out: Path, report: dict[str, Any]) -> None:
    if out.suffix.lower() == ".json":
        write_json(out, report)
        return
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "report.json", report)
    write_check_markdown(out / "report.md", report)


def _write_diff(out: Path, diff: dict[str, Any]) -> None:
    if out.suffix.lower() == ".json":
        write_json(out, diff)
        return
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "diff.json", diff)
    write_diff_markdown(out / "diff.md", diff)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hardwareci", description="Deterministic checks and semantic diffs for EasyEDA Pro")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="probe the installed EasyEDA Pro CLI bridge")
    doctor.add_argument("--json", action="store_true", dest="as_json")
    doctor.add_argument("--executable")
    doctor.add_argument("--timeout", type=int, default=30000)

    snapshot = sub.add_parser("snapshot", help="extract a normalized snapshot from a real .eprj3 project")
    snapshot.add_argument("--project", required=True)
    snapshot.add_argument("--out", required=True)
    snapshot.add_argument("--executable")
    snapshot.add_argument("--timeout", type=int, default=120000)

    native = sub.add_parser("native-check", help="run and record the installed EDA native DRC result")
    native.add_argument("--project", required=True)
    native.add_argument("--out", required=True)
    native.add_argument("--executable")
    native.add_argument("--timeout", type=int, default=120000)

    check = sub.add_parser("check", help="run deterministic YAML rules")
    check.add_argument("--snapshot")
    check.add_argument("--project")
    check.add_argument("--rules", required=True)
    check.add_argument("--out", required=True)
    check.add_argument("--executable")
    check.add_argument("--timeout", type=int, default=120000)

    diff = sub.add_parser("diff", help="semantic diff of two snapshots")
    diff.add_argument("--base", required=True)
    diff.add_argument("--head", required=True)
    diff.add_argument("--out", required=True)

    repair = sub.add_parser("repair", help="generate approval-bound dry-run repair plans")
    repair_sub = repair.add_subparsers(dest="repair_command", required=True)
    plan = repair_sub.add_parser("plan", help="create a dry-run plan; never writes an EDA project")
    plan.add_argument("--snapshot")
    plan.add_argument("--project")
    plan.add_argument("--rules", required=True)
    plan.add_argument("--out", required=True)
    plan.add_argument("--executable")
    plan.add_argument("--timeout", type=int, default=120000)

    apply_cmd = repair_sub.add_parser("apply", help="apply an approved value-only plan to a new isolated copy and recheck it")
    apply_cmd.add_argument("--project", required=True)
    apply_cmd.add_argument("--plan", required=True)
    apply_cmd.add_argument("--rules", required=True)
    apply_cmd.add_argument("--output", required=True, help="new .../<copy>/<name>.eprj3 path; the parent directory must not exist")
    apply_cmd.add_argument("--approve", required=True, help="exact plan_id shown by repair plan")
    apply_cmd.add_argument("--report", required=True)
    apply_cmd.add_argument("--executable")
    apply_cmd.add_argument("--timeout", type=int, default=120000)

    agent = sub.add_parser("agent", help="model-backed structured suggestions; never edits an EDA project")
    agent_sub = agent.add_subparsers(dest="agent_command", required=True)
    agent_rules = agent_sub.add_parser("rules", help="ask a configured model for schema-validated rule candidates")
    agent_rules.add_argument("--prompt", required=True)
    agent_rules.add_argument("--snapshot")
    agent_rules.add_argument("--out", required=True)
    agent_rules.add_argument("--base-url")
    agent_rules.add_argument("--model")
    agent_rules.add_argument("--timeout", type=int, default=60)

    return parser


def run(args: argparse.Namespace) -> int:
    if args.command == "doctor":
        result = _adapter(args).probe()
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) if args.as_json else f"{result['status']}: {result.get('version')} ({result['executable']})")
        return 0 if result["status"] == "VERIFIED" else 2
    if args.command == "snapshot":
        snapshot = _adapter(args).extract(_path(args.project))
        write_json(_path(args.out), snapshot)
        print(json.dumps({"status": "VERIFIED", "out": str(_path(args.out)), "components": len(snapshot.get("components", [])), "pages": snapshot.get("coverage")}, ensure_ascii=False))
        return 0
    if args.command == "native-check":
        snapshot = _adapter(args).extract(_path(args.project))
        native = snapshot.get("evidence", {}).get("native_drc", [])
        violations = [violation for page in native if isinstance(page, dict) for violation in (page.get("violations") or [])]
        counts = {level: sum(1 for violation in violations if isinstance(violation, dict) and violation.get("type") == level) for level in ("fatalError", "error", "warn")}
        result = {"schema_version": 1, "project": snapshot.get("project"), "coverage": snapshot.get("coverage"), "native_drc": native, "counts": counts, "limitations": ["Warnings are reported separately; this command does not claim manufacturing safety."]}
        write_json(_path(args.out), result)
        print(json.dumps({"status": "VERIFIED", "out": str(_path(args.out)), "counts": counts}, ensure_ascii=False))
        return 0
    if args.command == "check":
        snapshot = _snapshot_from_args(args)
        report = check_snapshot(snapshot, load_rules(_path(args.rules)))
        _write_check(_path(args.out), report)
        print(json.dumps(report["summary"], ensure_ascii=False, sort_keys=True))
        return int(report["summary"]["exit_code"])
    if args.command == "diff":
        result = diff_snapshots(_load_snapshot(_path(args.base)), _load_snapshot(_path(args.head)))
        _write_diff(_path(args.out), result)
        print(json.dumps(result["summary"], ensure_ascii=False, sort_keys=True))
        return 0 if result["comparable"] else 2
    if args.command == "repair" and args.repair_command == "plan":
        snapshot = _snapshot_from_args(args)
        report = check_snapshot(snapshot, load_rules(_path(args.rules)))
        plan = make_plan(snapshot, report)
        write_json(_path(args.out), plan)
        print(json.dumps({"status": plan["status"], "operations": len(plan["operations"]), "requires_approval": True}, ensure_ascii=False))
        return 0
    if args.command == "repair" and args.repair_command == "apply":
        source = _path(args.project).resolve()
        plan_path = _path(args.plan).resolve()
        rules_path = _path(args.rules).resolve()
        output = _path(args.output).resolve()
        report_path = _path(args.report).resolve()
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HardwareCIError(f"invalid repair plan {plan_path}: {exc}") from exc
        if not isinstance(plan, dict) or plan.get("schema_version") != 1:
            raise HardwareCIError("unsupported repair plan schema")
        if plan.get("status") != "DRY_RUN_ONLY" or plan.get("requires_approval") is not True:
            raise HardwareCIError("only an approval-required DRY_RUN_ONLY plan can be applied")
        if str(args.approve) != str(plan.get("plan_id")):
            raise HardwareCIError("--approve must exactly match plan_id")
        if plan.get("plan_sha256") and plan.get("plan_sha256") != _plan_hash(plan):
            raise HardwareCIError("repair plan hash mismatch; regenerate the plan")
        base_snapshot = _adapter(args).extract(source)
        if plan.get("base_project_hash") != base_snapshot.get("source", {}).get("project_sha256"):
            raise HardwareCIError("repair plan is stale: base project hash changed")
        rules = load_rules(rules_path)
        base_report = check_snapshot(base_snapshot, rules)
        isolated = _clone_isolated_project(source, output)
        adapter = _adapter(args)
        mutation_results = []
        try:
            for operation in plan.get("operations") or []:
                mutation_results.append(adapter.apply_operation(isolated, operation))
            repaired_snapshot = adapter.extract(isolated)
            repaired_report = check_snapshot(repaired_snapshot, rules)
            diff = diff_snapshots(base_snapshot, repaired_snapshot)
            verified, reasons = _verify_repair(base_snapshot, base_report, repaired_snapshot, repaired_report, plan, diff)
        except HardwareCIError as exc:
            repaired_snapshot = None
            repaired_report = None
            diff = None
            verified = False
            reasons = [str(exc)]
        source_hash_after = _adapter(args).extract(source).get("source", {}).get("project_sha256")
        result = {
            "schema_version": 1,
            "status": "VERIFIED_FIX" if verified and source_hash_after == base_snapshot.get("source", {}).get("project_sha256") else "REPAIR_FAILED",
            "plan_id": plan.get("plan_id"),
            "source_project": str(source),
            "isolated_project": str(isolated),
            "source_hash_before": base_snapshot.get("source", {}).get("project_sha256"),
            "source_hash_after": source_hash_after,
            "original_check": base_report,
            "repaired_check": repaired_report,
            "diff": diff,
            "mutation_results": mutation_results,
            "reasons": reasons if verified else reasons + ([] if source_hash_after == base_snapshot.get("source", {}).get("project_sha256") else ["source project hash changed"]),
        }
        write_json(report_path, result)
        print(json.dumps({"status": result["status"], "report": str(report_path), "isolated_project": str(isolated)}, ensure_ascii=False))
        return 0 if result["status"] == "VERIFIED_FIX" else 2
    if args.command == "agent" and args.agent_command == "rules":
        summary = None
        if args.snapshot:
            snapshot = _load_snapshot(_path(args.snapshot))
            summary = {
                "project": snapshot.get("project"),
                "coverage": snapshot.get("coverage"),
                "components": [
                    {"refdes": component.get("refdes"), "kind": component.get("kind"), "value": component.get("value_raw"), "pins": component.get("pins")}
                    for component in snapshot.get("components", [])
                ],
                "nets": snapshot.get("nets"),
            }
        provider = AnthropicCompatibleProvider(base_url=args.base_url, model=args.model, timeout=args.timeout)
        generated = provider.generate_rules(args.prompt, summary)
        rules_document = dict(generated["rules"])
        rules_document["_ai"] = {key: generated[key] for key in ("provider", "model", "latency_ms", "response_sha256")}
        write_json(_path(args.out), rules_document)
        print(json.dumps({"status": "VERIFIED_SCHEMA", "out": str(_path(args.out)), "provider": generated["provider"], "model": generated["model"], "rules": len(generated["rules"].get("rules", []))}, ensure_ascii=False))
        return 0
    raise HardwareCIError("unsupported command")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except HardwareCIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
