from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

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
    raise HardwareCIError("unsupported command")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except HardwareCIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
