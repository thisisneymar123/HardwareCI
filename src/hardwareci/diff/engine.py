"""Semantic, deterministic snapshot comparison."""

from __future__ import annotations

from typing import Any


def _net_token(pin: dict[str, Any]) -> str | None:
    return str(pin.get("net_name") or pin.get("net_id")) if (pin.get("net_name") or pin.get("net_id")) else None


def _component_map(snapshot: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    mapping: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    for component in snapshot.get("components") or []:
        # Project UUIDs are regenerated when a folder-based .eprj3 is copied
        # into an isolated repair case.  A refdes plus page is the stable
        # semantic identity for these comparisons; the original key remains
        # in the component payload for repair targeting.
        key = _component_identity(component)
        if key in mapping:
            duplicates.append(key)
        else:
            mapping[key] = component
    return mapping, duplicates


def _component_identity(component: dict[str, Any]) -> str:
    refdes = str(component.get("refdes") or "").strip()
    page_id = str(component.get("page_id") or "")
    if refdes:
        return f"{refdes}@{page_id}"
    return str(component.get("key") or f"unknown@{page_id}")


def _canonical_component(snapshot: dict[str, Any], token: Any) -> str:
    raw = str(token)
    for component in snapshot.get("components") or []:
        if raw == str(component.get("key")):
            return _component_identity(component)
    return raw


def _endpoints(snapshot: dict[str, Any], net: dict[str, Any]) -> frozenset[tuple[str, str]]:
    return frozenset((_canonical_component(snapshot, e.get("component")), str(e.get("pin"))) for e in net.get("endpoints") or [])


def diff_snapshots(base: dict[str, Any], head: dict[str, Any]) -> dict[str, Any]:
    base_components, base_dupes = _component_map(base)
    head_components, head_dupes = _component_map(head)
    events: list[dict[str, Any]] = []
    for key in sorted(set(base_dupes + head_dupes)):
        events.append({"type": "AMBIGUOUS_MATCH", "object": key, "detail": "component identity is duplicated"})

    for key in sorted(set(base_components) - set(head_components)):
        events.append({"type": "COMPONENT_REMOVED", "object": key, "before": base_components[key]})
    for key in sorted(set(head_components) - set(base_components)):
        events.append({"type": "COMPONENT_ADDED", "object": key, "after": head_components[key]})

    for key in sorted(set(base_components) & set(head_components)):
        before = base_components[key]
        after = head_components[key]
        if before.get("value_si") is not None and after.get("value_si") is not None:
            changed_value = before.get("value_si") != after.get("value_si") or before.get("value_unit") != after.get("value_unit")
        else:
            changed_value = before.get("value_raw") != after.get("value_raw")
        if changed_value:
            events.append({"type": "COMPONENT_VALUE_CHANGED", "object": key, "refdes": after.get("refdes"), "before": {"raw": before.get("value_raw"), "si": before.get("value_si"), "unit": before.get("value_unit")}, "after": {"raw": after.get("value_raw"), "si": after.get("value_si"), "unit": after.get("value_unit")}})
        if before.get("device_id") != after.get("device_id"):
            events.append({"type": "DEVICE_CHANGED", "object": key, "before": before.get("device_id"), "after": after.get("device_id")})
        if before.get("footprint") != after.get("footprint"):
            events.append({"type": "FOOTPRINT_CHANGED", "object": key, "before": before.get("footprint"), "after": after.get("footprint")})
        old_pins = {str(pin.get("number")): pin for pin in before.get("pins") or []}
        new_pins = {str(pin.get("number")): pin for pin in after.get("pins") or []}
        for pin_number in sorted(set(old_pins) | set(new_pins)):
            old_net = _net_token(old_pins[pin_number]) if pin_number in old_pins else None
            new_net = _net_token(new_pins[pin_number]) if pin_number in new_pins else None
            if old_net != new_net:
                events.append({"type": "PIN_CONNECTION_CHANGED", "object": f"{key}.{pin_number}", "before": old_net, "after": new_net})

    base_nets = {str(net.get("id") or net.get("name")): net for net in base.get("nets") or []}
    head_nets = {str(net.get("id") or net.get("name")): net for net in head.get("nets") or []}
    base_by_endpoints = {_endpoints(base, net): net for net in base_nets.values() if _endpoints(base, net)}
    head_by_endpoints = {_endpoints(head, net): net for net in head_nets.values() if _endpoints(head, net)}
    for endpoint_set in sorted(set(base_by_endpoints) & set(head_by_endpoints), key=lambda value: sorted(value)):
        old = base_by_endpoints[endpoint_set]
        new = head_by_endpoints[endpoint_set]
        if old.get("name") != new.get("name"):
            events.append({"type": "NET_RENAMED", "object": str(old.get("id")), "before": old.get("name"), "after": new.get("name"), "endpoints": sorted(endpoint_set)})
    for key, net in sorted(base_nets.items()):
        if key not in head_nets and _endpoints(base, net) not in head_by_endpoints:
            events.append({"type": "NET_ENDPOINTS_CHANGED", "object": key, "before": sorted(_endpoints(base, net)), "after": []})
    for key, net in sorted(head_nets.items()):
        if key not in base_nets and _endpoints(head, net) not in base_by_endpoints:
            events.append({"type": "NET_ENDPOINTS_CHANGED", "object": key, "before": [], "after": sorted(_endpoints(head, net))})
    if base.get("coverage") != head.get("coverage"):
        events.append({"type": "COVERAGE_CHANGED", "object": "coverage", "before": base.get("coverage"), "after": head.get("coverage")})

    coverage_complete = bool((base.get("coverage") or {}).get("complete")) and bool((head.get("coverage") or {}).get("complete"))
    return {
        "schema_version": 1,
        "comparable": coverage_complete and not (base_dupes or head_dupes),
        "base_project_sha256": base.get("source", {}).get("project_sha256"),
        "head_project_sha256": head.get("source", {}).get("project_sha256"),
        "events": events,
        "summary": {"event_count": len(events), "types": sorted({event["type"] for event in events})},
    }
