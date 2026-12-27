from __future__ import annotations

import argparse
import base64
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from .adapters.easyeda import EasyEDAAdapter
from .agent.provider import ENDPOINTS, Provider, parse_candidate, review_candidate
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .repair.planner import digest, make_plan
from .repair.transaction import apply_approved
from .reporting import write_check_markdown, write_diff_markdown, write_html, write_json
from .rules.engine import check_snapshot, load_rules, parse_rules, rules_hash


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


def _safe_outputs(args: argparse.Namespace) -> None:
    inputs = [
        _path(value).resolve()
        for key in ("project", "snapshot", "rules", "base", "head", "plan", "candidate")
        if (value := getattr(args, key, None))
    ]
    project = getattr(args, "project", None)
    for key in ("out", "preview"):
        value = getattr(args, key, None)
        if not value:
            continue
        path = _path(value).resolve()
        if path in inputs or path.suffix.lower() in {".epro2", ".eprj2", ".eprj3", ".esch2", ".epcb2", ".epan2", ".ecfg"}:
            raise HardwareCIError("output conflicts with input or a design file")
        if project and path.is_relative_to(_path(project).resolve().parent):
            raise HardwareCIError("choose an output outside the source project folder")
        if path.exists() and path.is_file() and path.stat().st_nlink > 1:
            raise HardwareCIError("output is a hard link")


