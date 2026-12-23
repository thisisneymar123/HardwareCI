"""Pinned, noncommercial EasyEDA Pro reference. No design data is bundled."""

from __future__ import annotations

import math
import re
from collections import Counter

from .errors import HardwareCIError
from .repair.planner import digest

REPO = "xiangfeng681-lang/h618-devboard"
REV = "2bf78f7e61c3030c3f64cfe739f35f61074f028e"
PROJECT = "h618\u5f00\u53d1\u677f.eprj2"
PCB = "6e8c6ecae6cd1994"
FILES = {
    "LICENSE": "8374c04438f99b2828704541b4febdb0d93ff8bc1f775bef36d60586c7c0ecf6",
    "README.md": "7f45acd528aecc75dd8cf62d0b0b7e57efda358090b09a61c91f89b4d69f8c7b",
    PROJECT: "6367aa874347f5c8c1fb19d38f3c67d11dcd1eecac6e1c3b888c120a89223a31",
}


def require_baseline(report: dict, data: dict) -> None:
    """Reject truncated extraction even if the subset still contains the 19 errors."""
    counts = {
        "components": 260,
        "nets": 281,
        "lines": 10751,
        "vias": 1168,
        "pours": 13,
        "arcs": 0,
        "fills": 83,
    }
    sheets = {p["uuid"] for p in data["schematic"]["sheets"]}
    pins = report["pin_check"]
    if (
        report["inventory"] != counts
        or report["pcb_count"] != 1
        or len(report["copper_layers"]) != 6
        or sheets != {"c658427db806c6d8", "55e750cf20346f11"}
        or len(data["copper_geometry"]) != counts["pours"]
        or report["schematic"]["by_severity"] != {"warn": 2}
        or report["ddr3l"].get("receiver_paths") != 72
        or pins.get("matched_connected") != 1642
        or pins.get("connected") != 1642
        or pins.get("schematic_pins") != 1728
        or pins.get("pad_records") != 1837
    ):
        raise HardwareCIError("BLOCKED: native H618 baseline is incomplete or changed")


def write_notice(folder, plan_hash: str) -> None:
    text = (
        "H618 Devboard (c) 2026 xiangfeng681-lang\n"
        f"Source: https://github.com/{REPO}/tree/{REV}\n"
        "Original and local adaptation: CC BY-NC-SA 4.0\n"
        "https://creativecommons.org/licenses/by-nc-sa/4.0/\n"
        "HardwareCI: 19 SDC0/SDC1 top-layer widths set to 5.9 mil; top copper refilled.\n"
        f"Plan SHA-256: {plan_hash}\n"
        "Local review copy only. No electrical, timing, manufacturing or hardware qualification.\n"
    )
    with (folder / "NOTICE.txt").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def width_plan(source_sha256: str, pcb_uuid: str, data: dict, errors: list[dict]) -> dict:
    """All or nothing: only this revision's SDC classes, never a general auto-router."""
    if source_sha256 != FILES[PROJECT] or pcb_uuid != PCB:
        raise HardwareCIError("BLOCKED: width policy is only for the pinned native H618 revision")
    if data["gate"] is not False or len(errors) != 19 or data["rats"]["total"] != 0:
        raise HardwareCIError("BLOCKED: unexpected initial DRC or ratlines")
    rule = data["cfg"]["config"]["Physics"]["Track"]["50"]
    top = rule["form"]["data"]["1"]
    if (
        rule["unit"] != "mil"
        or rule["form"]["status"] != 1
        or top != {"defaultValue": 5.9, "minValue": 4, "maxValue": 5.9}
    ):
        raise HardwareCIError("BLOCKED: unrecognized top-layer width constraint")
    members = {}
    for group in data["netrules"]:
        if group["type"] == "netClass" and group["name"] in {"SDC0_50R", "SDC1_50R"}:
            for sub in group["sub"]:
                if sub["type"] == "net" and group["Track"] == sub["Track"] == "50":
                    members.setdefault(sub["name"], []).append(group["name"])
    # The displayed eNNNN suffix is NOT the stable ID accepted by the primitive API.
    by_id = {row[0]: row for row in data["lines"]}
    if len(by_id) != len(data["lines"]):
        raise HardwareCIError("BLOCKED: ambiguous line identity")
    changes = []
    for err in errors:
        obj = err.get("objs") or []
        params = err.get("explanation", {}).get("param", {})
        if not (
            err.get("errorType") == "Physical Error"
            and err.get("errorObjType") == "Track"
            and err.get("ruleName") == "50"
            and params.get("type") == "TrackError"
            and len(obj) == 1
            and obj[0] in by_id
        ):
            raise HardwareCIError("BLOCKED: unexpected DRC finding or missing line")
        key, net, width, x1, y1, x2, y2, layer, locked = by_id[obj[0]]
        if not (
            re.fullmatch(r"SDC[01]_(?:D[0-3]|CLK|CMD)", net)
            and members.get(net) == [net[:4] + "_50R"]
            and layer == 1
            and locked is False
            and width == (6 if net.startswith("SDC0") else 10)
            and params.get("width") == f"{width:g}mil"
            and all(math.isfinite(n) for n in (x1, y1, x2, y2))
        ):
            raise HardwareCIError("BLOCKED: line does not match SDC width policy")
        changes.append(
            {
                "op": "set_track_width",
                "id": key,
                "net": net,
                "layer": layer,
                "geometry_mil": [x1, y1, x2, y2],
                "locked": False,
                "before_mil": width,
                "after_mil": top["defaultValue"],
            }
        )
    if len({c["id"] for c in changes}) != 19 or Counter(c["before_mil"] for c in changes) != {6: 14, 10: 5}:
        raise HardwareCIError("BLOCKED: duplicate or unexpected SDC targets")
    plan = {
        "schema_version": 1,
        "policy": "h618-sdc-top-v1",
        "base_project_hash": source_sha256,
        "scope": {"pcb": pcb_uuid, "rule": "50", "top_layer_mil": top},
        "status": "DRY_RUN_ONLY",
        "requires_approval": True,
        "isolated_copy_only": True,
        "operations": sorted(changes, key=lambda c: c["id"]),
        "postconditions": [
            "rebuild_copper",
            "save_and_reopen",
            "strict_pcb_drc",
            "zero_ratlines",
            "verify_only_approved_width_changes",
        ],
    }
    plan["plan_sha256"] = digest(plan)
    return plan
