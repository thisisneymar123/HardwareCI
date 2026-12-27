"""Normalize EDA output into a small, deterministic HardwareCI IR."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import stat
from decimal import Decimal, DecimalException
from pathlib import Path
from typing import Any

from ..errors import HardwareCIError


def parse_value(raw: Any, kind: str | None = None) -> tuple[float, str] | None:
    """Keep SI case significant. In particular 1m and 1M are not equivalent."""
    text = str(raw).strip().replace("Ω", "ohm").replace("Ω", "ohm")
    if len(text) > 64:
        return None
    embedded = re.fullmatch(r"(\d+)([rRkKmM])(\d+)\s*(?:[oO]hms?)?", text)
    if embedded:
        text = f"{embedded[1]}.{embedded[3]}{embedded[2]}"
    match = re.fullmatch(r"((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ]*)", text)
    if not match:
        return None
    suffix = match[2]
    if suffix.endswith(("f", "F")) and kind in {None, "", "cap", "capacitor"}:
        unit = "farad"
        exponent = {"": 0, "m": -3, "u": -6, "µ": -6, "μ": -6, "n": -9, "p": -12}.get(suffix[:-1])
    elif kind in {None, "", "res", "resistor"}:
        unit = "ohm"
        prefix = re.sub(r"(?i)(ohms?|r)$", "", suffix)
        exponent = {"": 0, "m": -3, "k": 3, "K": 3, "M": 6, "meg": 6, "Meg": 6, "G": 9}.get(prefix)
    else:
        return None
    if exponent is None:
        return None
    try:
        number = Decimal(match[1])
        value = float(number.scaleb(exponent))
    except (DecimalException, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or (number and not value):
        return None
    return value, unit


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
        return {"D": "diode", "Q": "transistor", "U": "ic", "J": "connector", "Y": "crystal", "F": "fuse"}[
            prefix
        ]
    return None


def project_files(project: Path) -> list[Path]:
    """Only folder-format design data. Never traverse links or junctions."""

    def check(path: Path) -> None:
        if (
            path.is_symlink()
            or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise HardwareCIError(f"linked project entry refused: {path}")

    def visit(path: Path):
        check(path)
        if path.is_dir():
            for child in path.iterdir():
                yield from visit(child)
        elif path.is_file():
            yield path
        else:
            raise HardwareCIError(f"unexpected project entry: {path}")

    check(project)
    if project.suffix.lower() != ".eprj3" or not project.is_file():
        raise HardwareCIError("expected a folder-format .eprj3 index")
    files = [project]
    for dirname in ("sch", "pcb", "panel"):
        folder = project.parent / dirname
        if folder.exists() or folder.is_symlink():
            files.extend(visit(folder))
    # Public HardwareCI sidecar for declared controlled-impedance targets.
    # It is not native measurement data; including it in the source hash keeps
    # its provenance explicit in every snapshot.
    sidecar = project.parent / "hardwareci-constraints.json"
    if sidecar.exists():
        check(sidecar)
        files.append(sidecar)
    return files


def copy_design(source: Path, destination: Path) -> Path:
    """Copy the same files included in project_sha256, to a new directory."""
    if destination.suffix.lower() != ".eprj3" or destination.resolve().is_relative_to(source.parent.resolve()):
        raise HardwareCIError("choose a new .eprj3 location outside the source directory")
    files = project_files(source)
    destination.parent.mkdir(parents=True, exist_ok=False)
    for path in files:
        target = destination if path == source else destination.parent / path.relative_to(source.parent)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    return destination


def project_sha256(project: Path) -> str:
    root = project.parent
    files = project_files(project)
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix().lower()):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(rel).to_bytes(8, "big"))
        digest.update(rel)
        data = path.read_bytes()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def covered(snapshot: dict) -> bool:
    c = snapshot.get("coverage") or {}
    count = c.get("pages_expected")
    components = snapshot.get("components")
    if not (
        c.get("complete") is True
        and type(count) is int
        and count > 0
        and type(c.get("pages_loaded")) is int
        and count == c["pages_loaded"]
        and c.get("unresolved") == []
        and isinstance(components, list)
        and components
    ):
        return False
    refs, keys = set(), set()
    for component in components:
        key, ref = component.get("key"), component.get("refdes")
        pins = [pin.get("number") for pin in component.get("pins", [])]
        if (
            not key
            or not ref
            or ref in refs
            or key in keys
            or not pins
            or not all(pins)
            or len(set(pins)) != len(pins)
        ):
            return False
        refs.add(ref)
        keys.add(key)
    return True


def snapshot_from_payload(payload: dict[str, Any], project: Path, client_version: str | None) -> dict[str, Any]:
    source = {
        "adapter": "easyeda",
        "client_version": client_version,
        "project_path": str(project),
        "project_sha256": project_sha256(project),
    }
    return normalize_payload(payload, source, project.stem)


def normalize_payload(payload: dict, source: dict, fallback_name: str) -> dict:
    """Convert verified adapter data to sorted IR, without reopening a historical project."""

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
                "net_id": pin.get("net_id") or (f"name:{net_name}" if net_name else None),
                "net_name": net_name,
            }
            pins.append(normalized_pin)
            if net_name:
                net = nets_by_name.setdefault(
                    net_name, {"id": f"name:{net_name}", "name": net_name, "endpoints": []}
                )
                endpoint = {"component": key, "pin": number}
                if endpoint not in net["endpoints"]:
                    net["endpoints"].append(endpoint)
        components.append(
            {
                "key": key,
                "refdes": refdes,
                "page_id": str(raw.get("page_id")) if raw.get("page_id") else None,
                "device_id": raw.get("device_id"),
                "device_name": raw.get("device_name"),
                "unique_id": raw.get("unique_id"),
                "value_policy": raw.get("value_policy"),
                "fixed_part": raw.get("fixed_part"),
                "kind": kind,
                "value_raw": str(raw_value) if raw_value is not None else None,
                "value_si": value_si,
                "value_unit": value_unit,
                "footprint": raw.get("footprint"),
                "pins": sorted(pins, key=lambda p: p["number"]),
            }
        )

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

    # EasyEDA reports PCB routing length in mil. Normalize to millimetres and
    # retain the original unit/source for an auditable report.
    pcb_evidence = []
    pcb_names_seen = set()
    for pcb in payload.get("pcbs") or []:
        pcb_row = {
            "uuid": pcb.get("uuid"),
            "name": pcb.get("name"),
            "nets": [],
            "lines": pcb.get("lines") or [],
            "drc": pcb.get("drc"),
        }
        for raw_net in pcb.get("nets") or []:
            name = raw_net.get("net") or raw_net.get("name")
            if not name:
                continue
            name = str(name)
            net = nets_by_name.setdefault(name, {"id": f"name:{name}", "name": name, "endpoints": []})
            length = raw_net.get("length")
            if name in pcb_names_seen:
                # The IR currently keys by net name, not board UUID. Never let
                # the last PCB silently supply a different board's length.
                net.pop("length_mm", None)
                net["length_source"] = "ambiguous-pcb-net"
            elif type(length) in (int, float) and math.isfinite(length) and length >= 0:
                net["length_mm"] = round(float(length) * 0.0254, 6)
                net["length_source"] = "easyeda-pcb-net-length"
            pcb_names_seen.add(name)
            pcb_row["nets"].append({"net": name, "length_mil": length})
        pcb_evidence.append(pcb_row)

    pages = payload.get("pages") or []
    loaded_pages = payload.get("loaded_pages") or payload.get("loadedPages") or []
    unresolved = list(payload.get("unresolved") or [])
    coverage = payload.get("coverage") or {}
    unresolved.extend(coverage.get("unresolved") or [])
    coverage = {
        "complete": (
            coverage.get("complete") is True
            and bool(pages)
            and bool(components)
            and {p["uuid"] for p in loaded_pages} == {p["uuid"] for p in pages}
        ),
        "pages_expected": int(coverage.get("pages_expected", len(pages))),
        "pages_loaded": int(coverage.get("pages_loaded", len(loaded_pages))),
        "unresolved": sorted(str(item) for item in unresolved),
    }
    project_info = payload.get("project") or {}
    snapshot = {
        "schema_version": 1,
        "project": {
            "name": project_info.get("friendlyName") or project_info.get("name") or fallback_name,
            "project_id": project_info.get("uuid"),
            "board_id": (payload.get("boards") or [{}])[0].get("name") if payload.get("boards") else None,
        },
        "source": source,
        "coverage": coverage,
        "components": sorted(components, key=lambda c: (c["refdes"], c["key"])),
        "nets": sorted(
            (
                {**net, "endpoints": sorted(net["endpoints"], key=lambda e: (e["component"], e["pin"]))}
                for net in nets_by_name.values()
            ),
            key=lambda n: (str(n.get("name") or ""), str(n.get("id") or "")),
        ),
        "evidence": {
            "pages": [{"uuid": p.get("uuid"), "name": p.get("name")} for p in pages],
            "loaded_pages": [{"uuid": p.get("uuid"), "name": p.get("name")} for p in loaded_pages],
            "netlist_type": "JLCEDA",
            "pcb": pcb_evidence,
        },
    }
    if "native_drc" in payload:
        snapshot["evidence"]["native_drc"] = payload.get("native_drc")
    return json.loads(json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
