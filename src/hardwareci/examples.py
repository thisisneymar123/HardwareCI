"""Live EasyEDA regression runner.

Every case is a real ``.eprj3`` project. The runner opens disposable copies
through the installed EasyEDA Pro CLI, extracts a fresh netlist and native DRC
result, then checks the declared expectations. A successful case run is
evidence from the online EDA bridge on the current machine.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from .adapters.easyeda import EasyEDAAdapter
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .ir.normalize import project_sha256
from .repair.planner import make_plan
from .reporting import write_check_markdown, write_diff_markdown, write_html, write_json
from .rules.engine import check_snapshot, load_rules

CASES = (
    "01-i2c-pullup",
    "02-resistor-regression",
    "03-interface-pinmap",
    "04-esp32-c3-carrier",
    "scenario-01-resistor-value",
    "scenario-02-i2c-pullups",
    "scenario-03-spi-pinmap",
    "scenario-04-power-decoupling",
    "scenario-05-usb2-highspeed",
    "scenario-06-pcie-x1-carrier",
)


def _case_folder(root: Path, name: str) -> Path:
    if name.startswith("scenario-"):
        return root / "examples" / "scenarios" / name.removeprefix("scenario-")
    return root / "examples" / name


def require(condition: bool, message: str) -> None:
    if not condition:
        raise HardwareCIError(message)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HardwareCIError(f"invalid JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise HardwareCIError(f"JSON document is not an object: {path}")
    return value


def event_key(event: dict) -> str:
    kind = event["type"]
    ref, _, page = event["object"].partition("@")
    if kind == "PIN_CONNECTION_CHANGED":
        ref += "." + page.split(".")[-1] + ":" + str(event["before"]) + ">" + str(event["after"])
    elif kind == "COMPONENT_VALUE_CHANGED":
        ref += ":" + str(event["before"]["raw"]) + ">" + str(event["after"]["raw"])
    elif kind == "NET_PROPERTY_CHANGED":
        ref += ":" + str(event["field"])
    return kind + ":" + ref


def assert_case(report: dict, expected: dict, variant: str) -> None:
    spec = expected[variant]
    goal = {rule: status for status in ("FAIL", "UNKNOWN") for rule in spec.get(status.lower(), [])}
    observed = {row["rule_id"]: row["status"] for row in report["results"] if row["status"] != "PASS"}
    require(
        len(report["results"]) == expected["rule_count"]
        and observed == goal
        and report["summary"]["exit_code"] == spec["exit_code"],
        f"{expected['title']} {variant}: expected {goal}, got {observed} / {report['summary']}",
    )
    require(
        any(
            row["type"] == "native_drc"
            and row["status"] == "PASS"
            for row in report["results"]
        ),
        "missing passing native DRC result",
    )


def _project(root: Path, name: str, variant: str) -> Path:
    matches = sorted((_case_folder(root, name) / variant).glob("*.eprj3"))
    require(len(matches) == 1, f"{name}/{variant}: expected one .eprj3 project, found {len(matches)}")
    return matches[0]


def _snapshot(
    adapter: EasyEDAAdapter,
    name: str,
    variant: str,
    destination: Path,
    root: Path,
) -> tuple[dict, bytes]:
    project = _project(root, name, variant)
    before = project_sha256(project)
    sheets = sorted(project.parent.rglob("*.esch2"))
    require(len(sheets) == 1, f"{name}/{variant}: expected one schematic source")
    fmt = adapter._json(["format", "validate", "--file", str(sheets[0])])["value"]
    require(
        fmt.get("ok")
        and fmt.get("summary", {}).get("error") == 0
        and fmt.get("summary", {}).get("warning") == 0,
        f"{name}/{variant}: native format validation failed: {fmt}",
    )
    prefix = f"{name.replace('scenario-', 'sc-')}-{variant}"
    preview = destination / f"{prefix}.png"
    snapshot = adapter.extract(project, preview=preview)
    snapshot["project"]["project_id"] = None
    snapshot["source"]["project_path"] = project.resolve().relative_to(root.resolve()).as_posix()
    snapshot["evidence"]["format"] = {"command": "format validate --file", "summary": fmt["summary"]}
    write_json(destination / f"{prefix}.json", snapshot)
    require(snapshot["source"]["project_sha256"] == before, f"{project}: stale project hash")
    evidence = snapshot.get("evidence", {})
    close = evidence.get("session_close", {}).get("value", {})
    require(
        close.get("status") == "closed"
        and close.get("sessionId") == evidence.get("cli", {}).get("session_id"),
        f"{project}: incomplete EDA session",
    )
    return snapshot, preview.read_bytes()


def run_examples(out: Path, *, root: Path = Path("."), executable: str | None = None, quiet=False) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    adapter = EasyEDAAdapter(executable)
    evidence = out / "evidence"
    evidence.mkdir()
    data = {"mode": "online", "client": "EasyEDA Pro", "cases": []}
    for name in CASES:
        folder = _case_folder(root, name)
        expected = read_json(folder / "expected.json")
        rules = load_rules(folder / "rules.yaml")
        case = {"name": name, "title": expected["title"], "detail": expected["detail"]}
        snapshots: dict[str, dict] = {}
        for variant in ("good", "bad"):
            snapshot, image = _snapshot(adapter, name, variant, evidence, root)
            snapshots[variant] = snapshot
            require(
                len(snapshot.get("components", [])) == expected[variant]["components"],
                f"{name}/{variant}: component count changed",
            )
            report = check_snapshot(snapshot, rules, strict=True)
            target = out / name / variant
            write_json(target / "report.json", report)
            write_check_markdown(target / "report.md", report)
            assert_case(report, expected, variant)
            case[variant] = {
                "report": report,
                "version": snapshot["source"]["client_version"],
                "image": base64.b64encode(image).decode("ascii"),
                "image_mime": "image/png",
                "components": len(snapshot["components"]),
                "nets": len(snapshot.get("nets", [])),
            }
        diff = diff_snapshots(snapshots["good"], snapshots["bad"])
        write_json(out / name / "diff.json", diff)
        write_diff_markdown(out / name / "diff.md", diff)
        keys = sorted(event_key(event) for event in diff["events"])
        require(diff["comparable"] and keys == sorted(expected["bad"]["events"]), f"{name}: unexpected diff: {keys}")
        case["diff"] = diff
        if name == "02-resistor-regression":
            plan = make_plan(snapshots["bad"], case["bad"]["report"])
            require(len(plan["operations"]) == 1, "expected exactly one repair proposal")
            write_json(out / name / "plan.json", plan)
            case["plan"] = plan
        data["cases"].append(case)
        if not quiet:
            print(name, "OK", case["bad"]["report"]["summary"]["counts"], flush=True)
    write_html(out / "index.html", data)
    for case in data["cases"]:
        for variant in ("good", "bad"):
            case[variant].pop("image", None)
    write_json(out / "summary.json", data)
    return data
