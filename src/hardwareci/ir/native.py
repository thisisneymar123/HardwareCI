"""Adapt a verified, single-PCB JLCEDA audit to the same IR as CLI checks."""

from __future__ import annotations

from collections import defaultdict

from ..errors import HardwareCIError
from .normalize import covered, normalize_payload


def _require(condition, problem):
    if not condition:
        raise HardwareCIError("UNKNOWN · " + problem)


def _part(uid, item, owners):
    props = item["props"]
    ref = props.get("Designator")
    _require(
        isinstance(uid, str)
        and uid
        and uid == props.get("Unique ID")
        and isinstance(ref, str)
        and ref
        and ref == ref.strip()
        and (uid, ref) in owners,
        "网表和图页的器件身份不一致",
    )
    # A multi-unit IC can occupy several sheets but has one physical pin map.
    pages = sorted(owners.pop((uid, ref)))
    page = "+".join(pages)
    pins = []
    for pin in item["pinInfoMap"].values():
        _require(
            pin.get("number") not in (None, "")
            and "net" in pin
            and (pin["net"] is None or isinstance(pin["net"], str)),
            "缺少引脚号或引脚网络",
        )
        pins.append(
            {
                "number": str(pin["number"]),
                "name": pin.get("name"),
                "net_name": pin["net"],
            }
        )
    return {
        "refdes": ref,
        "key": f"{page}:{uid}",
        "page_id": page,
        "unique_id": uid,
        "device_id": props.get("Device"),
        "device_name": props.get("DeviceName"),
        "kind": props.get("HardwareCI Kind"),
        "kind_hint": props.get("DeviceName"),
        "name": props.get("Name"),
        "value_raw": props.get("Value"),
        "footprint": props.get("FootprintName") or props.get("Footprint"),
        "value_policy": props.get("HardwareCI Value Policy"),
        "fixed_part": any(
            props.get(k)
            for k in (
                "Supplier Part",
                "Manufacturer Part",
                "Part Number",
                "LCSC Part Name",
            )
        ),
        "pins": pins,
    }


def snapshot_from_audit(report: dict, data: dict, native_sha: str) -> dict:
    sch = data.get("schematic")
    _require(
        sch and not data.get("incomplete_schematic") and sch.get("uuid"),
        "关联原理图缺失或图页不完整，不能运行设计规则",
    )
    _require(
        data["pcb"] == report["pcb"] and report["pin_check"]["status"] != "UNKNOWN",
        "板卡或引脚身份未核实",
    )
    sheets = sch["sheets"]
    pages = [{"uuid": p["uuid"], "name": p["name"]} for p in sheets]
    ids = [p["uuid"] for p in sheets]
    _require(
        ids
        and len(set(ids)) == len(sheets)
        and all(isinstance(i, str) and i and "+" not in i for i in ids)
        and report["schematic"]["pages"] == [p["name"] for p in sheets],
        "图页数量或身份不一致",
    )
    owners = defaultdict(set)
    for sheet in sheets:
        for uid, ref in sheet["parts"]:
            owners[uid, ref].add(sheet["uuid"])
    parts = [_part(k, v, owners) for k, v in sch["components"].items()]
    _require(
        not owners and len(parts) == report["pin_check"]["components"],
        "器件未全部映射到网表",
    )
    board = data["pcb"]
    # A disconnected pad or an open route is not evidence of a matched length.
    routed = (
        report["pin_check"]["status"] in {"PASS", "REVIEW"}
        and not report["pcb_drc"]["ratlines"]
    )
    payload = {
        "boards": [{"name": board["uuid"]}],
        "pages": pages,
        "loaded_pages": pages,
        "coverage": {"complete": True},
        "components": parts,
        "pcbs": [
            {**board, "nets": data["nets"] if routed else [], "drc": report["pcb_drc"]}
        ],
        "native_drc": {
            "scope": "schematic",
            "page_ids": ids,
            "status": "OK",
            "violations": sch["drc"],
        },
    }
    source = {
        "adapter": "easyeda",
        "project_sha256": report["project_sha256"],
        "client_version": report["evidence"]["cli"]["version"],
        "native_sha256": native_sha,
        "schematic_uuid": sch["uuid"],
    }
    snapshot = normalize_payload(payload, source, board["name"])
    snapshot["evidence"].update(report["evidence"])
    _require(covered(snapshot), "器件位号或引脚缺失、重复")
    return snapshot
