"""Semantic, deterministic snapshot comparison."""

from __future__ import annotations

import math
from typing import Any

from ..ir.normalize import covered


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
        pins = [p.get("number") for p in component.get("pins", [])]
        if key in mapping or not component.get("refdes") or len(pins) != len(set(pins)) or not all(pins):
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


def _connections(components: dict) -> dict[str, set[tuple[str, str]]]:
    # Derive pin and net events from one source. Copy-specific UUIDs are not net identities.
    nets: dict[str, set[tuple[str, str]]] = {}
    for key, component in components.items():
        for pin in component["pins"]:
            token = _net_token(pin)
            if token:
                nets.setdefault(token, set()).add((key, str(pin["number"])))
    return nets


def diff_snapshots(base: dict[str, Any], head: dict[str, Any]) -> dict[str, Any]:
    base_components, base_dupes = _component_map(base)
    head_components, head_dupes = _component_map(head)
    events: list[dict[str, Any]] = []
    for key in sorted(set(base_dupes + head_dupes)):
        events.append({"type": "AMBIGUOUS_MATCH", "object": key, "detail": "component identity is duplicated"})

    if not covered(base) or not covered(head) or base.get("coverage") != head.get("coverage"):
        events.append(
            {
                "type": "COVERAGE_CHANGED",
                "object": "coverage",
                "before": base.get("coverage"),
                "after": head.get("coverage"),
            }
        )
    if events:
        return _result(base, head, events, comparable=False)

    old_nets, new_nets = _connections(base_components), _connections(head_components)
    old_only = sorted(old_nets.keys() - new_nets.keys())
    new_only = sorted(new_nets.keys() - old_nets.keys())
    renames = {old: new for old in old_only for new in new_only if old_nets[old] == new_nets[new]}
    for old, new in renames.items():
        events.append(
            {
                "type": "NET_RENAMED",
                "object": old,
                "before": old,
                "after": new,
                "endpoints": sorted(old_nets[old]),
            }
        )
    for name in sorted((old_nets.keys() | new_nets.keys()) - renames.keys() - set(renames.values())):
        previous, current = old_nets.get(name, set()), new_nets.get(name, set())
        if previous != current:
            events.append(
                {
                    "type": "NET_ENDPOINTS_CHANGED",
                    "object": name,
                    "before": sorted(previous),
                    "after": sorted(current),
                }
            )

    for name in sorted(set(old_nets) & set(new_nets)):
        old_net = next((net for net in base.get("nets", []) if net.get("name") == name), None)
        new_net = next((net for net in head.get("nets", []) if net.get("name") == name), None)
        for field in ("length_mm", "impedance_ohm", "layer", "pair_id", "path_status", "via_count"):
            old_value, new_value = (old_net or {}).get(field), (new_net or {}).get(field)
            # Native PCB extraction may round a route at a different segment
            # boundary by a few micrometres. Treat that as format noise, while
            # retaining real length or impedance regressions.
            same_geometry = (
                field == "length_mm"
                and isinstance(old_value, (int, float))
                and isinstance(new_value, (int, float))
                and math.isclose(old_value, new_value, rel_tol=0, abs_tol=1e-3)
            )
            if old_net and new_net and old_value != new_value and not same_geometry:
                events.append({
                    "type": "NET_PROPERTY_CHANGED", "object": name, "field": field,
                    "before": old_value, "after": new_value,
                })

    for key in sorted(set(base_components) - set(head_components)):
        events.append({"type": "COMPONENT_REMOVED", "object": key, "before": base_components[key]})
    for key in sorted(set(head_components) - set(base_components)):
        events.append({"type": "COMPONENT_ADDED", "object": key, "after": head_components[key]})

    for key in sorted(set(base_components) & set(head_components)):
        before = base_components[key]
        after = head_components[key]
        if before.get("value_si") is not None and after.get("value_si") is not None:
            changed_value = before.get("value_si") != after.get("value_si") or before.get(
                "value_unit"
            ) != after.get("value_unit")
        else:
            changed_value = before.get("value_raw") != after.get("value_raw")
        if changed_value:
            events.append(
                {
                    "type": "COMPONENT_VALUE_CHANGED",
                    "object": key,
                    "refdes": after.get("refdes"),
                    "before": {
                        "raw": before.get("value_raw"),
                        "si": before.get("value_si"),
                        "unit": before.get("value_unit"),
                    },
                    "after": {
                        "raw": after.get("value_raw"),
                        "si": after.get("value_si"),
                        "unit": after.get("value_unit"),
                    },
                }
            )
        if before.get("device_id") != after.get("device_id"):
            events.append(
                {
                    "type": "DEVICE_CHANGED",
                    "object": key,
                    "before": before.get("device_id"),
                    "after": after.get("device_id"),
                }
            )
        if before.get("footprint") != after.get("footprint"):
            events.append(
                {
                    "type": "FOOTPRINT_CHANGED",
                    "object": key,
                    "before": before.get("footprint"),
                    "after": after.get("footprint"),
                }
            )
        for attr in ("unique_id", "fixed_part", "value_policy", "kind", "device_name"):
            if before.get(attr) != after.get(attr):
                events.append(
                    {
                        "type": "COMPONENT_IDENTITY_CHANGED",
                        "object": key,
                        "field": attr,
                        "before": before.get(attr),
                        "after": after.get(attr),
                    }
                )
        old_pins = {str(pin.get("number")): pin for pin in before.get("pins") or []}
        new_pins = {str(pin.get("number")): pin for pin in after.get("pins") or []}
        for pin_number in sorted(set(old_pins) | set(new_pins)):
            old_net = _net_token(old_pins[pin_number]) if pin_number in old_pins else None
            new_net = _net_token(new_pins[pin_number]) if pin_number in new_pins else None
            if renames.get(old_net, old_net) != new_net or (pin_number in old_pins) != (pin_number in new_pins):
                events.append(
                    {
                        "type": "PIN_CONNECTION_CHANGED",
                        "object": f"{key}.{pin_number}",
                        "before": old_net,
                        "after": new_net,
                    }
                )

    return _result(base, head, events, comparable=True)


def _result(base: dict, head: dict, events: list, comparable: bool) -> dict:
    return {
        "schema_version": 1,
        "comparable": comparable,
        "base_project_sha256": base.get("source", {}).get("project_sha256"),
        "head_project_sha256": head.get("source", {}).get("project_sha256"),
        "events": events,
        "summary": {"event_count": len(events), "types": sorted({event["type"] for event in events})},
    }
