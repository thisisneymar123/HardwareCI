"""Strict regression gate shared by the real EDA run and the offline replay."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from .adapters.easyeda import EasyEDAAdapter
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .ir.normalize import project_sha256
from .repair.planner import make_plan
from .reporting import write_check_markdown, write_diff_markdown, write_json
from .rules.engine import check_snapshot, load_rules

CASES = ("01-i2c-pullup", "02-resistor-regression", "03-interface-pinmap", "04-esp32-c3-carrier")
EVIDENCE = Path("docs/evidence/m45")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise HardwareCIError(message)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text("utf-8"))


def event_key(event: dict) -> str:
    kind = event["type"]
    ref, _, page = event["object"].partition("@")
    if kind == "PIN_CONNECTION_CHANGED":
        ref += "." + page.split(".")[-1] + ":" + event["before"] + ">" + event["after"]
    elif kind == "COMPONENT_VALUE_CHANGED":
        ref += ":" + event["before"]["raw"] + ">" + event["after"]["raw"]
    return kind + ":" + ref


def assert_case(report: dict, expected: dict, variant: str) -> None:
    spec = expected[variant]
    goal = {rule: status for status in ("FAIL", "UNKNOWN") for rule in spec.get(status.lower(), [])}
    observed = {r["rule_id"]: r["status"] for r in report["results"] if r["status"] != "PASS"}
    require(
        len(report["results"]) == expected["rule_count"]
        and observed == goal
        and report["summary"]["exit_code"] == spec["exit_code"],
        f"{expected['title']} {variant}: expected {goal}, got {observed} / {report['summary']}",
    )
    require(
        any(
            r["type"] == "native_drc" and r["status"] == "PASS" and not r["expected"].get("allow_warnings")
            for r in report["results"]
        ),
        "missing strict native DRC",
    )


def _snapshot(adapter, name: str, variant: str, destination: Path, root: Path) -> tuple[dict, bytes]:
    index = Path("examples") / name / variant / f"hardwareci-{name}-{variant}.eprj3"
    project = root / index
    prefix = f"{name[:2]}-{variant}"
    if adapter:
        (sheet,) = project.parent.rglob("*.esch2")
        fmt = adapter._json(["format", "validate", "--file", str(sheet)])["value"]
        require(
            fmt["ok"] and fmt["summary"]["error"] == fmt["summary"]["warning"] == 0,
            f"{name}: invalid native document",
        )
        preview = destination / f"{prefix}.png"
        snapshot = adapter.extract(project, preview=preview)
        snapshot["project"]["project_id"] = None  # temporary session UUID
        snapshot["source"]["project_path"] = index.as_posix()
        snapshot["evidence"]["format"] = {"command": "format validate --file", "summary": fmt["summary"]}
        write_json(destination / f"{prefix}.json", snapshot)
    else:
        snapshot = read_json(root / EVIDENCE / f"{prefix}.json")
        preview = root / EVIDENCE / f"{prefix}.png"
    require(snapshot["source"]["project_sha256"] == project_sha256(project), f"{index}: stale snapshot")
    evidence = snapshot["evidence"]
    require(
        evidence["session_close"]["value"]["status"] == "closed"
        and evidence["session_close"]["value"]["sessionId"] == evidence["cli"]["session_id"],
        f"{index}: incomplete EDA session",
    )
    return snapshot, preview.read_bytes()


def run_examples(out: Path, *, offline: bool, root: Path = Path("."), executable=None) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    adapter = None if offline else EasyEDAAdapter(executable)
    evidence = out / "evidence"
    if adapter:
        evidence.mkdir()
    data = {"mode": "replay" if offline else "native", "cases": []}
    for name in CASES:
        folder = root / "examples" / name
        expected = read_json(folder / "expected.json")
        rules = load_rules(folder / "rules.yaml")
        case = {"name": name, "title": expected["title"], "detail": expected["detail"]}
        snapshots = {}
        for variant in ("good", "bad"):
            snapshot, png = _snapshot(adapter, name, variant, evidence, root)
            snapshots[variant] = snapshot
            require(
                len(snapshot["components"]) == expected[variant]["components"], f"{name}: missing components"
            )
            report = check_snapshot(snapshot, rules, strict=True)
            target = out / name / variant
            write_json(target / "report.json", report)
            write_check_markdown(target / "report.md", report)
            assert_case(report, expected, variant)
            case[variant] = {
                "report": report,
                "version": snapshot["source"]["client_version"],
                "image": base64.b64encode(png).decode("ascii"),
                "components": len(snapshot["components"]),
                "nets": len(snapshot["nets"]),
            }
        diff = diff_snapshots(snapshots["good"], snapshots["bad"])
        write_json(out / name / "diff.json", diff)
        write_diff_markdown(out / name / "diff.md", diff)
        keys = sorted(event_key(e) for e in diff["events"])
        require(diff["comparable"] and keys == expected["bad"]["events"], f"{name}: unexpected diff: {keys}")
        case["diff"] = diff
        if name.startswith("02-"):
            plan = make_plan(snapshots["bad"], case["bad"]["report"])
            require(len(plan["operations"]) == 1, "expected exactly one repair proposal")
            write_json(out / name / "plan.json", plan)
            case["plan"] = plan
        data["cases"].append(case)
        print(name, "OK", case["bad"]["report"]["summary"]["counts"], flush=True)
    from .reporting import write_html

    write_html(out / "index.html", data)
    for case in data["cases"]:
        for variant in ("good", "bad"):
            del case[variant]["image"]
    write_json(out / "summary.json", data)
    return data
