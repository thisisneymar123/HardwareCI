from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_html(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).with_name("report.html").read_text("utf-8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    path.write_text(template.replace("__HARDWARECI_DATA__", payload), encoding="utf-8", newline="\n")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def write_check_markdown(path: Path, report: dict[str, Any]) -> None:
    lines = [
        "# HardwareCI check",
        "",
        f"- exit_code: `{report.get('summary', {}).get('exit_code')}`",
        "",
        "| Rule | Status | Severity | Explanation |",
        "|---|---|---|---|",
    ]
    for result in report.get("results", []):
        explanation = str(result.get("explanation", "")).replace("|", "\\|")
        lines.append(
            f"| `{result.get('rule_id')}` | **{result.get('status')}** | {result.get('severity')} | {explanation} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_diff_markdown(path: Path, diff: dict[str, Any]) -> None:
    lines = [
        "# HardwareCI diff",
        "",
        f"- comparable: `{diff.get('comparable')}`",
        f"- event_count: `{diff.get('summary', {}).get('event_count')}`",
        "",
        "| Type | Object | Before | After |",
        "|---|---|---|---|",
    ]
    for event in diff.get("events", []):
        before = json.dumps(event.get("before", ""), ensure_ascii=False, sort_keys=True).replace("|", "\\|")
        after = json.dumps(event.get("after", ""), ensure_ascii=False, sort_keys=True).replace("|", "\\|")
        lines.append(f"| `{event.get('type')}` | `{event.get('object')}` | {before} | {after} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
