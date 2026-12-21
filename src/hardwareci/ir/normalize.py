"""Normalize EDA output into a small, deterministic HardwareCI IR."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


_VALUE_RE = re.compile(
    r"^\s*(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"(?P<suffix>[a-zA-ZµμΩΩ]*)\s*$"
)
_EMBEDDED_RE = re.compile(
    r"^\s*(?P<whole>\d+)(?P<prefix>[kKmM])(?P<fraction>\d+)\s*"
    r"(?P<unit>Ω|Ω|ohm|Ohm|[a-zA-Z]*)\s*$"
)


def parse_value(raw: Any, kind: str | None = None) -> tuple[float, str] | None:
    """Parse common resistor/capacitor values into SI units.

    The original text is kept in the snapshot; this helper only supplies a
    comparable numeric value when the type and unit are sufficiently clear.
    """

    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().replace("Ω", "ohm").replace("Ω", "ohm")
    if not text:
        return None
    lower_kind = (kind or "").lower()
    expected_unit = "farad" if lower_kind in {"capacitor", "cap"} else "ohm"

    embedded = _EMBEDDED_RE.match(text)
    if embedded and lower_kind in {"resistor", "res", ""}:
        whole = float(embedded.group("whole"))
        fraction = embedded.group("fraction")
        number = whole + float(fraction) / (10 ** len(fraction))
        prefix = embedded.group("prefix").lower()
        multiplier = 1_000 if prefix == "k" else 1_000_000
        return round(number * multiplier, 15), "ohm"

    match = _VALUE_RE.match(text)
    if not match:
        return None
    number = float(match.group("number"))
    suffix = match.group("suffix").lower()
    suffix = suffix.replace("ohms", "ohm")
    if suffix in {"", "r"}:
        if lower_kind and lower_kind not in {"resistor", "res"}:
            return None
        return round(number, 15), expected_unit

    if suffix in {"ohm", "r"}:
        return round(number, 15), "ohm"
    if suffix in {"k", "kohm", "kr"}:
        return round(number * 1_000, 15), "ohm"
    if suffix in {"meg", "mohm", "m"} and lower_kind in {"resistor", "res", ""}:
        return round(number * 1_000_000, 15), "ohm"
    if suffix in {"g", "gohm"}:
        return round(number * 1_000_000_000, 15), "ohm"

    if lower_kind in {"capacitor", "cap", ""}:
        cap_multipliers = {"f": 1.0, "mf": 1e-3, "uf": 1e-6, "µf": 1e-6,
                           "μf": 1e-6, "nf": 1e-9, "pf": 1e-12}
        if suffix in cap_multipliers:
            return round(number * cap_multipliers[suffix], 15), "farad"
    return None


def classify_kind(refdes: str, raw_kind: Any, raw_name: Any, value_raw: Any) -> str | None:
    hint = " ".join(str(v) for v in (raw_kind, raw_name, value_raw) if v).lower()
    prefix = (refdes or "").strip().upper()[:1]
    if prefix == "R" or "resistor" in hint or "resistance" in hint:
        return "resistor"
    if prefix == "C" or "capacitor" in hint or "capacitance" in hint:
        return "capacitor"
    if prefix == "L" or "inductor" in hint:
        return "inductor"
    if prefix in {"D", "Q", "U", "J", "Y", "F"}:
        return {"D": "diode", "Q": "transistor", "U": "ic", "J": "connector",
                "Y": "crystal", "F": "fuse"}[prefix]
    return None


def project_sha256(project: Path) -> str:
    """Hash all project files in stable relative-path order."""
    if project.is_dir():
        root = project
        files = [p for p in root.rglob("*") if p.is_file()]
    else:
        root = project.parent
        # A folder-based project can sit next to archives, previews, or README
        # files. Hash only the index and known project-data trees.
        files = [project]
        for dirname in ("sch", "pcb", "panel"):
            folder = root / dirname
            if folder.exists():
                files.extend(p for p in folder.rglob("*") if p.is_file())
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix().lower()):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(rel).to_bytes(8, "big"))
        digest.update(rel)
        data = path.read_bytes()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def _endpoint_key(component: str, pin: str) -> tuple[str, str]:
    return str(component), str(pin)


def snapshot_from_payload(payload: dict[str, Any], project: Path, client_version: str | None) -> dict[str, Any]:
    """Convert adapter payload into sorted JSON IR."""

    raw_components = payload.get("components") or []
    components: list[dict[str, Any]] = []
    nets_by_name: dict[str, dict[str, Any]] = {}
    for raw in raw_components:
        refdes = str(raw.get("refdes") or raw.get("designator") or "").strip()
        raw_value = raw.get("value_raw", raw.get("value"))
        kind = raw.get("kind") or classify_kind(refdes, raw.get("kind_hint"), raw.get("name"), raw_value)
        parsed = parse_value(raw_value, kind)
        if kind is None and parsed:
            kind = "resistor" if parsed[1] == "ohm" else ("capacitor" if parsed[1] == "farad" else None)
        value_si, value_unit = parsed if parsed else (None, None)
        key = str(raw.get("key") or raw.get("id") or f"{refdes}@{raw.get('page_id', '')}")
        pins: list[dict[str, Any]] = []
        for pin in raw.get("pins") or []:
            number = str(pin.get("number", ""))
            net_name = pin.get("net_name") or pin.get("net")
            net_name = str(net_name) if net_name else None
            normalized_pin = {
                "number": number,
                "name": pin.get("name"),
                "net_id": str(pin.get("net_id")) if pin.get("net_id") else None,
                "net_name": net_name,
            }
            pins.append(normalized_pin)
            if net_name:
                net = nets_by_name.setdefault(net_name, {"id": f"name:{net_name}", "name": net_name, "endpoints": []})
                endpoint = {"component": key, "pin": number}
                if endpoint not in net["endpoints"]:
                    net["endpoints"].append(endpoint)
        components.append({
            "key": key,
            "refdes": refdes,
            "page_id": str(raw.get("page_id")) if raw.get("page_id") else None,
            "device_id": raw.get("device_id"),
            "kind": kind,
            "value_raw": str(raw_value) if raw_value is not None else None,
            "value_si": value_si,
            "value_unit": value_unit,
            "footprint": raw.get("footprint"),
            "pins": sorted(pins, key=lambda p: p["number"]),
        })

    # Preserve adapter-reported nets too; they may contain a net with no parsed
    # component endpoints and are important evidence for incomplete coverage.
    for raw_net in payload.get("nets") or []:
        name = raw_net.get("name")
        net_id = str(raw_net.get("id") or f"name:{name}")
        key = str(name) if name else net_id
        net = nets_by_name.setdefault(key, {"id": net_id, "name": name, "endpoints": []})
        for endpoint in raw_net.get("endpoints") or []:
            item = {"component": str(endpoint.get("component")), "pin": str(endpoint.get("pin"))}
            if item not in net["endpoints"]:
                net["endpoints"].append(item)

    pages = payload.get("pages") or []
    loaded_pages = payload.get("loaded_pages") or payload.get("loadedPages") or []
    unresolved = list(payload.get("unresolved") or [])
    coverage = payload.get("coverage") or {}
    coverage = {
        "complete": bool(coverage.get("complete", not unresolved and len(loaded_pages) == len(pages))),
        "pages_expected": int(coverage.get("pages_expected", len(pages))),
        "pages_loaded": int(coverage.get("pages_loaded", len(loaded_pages))),
        "unresolved": sorted(str(item) for item in unresolved),
    }
    project_info = payload.get("project") or {}
    source = {
        "adapter": "easyeda",
        "client_version": client_version,
        "project_path": str(project),
        "project_sha256": project_sha256(project),
    }
    snapshot = {
        "schema_version": 1,
        "project": {
            "name": project_info.get("friendlyName") or project_info.get("name") or project.stem,
            "project_id": project_info.get("uuid"),
            "board_id": (payload.get("boards") or [{}])[0].get("name") if payload.get("boards") else None,
        },
        "source": source,
        "coverage": coverage,
        "components": sorted(components, key=lambda c: (c["refdes"], c["key"])),
        "nets": sorted(
            ({**net, "endpoints": sorted(net["endpoints"], key=lambda e: (e["component"], e["pin"]))} for net in nets_by_name.values()),
            key=lambda n: (str(n.get("name") or ""), str(n.get("id") or "")),
        ),
        "evidence": {
            "pages": [{"uuid": p.get("uuid"), "name": p.get("name")} for p in pages],
            "loaded_pages": [{"uuid": p.get("uuid"), "name": p.get("name")} for p in loaded_pages],
            "netlist_type": "JLCEDA",
        },
    }
    if "native_drc" in payload:
        snapshot["evidence"]["native_drc"] = payload.get("native_drc")
    return json.loads(json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
