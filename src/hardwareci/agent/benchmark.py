"""Frozen functional tests, not a general assessment of model quality."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .. import __version__
from ..errors import HardwareCIError
from ..examples import read_json, require
from ..repair.planner import make_plan
from ..reporting import write_json
from ..rules.engine import check_snapshot
from .provider import Provider, parse_candidate

TASKS = (
    (
        "要求 I2C_SCL 和 3V3 之间至少有一个 2200 到 10000 欧姆的电阻。只生成一个路径检查。",
        [
            {
                "type": "passive_between",
                "nets": ["3V3", "I2C_SCL"],
                "component_kind": "resistor",
                "min_count": 1,
                "value": {"min": 2200, "max": 10000, "unit": "ohm"},
            }
        ],
    ),
    (
        "要求 SPI 的 J1.3 连接 SPI_MOSI，J1.4 连接 SPI_MISO。只生成两条引脚检查。",
        [
            {"type": "pin_connected_to", "component": "J1", "pin": "3", "net": "SPI_MOSI"},
            {"type": "pin_connected_to", "component": "J1", "pin": "4", "net": "SPI_MISO"},
        ],
    ),
    (
        "要求 USB_D_P 与 USB_D_N 的长度差不超过 0.75 mm，长度在 30 到 60 mm。只生成一个长度检查。",
        [{"type": "length_match", "nets": ["USB_D_P", "USB_D_N"], "max_skew_mm": 0.75, "min_length_mm": 30, "max_length_mm": 60}],
    ),
    (
        "要求 PCIe RX+、RX− 组成差分对，端点是 J1.3/J1.4 与 U1.13/U1.14。只生成一个差分对检查。",
        [{"type": "differential_pair", "nets": ["PCIE_RX_P", "PCIE_RX_N"], "anchors": [
            {"component": "J1", "pin": "3", "net": "PCIE_RX_P"}, {"component": "J1", "pin": "4", "net": "PCIE_RX_N"},
            {"component": "U1", "pin": "13", "net": "PCIE_RX_P"}, {"component": "U1", "pin": "14", "net": "PCIE_RX_N"}
        ]}],
    ),
)

BENCHMARK_CASES = ("02-i2c-pullups", "03-spi-pinmap", "05-usb2-highspeed", "06-pcie-x1-carrier")


def _intent(rules: list[dict]) -> list[dict]:
    normalized = []
    for rule in rules:
        item = {k: v for k, v in rule.items() if k not in {"id", "description", "source", "severity"}}
        if item["type"] == "passive_between":
            item["nets"] = sorted(item["nets"])
            item.setdefault("min_count", 1)
        if item["type"] == "component_value":
            item.pop("component_kind", None)  # already checked against reference
        if item["type"] in {"differential_pair", "length_match", "impedance"}:
            item["nets"] = sorted(item["nets"])
        normalized.append(item)
    return sorted(normalized, key=lambda r: (r.get("component", ""), r.get("pin", "")))


def evaluate(text: str, expected: list[dict], good: dict, bad: dict) -> dict:
    score = {"schema": False, "targets": False, "semantic": False, "repair": "NOT_RUN"}
    try:
        parse_candidate(text, None)
        score["schema"] = True
        doc = parse_candidate(text, good)
        score["targets"] = True
        positive = check_snapshot(good, doc, strict=True)
        negative = check_snapshot(bad, doc, strict=True)
        score.update({"rules": doc, "good": positive["summary"], "bad": negative["summary"]})
        score["semantic"] = (
            _intent(doc["rules"]) == _intent(expected)
            and positive["summary"]["counts"]["PASS"] == len(expected)
            and negative["summary"]["counts"]["FAIL"] == len(expected)
        )
        if score["semantic"] and expected[0]["type"] == "component_value":
            score["repair"] = make_plan(bad, negative)["status"]
    except HardwareCIError:
        score["error"] = "invalid candidate or unresolved target"
    return score


def _fixtures() -> list[tuple[dict, dict]]:
    fixtures = []
    for name in BENCHMARK_CASES:
        pair = []
        for variant in ("good", "bad"):
            snapshot = read_json(Path("examples") / name / f"snapshot-{variant}.json")
            require(snapshot["source"].get("mode") == "offline", "stale or non-offline benchmark")
            pair.append(snapshot)
        fixtures.append(tuple(pair))
    return fixtures


def benchmark(out: Path, names: list[str], *, live: bool = False, timeout: int = 60) -> dict:
    cases = _fixtures()
    require(len(set(names)) == len(names), "do not repeat a provider")
    require(live == bool(names), "specify --live and one or more --provider options together")
    out.mkdir(parents=True, exist_ok=False)
    if not live:
        archived = read_json(Path("docs/evidence/ai-case01-rules.json"))
        rules = parse_candidate(json.dumps({k: archived[k] for k in ("schema_version", "rules")}), cases[0][0])
        result = {
            "mode": "ARCHIVE_REPLAY",
            "model": archived["_ai"]["model"],
            "live_passed": [],
            "good": check_snapshot(cases[0][0], rules),
            "bad": check_snapshot(cases[0][1], rules),
        }
        write_json(out / "archive.json", result)
        require(
            result["good"]["summary"]["counts"]["PASS"] == 9,
            "unexpected archive replay",
        )
        return result
    suite = [TASKS, BENCHMARK_CASES, [[s["source"]["project_sha256"] for s in pair] for pair in cases]]
    result = {
        "mode": "LIVE",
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
        entry.update(
            {field: sum(bool(r.get(field)) for r in rows) for field in ("schema", "targets", "semantic")}
        )
        same_model = len({r.get("model") for r in rows}) == 1
        entry["status"] = "PASS" if same_model and entry["semantic"] == len(TASKS) else "INCOMPLETE"
        if entry["status"] == "PASS":
            result["live_passed"].append(name)
    write_json(out / "matrix.json", result)
    return result
