"""Frozen functional tests for live model candidates."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from .. import __version__
from ..errors import HardwareCIError
from ..examples import CASES, read_json, require, run_examples
from ..ir.normalize import covered
from ..repair.planner import make_plan
from ..reporting import write_json
from ..rules.engine import check_snapshot
from .provider import SYSTEM, Provider, parse_candidate

STANDARD = "hardwareci-agent-v2"

TASKS = (
    (
        "要求 I2C_SCL 到 3V3 之间至少有一个 2200 到 10000 欧姆的电阻。只生成一个路径检查。",
        [
            {"type": "passive_between", "nets": ["3V3", "I2C_SCL"], "component_kind": "resistor", "min_count": 1, "value": {"min": 2200, "max": 10000, "unit": "ohm"}},
        ],
    ),
    (
        "要求 R1 是 4.7kΩ 电阻，并且位于 3V3 和 I2C_SDA 之间，路径电阻范围为 2.2kΩ 到 10kΩ。只生成这两条检查。",
        [
            {"type": "component_value", "component": "R1", "component_kind": "resistor", "value": {"equals": 4700, "unit": "ohm"}},
            {"type": "passive_between", "nets": ["3V3", "I2C_SDA"], "component_kind": "resistor", "min_count": 1, "value": {"min": 2200, "max": 10000, "unit": "ohm"}},
        ],
    ),
    (
        "要求 J1.1 连接 I2C_SDA。只生成一条引脚检查。",
        [
            {"type": "pin_connected_to", "component": "J1", "pin": "1", "net": "I2C_SDA"},
        ],
    ),
    (
        "要求 ESP32-C3 传感器 J4.3 连接 I2C_SDA，J4.4 连接 I2C_SCL。只生成两条引脚检查。",
        [
            {"type": "pin_connected_to", "component": "J4", "pin": "3", "net": "I2C_SDA"},
            {"type": "pin_connected_to", "component": "J4", "pin": "4", "net": "I2C_SCL"},
        ],
    ),
)

# The frozen model benchmark remains the four I2C/interface prompts.  The
# scenario runner has two additional high-speed structural cases, but they do
# not silently change the historical model score or billed request count.
BENCHMARK_CASES = CASES[:4]


def _intent(rules: list[dict]) -> list[dict]:
    normalized = []
    for rule in rules:
        item = {key: value for key, value in rule.items() if key not in {"id", "description", "source", "severity"}}
        if item["type"] == "passive_between":
            item["nets"] = sorted(item["nets"])
            item.setdefault("min_count", 1)
        if item["type"] == "component_value":
            item.pop("component_kind", None)
        normalized.append(item)
    return sorted(normalized, key=lambda rule: (rule.get("component", ""), rule.get("pin", ""), rule["type"]))


def evaluate(text: str, expected: list[dict], good: dict, bad: dict) -> dict:
    score = {"schema": False, "targets": False, "semantic": False, "repair": "NOT_RUN"}
    try:
        parse_candidate(text, None)
        score["schema"] = True
        document = parse_candidate(text, good)
        score["targets"] = True
        # --live authorizes only these frozen intents, not arbitrary model output.
        if _intent(document["rules"]) != _intent(expected):
            score["error"] = "candidate differs from the authorized test"
            return score
        positive = check_snapshot(good, document, strict=True)
        negative = check_snapshot(bad, document, strict=True)
        score.update({"rules": document, "good": positive["summary"], "bad": negative["summary"]})
        score["semantic"] = (
            positive["summary"]["counts"]["PASS"] == len(expected)
            and negative["summary"]["counts"]["FAIL"] == len(expected)
        )
        if score["semantic"] and expected[0]["type"] == "component_value":
            score["repair"] = make_plan(bad, negative)["status"]
    except HardwareCIError:
        score["error"] = "invalid candidate or unresolved target"
    return score


def _fixtures(input_dir: Path | None) -> list[tuple[dict, dict]]:
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if input_dir is None:
        temporary = tempfile.TemporaryDirectory(prefix="hardwareci-online-benchmark-")
        input_dir = Path(temporary.name) / "examples"
        run_examples(input_dir)
    fixtures = []
    evidence = input_dir / "evidence"
    # Never fill gaps in a fresh suite with unrelated historical fixtures.
    names = BENCHMARK_CASES if any(evidence.glob("0?-*-good.json")) else [n[:2] for n in BENCHMARK_CASES]
    for name in names:
        pair = []
        for variant in ("good", "bad"):
            path = evidence / f"{name}-{variant}.json"
            snapshot = read_json(path)
            require(snapshot.get("source", {}).get("adapter") == "easyeda" and covered(snapshot),
                    "incomplete or non-online benchmark")
            pair.append(snapshot)
        fixtures.append(tuple(pair))
    if temporary is not None:
        temporary.cleanup()
    return fixtures


def benchmark(
    out: Path,
    names: list[str],
    *,
    input_dir: Path | None = None,
    live: bool = False,
    timeout: int = 60,
) -> dict:
    require(live and bool(names), "online benchmark requires --live and one or more --provider options")
    require(len(set(names)) == len(names), "do not repeat a provider")
    cases = _fixtures(input_dir)
    out.mkdir(parents=True, exist_ok=False)
    suite = [STANDARD, SYSTEM, TASKS, BENCHMARK_CASES, cases]
    result = {
        "mode": "LIVE",
        "standard": STANDARD,
        "version": __version__,
        "live_passed": [],
        "providers": {},
        "suite_sha256": hashlib.sha256(json.dumps(suite, sort_keys=True).encode()).hexdigest(),
    }
    for name in names:
        rows = []
        entry = result["providers"][name] = {"total": len(TASKS), "cases": rows}
        try:
            provider = Provider(name, timeout=timeout)
        except HardwareCIError:
            entry["status"] = "NOT_CONFIGURED"
            continue
        for case, (prompt, expected), (good, bad) in zip(BENCHMARK_CASES, TASKS, cases, strict=True):
            row = {"case": case}
            rows.append(row)
            try:
                reply = provider.generate_rules(prompt, good)
                text = reply.pop("text")
                row.update(reply)
                row.update(evaluate(text, expected, good, bad))
            except HardwareCIError as exc:
                row["error"] = str(exc)
        entry.update({field: sum(bool(row.get(field)) for row in rows) for field in ("schema", "targets", "semantic")})
        same_model = len({row.get("model") for row in rows}) == 1 and bool(rows[0].get("model"))
        entry["status"] = "PASS" if same_model and entry["semantic"] == len(TASKS) else "INCOMPLETE"
        if entry["status"] == "PASS":
            result["live_passed"].append(name)
    write_json(out / "matrix.json", result)
    return result
