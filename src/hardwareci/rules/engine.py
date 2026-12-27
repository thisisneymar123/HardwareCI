"""Deterministic HardwareCI rule engine."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from ..errors import RuleConfigError
from ..ir.normalize import covered, parse_value

_VALIDATOR = Draft202012Validator(json.loads(Path(__file__).with_name("rules.schema.json").read_text("utf-8")))


def validate_rules_document(document: Any) -> dict[str, Any]:
    try:
        json.dumps(document, allow_nan=False)
        problem = next(_VALIDATOR.iter_errors(document), None)
    except (ValueError, TypeError, RecursionError) as exc:
        raise RuleConfigError("invalid or non-finite rule data") from exc
    if problem:
        raise RuleConfigError(f"invalid rules at {problem.json_path}: {problem.message[:250]}")
    seen = set()
    for rule in document["rules"]:
        name = rule["id"]
        if name in seen:
            raise RuleConfigError(f"duplicate rule id: {name}")
        seen.add(name)
        if rule["type"] == "ddr_byte_lane" and set(rule["dqs"]).intersection(rule["nets"]):
            raise RuleConfigError(f"{name}: strobe nets cannot double as data/mask nets")
        if rule["type"] == "differential_pair":
            anchors = rule["anchors"]
            pins = {(a["component"], a["pin"]) for a in anchors}
            if {a["net"] for a in anchors} != set(rule["nets"]) or len(pins) != len(anchors):
                raise RuleConfigError(f"{name}: unique anchors must cover exactly the two declared nets")
        if "value" not in rule:
            continue
        val = rule["value"]
        if "equals" in val and len(val) != 2 or val.get("min", 0) > val.get("max", 1e30):
            raise RuleConfigError(f"{name}: specify one exact value or an ordered range")
        kind = rule.get("component_kind")
        if kind and val["unit"] != {"resistor": "ohm", "capacitor": "farad"}[kind]:
            raise RuleConfigError(f"{name}: wrong unit for {kind}")
    return document


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep)
        if len(data) != len(node.value):
            raise RuleConfigError("duplicate key in rules")
        return data


def parse_rules(text: str) -> dict:
    """Parse untrusted workbench text, never a path, YAML graph or constructor."""
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise RuleConfigError("duplicate key in rules")
        return dict(pairs)

    try:
        if text.lstrip().startswith("{"):
            try:
                return validate_rules_document(json.loads(text, object_pairs_hook=unique))
            except json.JSONDecodeError:
                pass  # YAML flow mappings may also begin with a brace.
        for token in yaml.scan(text, Loader=_UniqueLoader):
            if isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken)):
                raise RuleConfigError("规则不接受 YAML 别名、锚点或标签")
        document = yaml.load(text, Loader=_UniqueLoader)
    except (yaml.YAMLError, RecursionError, ValueError, TypeError) as exc:
        raise RuleConfigError("规则不是有效的 YAML / JSON 文档") from exc
    return validate_rules_document(document)


def load_rules(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise RuleConfigError(f"rules file does not exist: {path}")
    return parse_rules(path.read_text(encoding="utf-8-sig"))


def _components(snapshot: dict[str, Any], refdes: str | None = None) -> list[dict[str, Any]]:
    values = snapshot.get("components") or []
    if refdes is None:
        return list(values)
    return [c for c in values if c.get("refdes") == refdes]


def _pin(component: dict[str, Any], number: str) -> dict[str, Any] | None:
    matches = [p for p in component.get("pins") or [] if str(p.get("number")) == str(number)]
    return matches[0] if len(matches) == 1 else None


def _net_token(pin: dict[str, Any] | None) -> str | None:
    if not pin:
        return None
    return str(pin.get("net_name") or pin.get("net_id")) if (pin.get("net_name") or pin.get("net_id")) else None


def _named_nets(snapshot: dict[str, Any], names: list[str], count: int = 2) -> tuple[dict[str, dict[str, Any]] | None, str | None]:
    if not isinstance(names, list) or len(names) != count or len(set(names)) != count:
        return None, f"规则必须指定 {count} 个不同的网络"
    found: dict[str, dict[str, Any]] = {}
    for name in names:
        matches = [net for net in snapshot.get("nets", []) if net.get("name") == name]
        if len(matches) != 1:
            return None, f"网络不存在或不唯一: {name}"
        found[name] = matches[0]
    return found, None


def _check_differential_pair(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    nets, error = _named_nets(snapshot, rule.get("nets"))
    anchors = rule.get("anchors")
    if error or not isinstance(anchors, list) or len(anchors) < 2:
        return _base_result(rule, "UNKNOWN", {"error": error or "缺少唯一端点"}, "差分对网络或端点不完整")
    observed: list[dict[str, Any]] = []
    affected: list[str] = []
    for anchor in anchors:
        if not isinstance(anchor, dict):
            return _base_result(rule, "ERROR", None, "差分对 anchor 必须是对象")
        matches = _components(snapshot, str(anchor.get("component", "")))
        if len(matches) != 1:
            return _base_result(rule, "UNKNOWN", {"anchor": anchor, "matches": len(matches)}, "差分对端点位号不存在或不唯一")
        component = matches[0]
        pin = _pin(component, str(anchor.get("pin", "")))
        expected = anchor.get("net")
        actual = pin.get("net_name") if pin else None
        affected.append(component["key"])
        observed.append({"component": component["refdes"], "pin": str(anchor.get("pin")), "expected": expected, "actual": actual})
        if pin is None or not isinstance(expected, str) or actual is None:
            return _base_result(rule, "UNKNOWN", observed, "差分对端点的网络无法确定", affected=affected)
    counts = {name: sum(1 for endpoint in (nets[name].get("endpoints") or []) if endpoint) for name in nets}
    passed = all(item["actual"] == item["expected"] for item in observed) and all(counts[name] >= 2 for name in nets)
    return _base_result(rule, "PASS" if passed else "FAIL", {"anchors": observed, "endpoint_counts": counts},
                        "差分对正负端点和网络数量满足约束" if passed else "差分对端点或网络配对错误", affected=affected)


def _check_length_match(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    nets, error = _named_nets(snapshot, rule.get("nets"))
    if error:
        return _base_result(rule, "UNKNOWN", {"error": error}, "长度匹配网络不存在或不唯一")
    lengths = {name: net.get("length_mm") for name, net in nets.items()}
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0 for value in lengths.values()):
        return _base_result(rule, "UNKNOWN", {"lengths_mm": lengths}, "快照没有可验证的走线长度")
    skew = abs(lengths[rule["nets"][0]] - lengths[rule["nets"][1]])
    lower, upper = rule.get("min_length_mm"), rule.get("max_length_mm")
    passed = skew <= float(rule["max_skew_mm"]) and (lower is None or min(lengths.values()) >= float(lower)) and (upper is None or max(lengths.values()) <= float(upper))
    return _base_result(rule, "PASS" if passed else "FAIL", {"lengths_mm": lengths, "skew_mm": round(skew, 6)},
                        "差分对长度差在约束内" if passed else "差分对长度差超出约束")


def _check_ddr_byte_lane(rule: dict, snapshot: dict) -> dict:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    nets, error = _named_nets(snapshot, rule["dqs"] + rule["nets"], 11)
    if error:
        return _base_result(rule, "UNKNOWN", {"error": error}, "DDR 字节组不完整")
    lengths = {}
    devices = set()
    connected = {name: set() for name in nets}
    for component in snapshot["components"]:
        for pin in component["pins"]:
            if pin.get("net_name") in connected:
                connected[pin["net_name"]].add((component["key"], pin["number"]))
    for name, net in nets.items():
        endpoints = net.get("endpoints") or []
        pads = {(e.get("component"), e.get("pin")) for e in endpoints if isinstance(e, dict)}
        refs = {ref for ref, pin in pads}
        length = net.get("length_mm")
        if (len(endpoints) != 2 or len(refs) != 2 or pads != connected[name]
                or net.get("path_status", "TRACED") != "TRACED" or type(length) not in (int, float)
                or not math.isfinite(length) or length <= 0):
            return _base_result(rule, "UNKNOWN", {"net": name}, "缺少可验证的点对点走线长度或端点")
        devices.add(tuple(sorted(refs)))
        lengths[name] = length
    if len(devices) != 1:
        return _base_result(rule, "FAIL", {"devices": sorted(devices)}, "字节组跨越不同的器件对")
    # Planar length screening only. Pin swaps and DQS P/N skew are separate checks.
    reference = sum(lengths[n] for n in rule["dqs"]) / 2
    offsets = {n: lengths[n] - reference for n in rule["nets"]}
    worst = max(offsets, key=lambda n: abs(offsets[n]))
    passed = abs(offsets[worst]) <= rule["max_skew_mm"]
    observed = {"dqs_mean_mm": round(reference, 6), "worst_net": worst,
                "max_abs_mm": round(abs(offsets[worst]), 6),
                "offsets_mm": {n: round(v, 6) for n, v in offsets.items()}}
    return _base_result(rule, "PASS" if passed else "FAIL", observed,
                        "DQ/DM 与 DQS 平均线长差在筛查范围内" if passed else "DQ/DM 与 DQS 平均线长差超出筛查范围")


def _check_impedance(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    nets, error = _named_nets(snapshot, rule.get("nets"))
    if error:
        return _base_result(rule, "UNKNOWN", {"error": error}, "阻抗网络不存在或不唯一")
    values = {name: net.get("impedance_ohm") for name, net in nets.items()}
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0 for value in values.values()):
        return _base_result(rule, "UNKNOWN", {"impedance_ohm": values}, "快照没有可验证的阻抗")
    target, tolerance = float(rule["target_ohm"]), float(rule["tolerance_ohm"])
    passed = all(abs(value - target) <= tolerance for value in values.values())
    return _base_result(rule, "PASS" if passed else "FAIL", {"impedance_ohm": values, "target_ohm": target, "tolerance_ohm": tolerance},
                        "差分对阻抗在容差内" if passed else "差分对阻抗超出容差")


def _base_result(
    rule: dict[str, Any], status: str, observed: Any, explanation: str, **extra: Any
) -> dict[str, Any]:
    return {
        "rule_id": rule["id"],
        "type": rule["type"],
        "severity": rule.get("severity", "error"),
        "status": status,
        "expected": {
            k: v for k, v in rule.items() if k not in {"id", "type", "severity", "description", "source"}
        },
        "observed": observed,
        "affected": extra.pop("affected", []),
        "source": rule.get("source"),
        "explanation": explanation,
        **extra,
    }


def _coverage_unknown(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any] | None:
    coverage = snapshot.get("coverage") or {}
    if not covered(snapshot):
        return _base_result(rule, "UNKNOWN", {"coverage": coverage}, "快照覆盖不完整，不能证明该规则满足")
    return None


def _check_component_value(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    matches = _components(snapshot, str(rule.get("component", "")))
    if len(matches) != 1:
        return _base_result(rule, "UNKNOWN", {"matches": len(matches)}, "位号不存在或不唯一")
    component = matches[0]
    expected = rule.get("value")
    if not isinstance(expected, dict):
        raise RuleConfigError(f"{rule['id']}: component_value requires a value mapping")
    kind = component.get("kind")
    if kind not in {"resistor", "capacitor"} or kind != rule.get("component_kind", kind):
        return _base_result(rule, "UNKNOWN", {"kind": kind}, "器件类型无法确认或不匹配")
    actual = parse_value(component.get("value_raw"), kind)
    expected_unit = expected.get("unit")
    if actual is None or not isinstance(expected_unit, str):
        return _base_result(
            rule,
            "UNKNOWN",
            {"value_raw": component.get("value_raw"), "parsed": actual},
            "器件值或单位无法可靠解析",
            affected=[component["key"]],
        )
    if actual[1] != expected_unit:
        return _base_result(
            rule,
            "UNKNOWN",
            {"value": actual, "expected_unit": expected_unit},
            "实际值和期望单位不一致",
            affected=[component["key"]],
        )
    passed = True
    if "equals" in expected:
        passed = actual[0] == float(expected["equals"])
    if "min" in expected:
        passed = passed and actual[0] >= float(expected["min"])
    if "max" in expected:
        passed = passed and actual[0] <= float(expected["max"])
    status = "PASS" if passed else "FAIL"
    explanation = "器件值满足约束" if passed else "器件值不满足约束"
    return _base_result(
        rule,
        status,
        {"value_si": actual[0], "unit": actual[1], "value_raw": component.get("value_raw")},
        explanation,
        affected=[component["key"]],
    )


def _check_pin_connected_to(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    matches = _components(snapshot, str(rule.get("component", "")))
    if len(matches) != 1:
        return _base_result(rule, "UNKNOWN", {"matches": len(matches)}, "位号不存在或不唯一")
    component = matches[0]
    pin = _pin(component, str(rule.get("pin", "")))
    expected_net = rule.get("net")
    if pin is None or not isinstance(expected_net, str):
        return _base_result(
            rule, "UNKNOWN", {"pin": pin}, "引脚不存在或规则缺少唯一网络", affected=[component["key"]]
        )
    actual_net = pin.get("net_name")
    if not actual_net:
        return _base_result(rule, "UNKNOWN", {"pin": pin}, "无法确定引脚网络")
    passed = actual_net == expected_net
    return _base_result(
        rule,
        "PASS" if passed else "FAIL",
        {"net": actual_net, "pin": pin.get("number")},
        "引脚网络满足约束" if passed else "引脚连接到错误网络",
        affected=[component["key"]],
    )


def _check_passive_between(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    target_nets = rule.get("nets")
    expected_value = rule.get("value") or {}
    if not isinstance(target_nets, list) or len(target_nets) != 2 or not isinstance(expected_value, dict):
        raise RuleConfigError(f"{rule['id']}: passive_between requires exactly two nets and a value mapping")
    names = [net.get("name") for net in snapshot.get("nets", [])]
    if any(names.count(net) != 1 for net in target_nets):
        return _base_result(rule, "UNKNOWN", {"nets": target_nets}, "网络缺失或不唯一")
    qualifying: list[dict[str, Any]] = []
    uncertain = []
    candidates = []
    for component in _components(snapshot):
        if rule.get("component_kind") and component.get("kind") != rule.get("component_kind"):
            continue
        pins = component.get("pins") or []
        connected = {_net_token(pin) for pin in pins if _net_token(pin)}
        if len(pins) != 2 or any(not p.get("net_name") for p in pins):
            uncertain.append(component["refdes"])
            continue
        if connected != set(target_nets):
            continue
        candidates.append(component)
        parsed = parse_value(component.get("value_raw"), component.get("kind"))
        if parsed is None or parsed[1] != expected_value.get("unit"):
            uncertain.append(component["refdes"])
            continue
        if "equals" in expected_value and parsed[0] != float(expected_value["equals"]):
            continue
        if "min" in expected_value and parsed[0] < float(expected_value["min"]):
            continue
        if "max" in expected_value and parsed[0] > float(expected_value["max"]):
            continue
        qualifying.append(component)
    minimum = int(rule.get("min_count", 1))
    passed = len(qualifying) >= minimum
    observed = {
        "qualifying_count": len(qualifying),
        "components": [c["refdes"] for c in qualifying],
        "candidates": {c["refdes"]: c["value_raw"] for c in candidates},
        "unresolved": uncertain,
    }
    if not passed and len(qualifying) + len(uncertain) >= minimum:
        return _base_result(rule, "UNKNOWN", observed, "候选器件的连接或数值无法确认")
    return _base_result(
        rule,
        "PASS" if passed else "FAIL",
        observed,
        "存在满足路径约束的无源器件" if passed else "没有足够的满足条件的无源器件",
        affected=[c["key"] for c in candidates],
    )


def _check_nets_distinct(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    anchors = rule.get("anchors")
    if not isinstance(anchors, list) or len(anchors) != 2:
        raise RuleConfigError(f"{rule['id']}: nets_distinct requires two anchors")
    observed = []
    affected = []
    for anchor in anchors:
        if not isinstance(anchor, dict):
            return _base_result(rule, "ERROR", None, "anchor must be a mapping")
        matches = _components(snapshot, str(anchor.get("component", "")))
        if len(matches) != 1:
            return _base_result(rule, "UNKNOWN", {"matches": len(matches)}, "锚点位号不存在或不唯一")
        component = matches[0]
        pin = _pin(component, str(anchor.get("pin", "")))
        token = pin.get("net_id") if pin else None
        if token is None:
            return _base_result(
                rule, "UNKNOWN", {"anchor": anchor}, "锚点引脚没有可用网络", affected=[component["key"]]
            )
        observed.append(token)
        affected.append(component["key"])
    passed = observed[0] != observed[1]
    return _base_result(
        rule,
        "PASS" if passed else "FAIL",
        {"net_tokens": observed},
        "两个锚点网络不同" if passed else "两个锚点被同一网络合并",
        affected=affected,
    )


def _check_native_drc(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    if not covered(snapshot):
        return _coverage_unknown(rule, snapshot)
    evidence = (snapshot.get("evidence") or {}).get("native_drc")
    pages = snapshot["evidence"].get("pages")
    expected = snapshot["coverage"]["pages_expected"]
    if isinstance(evidence, dict) and evidence.get("scope") == "schematic":
        # A single schematic-wide native check must not be counted once per sheet.
        ids = evidence.get("page_ids")
        if (evidence.get("status") != "OK" or not isinstance(ids, list)
                or len(ids) != expected or not all(isinstance(i, str) and i for i in ids)
                or len(set(ids)) != expected or not pages or len(pages) != expected
                or set(ids) != {p.get("uuid") for p in pages}
                or not isinstance(evidence.get("violations"), list)):
            return _base_result(rule, "UNKNOWN", None, "原生 DRC 原理图覆盖不完整")
        violations = evidence["violations"]
    elif not isinstance(evidence, list) or not evidence:
        return _base_result(rule, "UNKNOWN", None, "快照没有经验证的原生 DRC 结果")
    elif len(evidence) != expected or any(
        not isinstance(page, dict)
        or not page.get("page_id")
        or page.get("status", "OK") != "OK"
        or not isinstance(page.get("violations"), list)
        for page in evidence
    ):
        return _base_result(rule, "UNKNOWN", None, "原生 DRC 证据不完整")
    else:
        page_ids = {page["page_id"] for page in evidence}
        if len(page_ids) != len(evidence) or pages and page_ids != {p["uuid"] for p in pages}:
            return _base_result(rule, "UNKNOWN", None, "原生 DRC 图页未对应")
        violations = [v for page in evidence for v in page["violations"]]
    if any(not isinstance(v, dict) or v.get("type") not in ("fatalError", "error", "warn") for v in violations):
        return _base_result(rule, "UNKNOWN", None, "原生 DRC 类型未知")
    counts = {
        level: sum(
            1 for violation in violations if isinstance(violation, dict) and violation.get("type") == level
        )
        for level in ("fatalError", "error", "warn")
    }
    allow_warnings = bool(rule.get("allow_warnings", False))
    passed = counts["fatalError"] == 0 and counts["error"] == 0 and (allow_warnings or counts["warn"] == 0)
    return _base_result(
        rule,
        "PASS" if passed else "FAIL",
        {"pages": expected, "violations": counts},
        "原生 DRC 没有阻断性违规" if passed else "原生 DRC 存在违规",
        affected=[],
    )


def _check_one(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    rule_type = rule["type"]
    if rule_type == "component_value":
        return _check_component_value(rule, snapshot)
    if rule_type == "pin_connected_to":
        return _check_pin_connected_to(rule, snapshot)
    if rule_type == "passive_between":
        return _check_passive_between(rule, snapshot)
    if rule_type == "nets_distinct":
        return _check_nets_distinct(rule, snapshot)
    if rule_type == "native_drc":
        return _check_native_drc(rule, snapshot)
    if rule_type == "differential_pair":
        return _check_differential_pair(rule, snapshot)
    if rule_type == "length_match":
        return _check_length_match(rule, snapshot)
    if rule_type == "ddr_byte_lane":
        return _check_ddr_byte_lane(rule, snapshot)
    if rule_type == "impedance":
        return _check_impedance(rule, snapshot)
    return _base_result(rule, "UNKNOWN", None, "当前版本尚未接入经验证的原生 ERC/DRC 结果")


def rules_hash(document: dict) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True, allow_nan=False).encode()).hexdigest()


def check_snapshot(snapshot: dict, rules_document: dict, *, strict: bool = False) -> dict:
    validate_rules_document(rules_document)
    if "_ai" in rules_document:
        raise RuleConfigError("unreviewed AI candidate: approve it in the workbench or with agent review")
    board = rules_document.get("scope", {}).get("board")
    if board and board != snapshot.get("project", {}).get("board_id"):
        raise RuleConfigError("requested board does not match snapshot")
    results = [_check_one(rule, snapshot) for rule in rules_document["rules"]]
    results.sort(key=lambda item: item["rule_id"])
    counts = {
        status: sum(r["status"] == status for r in results)
        for status in ("PASS", "FAIL", "UNKNOWN", "ERROR", "SKIP")
    }
    blocking = {r["status"] for r in results if strict or r["severity"] == "error"}
    if not covered(snapshot) or blocking.intersection({"UNKNOWN", "ERROR"}):
        exit_code = 2
    else:
        exit_code = int("FAIL" in blocking)
    return {
        "schema_version": 1,
        "rules_sha256": rules_hash(rules_document),
        "project": snapshot.get("project"),
        "snapshot_sha256": snapshot.get("source", {}).get("project_sha256"),
        "results": results,
        "summary": {"counts": counts, "blocking": bool(exit_code), "exit_code": exit_code},
    }
