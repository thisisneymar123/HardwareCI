"""Deterministic HardwareCI rule engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import RuleConfigError
from ..ir.normalize import parse_value

try:
    import yaml
except ImportError:  # pragma: no cover - packaging error is reported clearly
    yaml = None


SUPPORTED_RULES = {"component_value", "pin_connected_to", "passive_between", "nets_distinct", "native_drc"}


def validate_rules_document(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise RuleConfigError("rules must be a mapping with schema_version: 1")
    rules = document.get("rules")
    if not isinstance(rules, list):
        raise RuleConfigError("rules must be a list")
    seen: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise RuleConfigError("each rule must be a mapping")
        rule_id = rule.get("id")
        rule_type = rule.get("type")
        if not isinstance(rule_id, str) or not rule_id.strip() or rule_id in seen:
            raise RuleConfigError(f"rule ids must be unique non-empty strings: {rule_id!r}")
        if rule_type not in SUPPORTED_RULES:
            raise RuleConfigError(f"unsupported rule type for {rule_id}: {rule_type!r}")
        if rule_type == "component_value":
            if not isinstance(rule.get("component"), str) or not isinstance(rule.get("value"), dict) or not isinstance(rule["value"].get("unit"), str) or not any(key in rule["value"] for key in ("equals", "min", "max")):
                raise RuleConfigError(f"{rule_id}: component_value requires component and value.unit")
        elif rule_type == "pin_connected_to":
            if not all(isinstance(rule.get(key), str) for key in ("component", "pin", "net")):
                raise RuleConfigError(f"{rule_id}: pin_connected_to requires component, pin, and net")
        elif rule_type == "passive_between":
            value = rule.get("value")
            if not isinstance(rule.get("nets"), list) or len(rule["nets"]) != 2 or not all(isinstance(item, str) for item in rule["nets"]):
                raise RuleConfigError(f"{rule_id}: passive_between requires two named nets")
            if not isinstance(value, dict) or not isinstance(value.get("unit"), str) or not any(key in value for key in ("equals", "min", "max")):
                raise RuleConfigError(f"{rule_id}: passive_between requires value.unit")
        elif rule_type == "nets_distinct":
            anchors = rule.get("anchors")
            if not isinstance(anchors, list) or len(anchors) != 2 or not all(isinstance(item, dict) and isinstance(item.get("component"), str) and isinstance(item.get("pin"), str) for item in anchors):
                raise RuleConfigError(f"{rule_id}: nets_distinct requires two component/pin anchors")
        seen.add(rule_id)
    return document


def load_rules(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise RuleConfigError(f"rules file does not exist: {path}")
    if yaml is None:
        raise RuleConfigError("PyYAML is required to read YAML rules")
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuleConfigError(f"invalid YAML: {exc}") from exc
    return validate_rules_document(document)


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


def _base_result(rule: dict[str, Any], status: str, observed: Any, explanation: str, **extra: Any) -> dict[str, Any]:
    return {
        "rule_id": rule["id"],
        "severity": rule.get("severity", "error"),
        "status": status,
        "expected": {k: v for k, v in rule.items() if k not in {"id", "type", "severity", "description", "source"}},
        "observed": observed,
        "affected": extra.pop("affected", []),
        "source": rule.get("source"),
        "explanation": explanation,
        **extra,
    }


def _coverage_unknown(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any] | None:
    coverage = snapshot.get("coverage") or {}
    if coverage.get("complete") is False:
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
    kind = rule.get("component_kind") or component.get("kind")
    actual = parse_value(component.get("value_raw"), kind)
    expected_unit = expected.get("unit")
    if actual is None or not isinstance(expected_unit, str):
        return _base_result(rule, "UNKNOWN", {"value_raw": component.get("value_raw"), "parsed": actual}, "器件值或单位无法可靠解析", affected=[component["key"]])
    if actual[1] != expected_unit:
        return _base_result(rule, "UNKNOWN", {"value": actual, "expected_unit": expected_unit}, "实际值和期望单位不一致", affected=[component["key"]])
    passed = True
    if "equals" in expected:
        passed = actual[0] == float(expected["equals"])
    if "min" in expected:
        passed = passed and actual[0] >= float(expected["min"])
    if "max" in expected:
        passed = passed and actual[0] <= float(expected["max"])
    status = "PASS" if passed else "FAIL"
    explanation = "器件值满足约束" if passed else "器件值不满足约束"
    return _base_result(rule, status, {"value_si": actual[0], "unit": actual[1], "value_raw": component.get("value_raw")}, explanation, affected=[component["key"]])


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
        return _base_result(rule, "UNKNOWN", {"pin": pin}, "引脚不存在或规则缺少唯一网络", affected=[component["key"]])
    actual_net = pin.get("net_name") or pin.get("net_id")
    passed = actual_net == expected_net
    return _base_result(rule, "PASS" if passed else "FAIL", {"net": actual_net, "pin": pin.get("number")}, "引脚网络满足约束" if passed else "引脚连接到错误网络", affected=[component["key"]])


def _check_passive_between(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    unknown = _coverage_unknown(rule, snapshot)
    if unknown:
        return unknown
    target_nets = rule.get("nets")
    expected_value = rule.get("value") or {}
    if not isinstance(target_nets, list) or len(target_nets) != 2 or not isinstance(expected_value, dict):
        raise RuleConfigError(f"{rule['id']}: passive_between requires exactly two nets and a value mapping")
    qualifying: list[dict[str, Any]] = []
    for component in _components(snapshot):
        if rule.get("component_kind") and component.get("kind") != rule.get("component_kind"):
            continue
        pins = component.get("pins") or []
        connected = {_net_token(pin) for pin in pins if _net_token(pin)}
        if len(pins) != 2 or connected != {str(target_nets[0]), str(target_nets[1])}:
            continue
        parsed = parse_value(component.get("value_raw"), component.get("kind"))
        if parsed is None or parsed[1] != expected_value.get("unit"):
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
    status = "PASS" if passed else "FAIL"
    return _base_result(rule, status, {"qualifying_count": len(qualifying), "components": [c["refdes"] for c in qualifying]}, "存在满足路径约束的无源器件" if passed else "没有足够的满足条件的无源器件", affected=[c["key"] for c in qualifying])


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
        token = _net_token(pin)
        if token is None:
            return _base_result(rule, "UNKNOWN", {"anchor": anchor}, "锚点引脚没有可用网络", affected=[component["key"]])
        observed.append(token)
        affected.append(component["key"])
    passed = observed[0] != observed[1]
    return _base_result(rule, "PASS" if passed else "FAIL", {"net_tokens": observed}, "两个锚点网络不同" if passed else "两个锚点被同一网络合并", affected=affected)


def _check_native_drc(rule: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    evidence = (snapshot.get("evidence") or {}).get("native_drc")
    if not isinstance(evidence, list) or not evidence:
        return _base_result(rule, "UNKNOWN", None, "快照没有经验证的原生 DRC 结果")
    if any(item.get("status") == "ERROR" for item in evidence if isinstance(item, dict)):
        return _base_result(rule, "UNKNOWN", {"pages": evidence}, "原生 DRC 至少一个图页返回错误")
    violations = [violation for page in evidence if isinstance(page, dict) for violation in (page.get("violations") or [])]
    counts = {level: sum(1 for violation in violations if isinstance(violation, dict) and violation.get("type") == level) for level in ("fatalError", "error", "warn")}
    allow_warnings = bool(rule.get("allow_warnings", False))
    passed = counts["fatalError"] == 0 and counts["error"] == 0 and (allow_warnings or counts["warn"] == 0)
    return _base_result(rule, "PASS" if passed else "FAIL", {"pages": len(evidence), "violations": counts}, "原生 DRC 没有阻断性违规" if passed else "原生 DRC 存在违规", affected=[])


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
    return _base_result(rule, "UNKNOWN", None, "当前版本尚未接入经验证的原生 ERC/DRC 结果")


def check_snapshot(snapshot: dict[str, Any], rules_document: dict[str, Any]) -> dict[str, Any]:
    results = [_check_one(rule, snapshot) for rule in rules_document.get("rules", [])]
    results.sort(key=lambda item: item["rule_id"])
    counts = {status: sum(result["status"] == status for result in results) for status in ("PASS", "FAIL", "UNKNOWN", "ERROR", "SKIP")}
    blocking = any(result["status"] in {"UNKNOWN", "ERROR"} or (result["status"] == "FAIL" and result.get("severity", "error") == "error") for result in results)
    exit_code = 2 if any(result["status"] in {"UNKNOWN", "ERROR"} for result in results) else (1 if any(result["status"] == "FAIL" and result.get("severity", "error") == "error" for result in results) else 0)
    return {
        "schema_version": 1,
        "project": snapshot.get("project"),
        "snapshot_sha256": snapshot.get("source", {}).get("project_sha256"),
        "results": results,
        "summary": {"counts": counts, "blocking": blocking, "exit_code": exit_code},
    }
