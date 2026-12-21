"""Deterministic, fully offline scenario runner.

The scenarios are normalized IR fixtures. They never open an EDA client, need
no login, and never touch a user's project. Native EDA integration remains a
separate optional command, not part of the regression suite.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from xml.sax.saxutils import escape

from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .repair.planner import make_plan
from .reporting import write_check_markdown, write_diff_markdown, write_html, write_json
from .rules.engine import check_snapshot, load_rules

CASES = (
    "01-resistor-value",
    "02-i2c-pullups",
    "03-spi-pinmap",
    "04-power-decoupling",
    "05-usb2-highspeed",
    "06-pcie-x1-carrier",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise HardwareCIError(message)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HardwareCIError(f"invalid fixture JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise HardwareCIError(f"fixture is not an object: {path}")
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


def _fixture(root: Path, name: str, variant: str) -> dict:
    snapshot = read_json(root / "examples" / name / f"snapshot-{variant}.json")
    source = snapshot.get("source") or {}
    require(source.get("mode") == "offline" and source.get("adapter") == "offline-fixture", f"{name}: not an offline fixture")
    require(snapshot.get("evidence", {}).get("mode") == "offline", f"{name}: fixture has non-offline evidence")
    return snapshot


def _svg(snapshot: dict) -> bytes:
    """Render a small dependency-free board map for the offline report."""
    title = escape(str(snapshot.get("visual", {}).get("title") or snapshot.get("project", {}).get("name")))
    variant = escape(str(snapshot.get("visual", {}).get("variant", "")))
    components = snapshot.get("components", [])
    nets = snapshot.get("nets", [])
    width, height = 1200, max(500, 150 + len(nets) * 42)
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#fffdf9"/>',
        '<style>text{font-family:Segoe UI,Microsoft YaHei,sans-serif} .label{font-size:18px;fill:#1a302c} .small{font-size:13px;fill:#63716d} .box{fill:#eaf4ef;stroke:#007458;stroke-width:2} .wire{stroke:#419b7e;stroke-width:3}</style>',
        f'<text x="42" y="42" class="label">{title} · {variant}</text>',
    ]
    for index, net in enumerate(nets):
        y = 90 + index * 42
        name = escape(str(net.get("name")))
        detail = f'  {net.get("length_mm")} mm / {net.get("impedance_ohm")} Ω' if net.get("length_mm") is not None else ""
        lines += [f'<line x1="170" y1="{y}" x2="1030" y2="{y}" class="wire"/>', f'<text x="190" y="{y - 8}" class="label">{name}</text>', f'<text x="190" y="{y + 18}" class="small">{escape(detail)}</text>']
    left = [c for c in components if c.get("refdes", "").upper().startswith(("J", "U"))]
    right = [c for c in components if c not in left]
    for column, items in ((80, left), (930, right)):
        for index, component in enumerate(items):
            y = 100 + index * 74
            ref = escape(str(component.get("refdes")))
            value = escape(str(component.get("value_raw") or component.get("kind")))
            lines += [f'<rect x="{column}" y="{y}" width="150" height="48" rx="5" class="box"/>', f'<text x="{column + 12}" y="{y + 21}" class="label">{ref}</text>', f'<text x="{column + 12}" y="{y + 39}" class="small">{value}</text>']
    lines.append("</svg>")
    return "".join(lines).encode("utf-8")


def run_examples(out: Path, *, offline: bool = True, root: Path = Path("."), executable=None) -> dict:
    if not offline:
        raise HardwareCIError("半离线 EDA 回归已移除；examples 只接受全离线 fixture")
    if executable:
        raise HardwareCIError("全离线场景不接受 EDA executable")
    out.mkdir(parents=True, exist_ok=False)
    data = {"mode": "offline", "fixture_version": "2", "cases": []}
    for name in CASES:
        folder = root / "examples" / name
        expected = read_json(folder / "expected.json")
        rules = load_rules(folder / "rules.yaml")
        case = {"name": name, "title": expected["title"], "detail": expected["detail"]}
        snapshots: dict[str, dict] = {}
        for variant in ("good", "bad"):
            snapshot = _fixture(root, name, variant)
            snapshots[variant] = snapshot
            require(len(snapshot.get("components", [])) == expected[variant]["components"], f"{name}: component count changed")
            report = check_snapshot(snapshot, rules, strict=True)
            target = out / name / variant
            write_json(target / "report.json", report)
            write_check_markdown(target / "report.md", report)
            assert_case(report, expected, variant)
            image = _svg(snapshot)
            case[variant] = {"report": report, "version": snapshot["source"].get("client_version"), "image": base64.b64encode(image).decode("ascii"), "image_mime": "image/svg+xml", "components": len(snapshot["components"]), "nets": len(snapshot.get("nets", []))}
        diff = diff_snapshots(snapshots["good"], snapshots["bad"])
        write_json(out / name / "diff.json", diff)
        write_diff_markdown(out / name / "diff.md", diff)
        keys = sorted(event_key(event) for event in diff["events"])
        require(diff["comparable"] and keys == sorted(expected["bad"]["events"]), f"{name}: unexpected diff: {keys}")
        case["diff"] = diff
        if name == "02-i2c-pullups":
            plan = make_plan(snapshots["bad"], case["bad"]["report"])
            require(plan["status"] == "BLOCKED", "offline missing-component fixture must not propose a repair")
            write_json(out / name / "plan.json", plan)
            case["plan"] = plan
        data["cases"].append(case)
        print(name, "OK", case["bad"]["report"]["summary"]["counts"], flush=True)
    write_html(out / "index.html", data)
    for case in data["cases"]:
        for variant in ("good", "bad"):
            case[variant].pop("image", None)
    write_json(out / "summary.json", data)
    return data