def _snapshot_from_args(args: argparse.Namespace, preview: Path | None = None) -> dict[str, Any]:
    if bool(args.snapshot) == bool(args.project):
        raise HardwareCIError("provide exactly one of --snapshot or --project")
    if args.snapshot:
        return _load_snapshot(_path(args.snapshot))
    return _adapter(args).extract(_path(args.project), preview=preview)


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
    parser = argparse.ArgumentParser(
        prog="hardwareci", description="Online EasyEDA hardware checks and semantic diffs"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ui = sub.add_parser("ui", help="review real runs in a local workbench, or export a standalone HTML review")
    ui.add_argument("--runs", type=_path, default=Path("runs"), help="local audit and regression results")
    ui.add_argument("--repair", type=_path, action="append", default=[], help="additional repair output folder")
    ui.add_argument("--project", type=_path, action="append", default=[], help="register an .eprj2, .epro2 or .eprj3 project/folder for PCB rechecks")
    ui.add_argument("--port", type=int, default=8765, help="127.0.0.1 port (0 selects an unused port)")
    ui.add_argument("--open", action="store_true", help="open the local workbench in a browser")
    ui.add_argument("--export", type=_path, help="write a new read-only HTML file instead of serving")
    ui.add_argument("--executable")
    ui.add_argument("--no-mcp", action="store_true", help="do not accept local MCP requests")

    mcp = sub.add_parser("mcp", help="serve scoped design-review tools over MCP stdio")
    mcp.add_argument("--runs", type=_path, default=Path("runs"), help="same local runs directory as hardwareci ui")
    mcp.add_argument("--port", type=int, help="select one workbench if several use the same directory")
    mcp.add_argument("--start-ui", action="store_true", help="start a local review UI on first request if none is running")
    mcp.add_argument("--root", type=_path, default=Path("."), help="repository with public examples for --start-ui")

    examples = sub.add_parser("examples", help="run all real EasyEDA scenario pairs and export the report")
    examples.add_argument("--out", required=True, help="a new output directory")
    examples.add_argument("--executable")

    ddr = sub.add_parser("ddr3", help="fetch and stress-test the pinned 8-layer KiCad reference (not EasyEDA)")
    ddr.add_argument("--out", required=True, help="a new output directory")
    ddr.add_argument("--pair-mm", type=float, default=0.5, help="DQS and CK geometry review threshold")
    ddr.add_argument("--lane-mm", type=float, default=2.5, help="DQ/DM to DQS mean geometry review threshold")

    doctor = sub.add_parser("doctor", help="probe the installed EasyEDA Pro CLI bridge")
    doctor.add_argument("--json", action="store_true", dest="as_json")
    doctor.add_argument("--executable")
    doctor.add_argument("--timeout", type=int, default=30000)

    snapshot = sub.add_parser("snapshot", help="extract a normalized snapshot from a real .eprj3 project")
    snapshot.add_argument("--project", required=True)
    snapshot.add_argument("--out", required=True)
    snapshot.add_argument("--preview", help="also export an original schematic PNG")
    snapshot.add_argument("--executable")
    snapshot.add_argument("--timeout", type=int, default=120000)

    native = sub.add_parser("native-check", help="run and record the installed EDA native DRC result")
    native.add_argument("--project", required=True)
    native.add_argument("--out", required=True)
    native.add_argument("--executable")
    native.add_argument("--timeout", type=int, default=120000)

    pcb = sub.add_parser("pcb-drc", help="run strict native PCB DRC on an isolated .epro2/.eprj2/.eprj3 copy")
    pcb_source = pcb.add_mutually_exclusive_group(required=True)
    pcb_source.add_argument("--project")
    pcb_source.add_argument("--reference", choices=["h618", "usb3", "m2"],
                            help="download pinned public design (usb3/m2 import to a fresh local folder)")
    pcb.add_argument("--pcb", help="PCB document UUID (required for multi-board projects)")
    pcb.add_argument("--out", required=True, help="a new local directory; contains design data")
    pcb.add_argument("--executable")
    pcb.add_argument("--view", action="store_true", help="also read display pads and board outlines")
    pcb.add_argument("--timeout", type=int, default=300000)

    check = sub.add_parser("check", help="run deterministic YAML rules")
    check.add_argument("--strict", action="store_true")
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

    apply_cmd = repair_sub.add_parser(
        "apply", help="apply an approved value-only plan to a new isolated copy and recheck it"
    )
    apply_cmd.add_argument("--project", required=True)
    apply_cmd.add_argument("--plan", required=True)
    apply_cmd.add_argument("--rules", required=True)
    apply_cmd.add_argument(
        "--output", required=True, help="new .../<copy>/<name>.eprj3 path; the parent directory must not exist"
    )
    apply_cmd.add_argument("--approve", required=True, help="full plan_sha256 shown by repair plan")
    apply_cmd.add_argument("--report", required=True)
    apply_cmd.add_argument("--executable")
    apply_cmd.add_argument("--timeout", type=int, default=120000)

    pcb_apply = repair_sub.add_parser("pcb-apply", help="apply a reviewed H618 width plan on a new copy")
    pcb_apply.add_argument("--project", required=True)
    pcb_apply.add_argument("--plan", required=True)
    pcb_apply.add_argument("--approve", required=True, help="full reviewed plan SHA-256")
    pcb_apply.add_argument("--out", required=True, help="new local directory outside the source")
    pcb_apply.add_argument("--executable")
    pcb_apply.add_argument("--timeout", type=int, default=300000)

    agent = sub.add_parser("agent", help="model-backed structured suggestions; never edits an EDA project")
    agent_sub = agent.add_subparsers(dest="agent_command", required=True)
    agent_rules = agent_sub.add_parser(
        "rules", help="ask a configured model for schema-validated rule candidates"
    )
    agent_rules.add_argument("--prompt", required=True)
    agent_rules.add_argument("--snapshot")
    agent_rules.add_argument("--out", required=True)
    agent_rules.add_argument("--provider", choices=ENDPOINTS, required=True)
    agent_rules.add_argument("--share-context", action="store_true", help="include only named targets, part kinds and pin numbers")
    agent_rules.add_argument("--model")
    agent_rules.add_argument("--timeout", type=int, default=60)
    review = agent_sub.add_parser("review", help="inspect a candidate; approve only the exact snapshot and rules")
    review.add_argument("--candidate", required=True)
    review.add_argument("--snapshot", required=True)
    review.add_argument("--approve", help="full review_sha256 shown by the preview")
    review.add_argument("--out", help="new approved rules.yaml; only with --approve")

    bench = agent_sub.add_parser("benchmark", help="run the frozen live evaluation against an online EDA run")
    bench.add_argument("--out", required=True)
    bench.add_argument("--input", help="existing online examples output; otherwise run the examples first")
    bench.add_argument("--live", action="store_true", help="make up to four billed requests per specified provider")
    bench.add_argument("--provider", choices=ENDPOINTS, action="append", default=[])
    bench.add_argument("--timeout", type=int, default=60)
    return parser


def run(args: argparse.Namespace) -> int:
    if args.command == "mcp":
        from .agent.mcp_server import serve

        return serve(args)
    if args.command == "ui":
        from .ui import launch

        return launch(args)
    _safe_outputs(args)
    if args.command == "pcb-drc":
        from .pcb import audit
        from .pcb_references import REFERENCES, prepare

        out = _path(args.out)
        adapter = _adapter(args)
        selected = args.pcb
        if args.reference:
            if args.pcb:
                raise HardwareCIError("--pcb is only for a local --project")
            selected = REFERENCES[args.reference]["pcb"]
            project = prepare(adapter, args.reference, out)
            out = out / "audit"
        else:
            project = _path(args.project)
            if project.suffix.lower() == ".epro2":
                from .inputs import inspect

                out.mkdir(parents=True, exist_ok=False)
                project, boards = inspect(project, out, args.executable)
                available = [b["uuid"] for b in boards]
                if selected is None and len(available) == 1:
                    selected = available[0]
                if selected not in available:
                    raise HardwareCIError("请选择一块有布局的 PCB：--pcb " + " / ".join(available))
                out = out / "audit"
        result, _ = audit(adapter, project, out, selected, view=args.view)
        drc = result["pcb_drc"]
        print(json.dumps({"pcb_drc": drc["status"], "violations": drc["violations"],
                          "ratlines": drc["ratlines"], "pin_check": result["pin_check"]["status"],
                          "plan_sha256": result.get("plan_sha256"), "report": str(out / "report.json")}))
        return result["exit_code"]
    if args.command == "repair" and args.repair_command == "pcb-apply":
        from .repair.pcb import apply_widths

        out = _path(args.out)
        result = apply_widths(_adapter(args), _path(args.project), out,
                              json.loads(_path(args.plan).read_text("utf-8")), args.approve)
        print(json.dumps({"status": result["status"], "reasons": result["reasons"],
                          "violations": result.get("violations"), "report": str(out / "repair.json")}))
        return 0 if result["status"] == "VERIFIED_FIX" else 2
    if args.command == "ddr3":
        try:
            from .ddr3 import run_ddr3
        except ModuleNotFoundError as exc:
            if exc.name not in {"networkx", "sexpdata"}:
                raise
            raise HardwareCIError('install the reference extras: python -m pip install -e ".[ddr3]"') from exc
        result = run_ddr3(_path(args.out), args.pair_mm, args.lane_mm)
        print(result["mode"], f"routes {result['traced']}/{result['signals']},",
              f"variants {result['detected']}/{len(result['variants'])}, native DRC NOT_RUN;",
              _path(args.out) / "index.html")
        return result["exit_code"]
    if args.command == "examples":
        from .examples import run_examples

        data = run_examples(_path(args.out), executable=args.executable)
        print(data["mode"], f"{len(data['cases'])}/{len(data['cases'])} OK", _path(args.out) / "index.html")
        return 0
    if args.command == "doctor":
        result = _adapter(args).probe()
        print(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
            if args.as_json
            else f"{result['status']}: {result.get('version')} ({result['executable']})"
        )
        return 0 if result["status"] == "VERIFIED" else 2
    if args.command == "snapshot":
        snapshot = _adapter(args).extract(
            _path(args.project), preview=_path(args.preview) if args.preview else None
        )
        write_json(_path(args.out), snapshot)
        print(
            json.dumps(
                {
                    "status": "VERIFIED",
                    "out": str(_path(args.out)),
                    "components": len(snapshot.get("components", [])),
                    "pages": snapshot.get("coverage"),
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "native-check":
        snapshot = _adapter(args).extract(_path(args.project))
        native = snapshot.get("evidence", {}).get("native_drc", [])
        check = check_snapshot(snapshot, {"schema_version": 1, "rules": [{"id": "DRC", "type": "native_drc"}]})
        row = check["results"][0]
        result = {
            "schema_version": 1,
            "status": row["status"],
            "project": snapshot["project"],
            "coverage": snapshot["coverage"],
            "native_drc": native,
            "counts": (row["observed"] or {}).get("violations"),
            "evidence": snapshot["evidence"],
        }
        write_json(_path(args.out), result)
        print(json.dumps({"status": row["status"], "counts": result["counts"]}))
        return check["summary"]["exit_code"]
    if args.command == "check":
        out = _path(args.out)
        html = out.suffix.lower() == ".html"
        with tempfile.TemporaryDirectory(prefix="hardwareci-") as temp:
            preview = Path(temp) / "sheet.png" if html and args.project else None
            snapshot = _snapshot_from_args(args, preview)
            report = check_snapshot(snapshot, load_rules(_path(args.rules)), strict=args.strict)
            if html:
                write_html(
                    out,
                    {
                        "mode": "single",
                        "title": snapshot["project"].get("name"),
                        "report": report,
                        "image": base64.b64encode(preview.read_bytes()).decode("ascii") if preview else None,
                        "version": snapshot["source"].get("client_version"),
                        "counts": [len(snapshot["components"]), len(snapshot.get("nets", []))],
                    },
                )
            else:
                _write_check(out, report)
        print(json.dumps(report["summary"], ensure_ascii=False, sort_keys=True))
        return int(report["summary"]["exit_code"])
    if args.command == "diff":
        result = diff_snapshots(_load_snapshot(_path(args.base)), _load_snapshot(_path(args.head)))
        _write_diff(_path(args.out), result)
        print(json.dumps(result["summary"], ensure_ascii=False, sort_keys=True))
        return 0 if result["comparable"] else 2
    if args.command == "repair" and args.repair_command == "plan":
        snapshot = _snapshot_from_args(args)
        report = check_snapshot(snapshot, load_rules(_path(args.rules)), strict=True)
        plan = make_plan(snapshot, report)
        write_json(_path(args.out), plan)
        print(
            json.dumps(
                {
                    "status": plan["status"],
                    "plan_sha256": plan["plan_sha256"],
                    "expected_diff": plan["expected_diff"],
                },
                ensure_ascii=False,
            )
        )
        return 0 if plan["operations"] else 2
    if args.command == "repair" and args.repair_command == "apply":
        result = apply_approved(
            _adapter(args),
            _path(args.project),
            _path(args.output),
            _path(args.report),
            load_rules(_path(args.rules)),
            json.loads(_path(args.plan).read_text("utf-8")),
            args.approve,
        )
        print(json.dumps({"status": result["status"], "report": args.report, "reasons": result["reasons"]}))
        return 0 if result["status"] == "VERIFIED_FIX" else 2
    if args.command == "agent" and args.agent_command == "benchmark":
        from .agent.benchmark import benchmark

        result = benchmark(_path(args.out), args.provider, input_dir=_path(args.input) if args.input else None, live=args.live, timeout=args.timeout)
        print(json.dumps({"mode": result["mode"], "live_passed": result["live_passed"], "out": args.out}))
        return 0 if len(result["live_passed"]) == len(args.provider) else 2
    if args.command == "agent" and args.agent_command == "rules":
        snapshot = _load_snapshot(_path(args.snapshot)) if args.snapshot else None
        destination = _path(args.out)
        if destination.exists() or destination.is_symlink():
            raise HardwareCIError("choose a new file for the model candidate")
        if args.share_context and not snapshot:
            raise HardwareCIError("--share-context requires --snapshot")
        destination.parent.mkdir(parents=True, exist_ok=True)
        provider = Provider(args.provider, model=args.model, timeout=args.timeout)
        if args.share_context:
            from .agent import intent

            task = intent.prepare(args.prompt, snapshot, "agent")
            reply = provider.generate_rules(task["content"])
            rules_document, _ = intent.generate(task, reply.pop("text"), None, snapshot)
        else:
            reply = provider.generate_rules(args.prompt)
            rules_document = parse_candidate(reply.pop("text"), snapshot)
        rules_document["_ai"] = reply
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(rules_document, stream, ensure_ascii=False, indent=2, allow_nan=False)
        print(
            json.dumps(
                {
                    "status": "CANDIDATE",
                    "out": args.out,
                    "provider": reply["provider"],
                    "targets_checked": bool(snapshot),
                    "approval_required": True,
                    "rules": len(rules_document["rules"]),
                }
            )
        )
        return 0
    if args.command == "agent" and args.agent_command == "review":
        snapshot = _load_snapshot(_path(args.snapshot))
        candidate = parse_rules(_path(args.candidate).read_text("utf-8-sig"))
        rules = review_candidate(candidate, snapshot)
        result = {"snapshot_sha256": digest(snapshot), "rules_sha256": rules_hash(rules)}
        approval = digest(result)
        if args.approve is None and not args.out:
            print(json.dumps({**result, "candidate": rules, "review_sha256": approval}, ensure_ascii=False))
            return 0
        if args.approve != approval or not args.out:
            raise HardwareCIError("use --out with the full review_sha256 from the preview")
        path = _path(args.out)
        if path.suffix.lower() not in {".yaml", ".yml"}:
            raise HardwareCIError("expected a new .yaml rules file")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            yaml.safe_dump(rules, stream, allow_unicode=True, sort_keys=False)
        print(json.dumps({**result, "status": "APPROVED", "out": args.out}))
        return 0
    raise HardwareCIError("unsupported command")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (HardwareCIError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
