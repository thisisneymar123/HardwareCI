"""Approved, isolated EasyEDA width correction with independent disk readback."""

from __future__ import annotations

from pathlib import Path

from .. import h618
from ..adapters.easyeda import EasyEDAAdapter
from ..errors import HardwareCIError
from ..pcb import audit, design_hash, isolated_copy, script
from ..pcb_report import write_pcb_html
from ..reporting import write_json
from .planner import digest


def check_approval(plan: dict, approval: str, source_hash: str) -> None:
    if not isinstance(plan, dict) or not approval or approval != plan.get("plan_sha256"):
        raise HardwareCIError("full reviewed PCB plan SHA-256 required")
    if digest({k: v for k, v in plan.items() if k != "plan_sha256"}) != approval:
        raise HardwareCIError("approved PCB plan changed")
    if source_hash != h618.FILES[h618.PROJECT] or plan.get("base_project_hash") != source_hash:
        raise HardwareCIError("wrong H618 source revision")


def verify_readback(plan: dict, before: dict, after: dict) -> dict:
    """Compare native objects, not the container's volatile DB metadata."""
    intended = {op["id"]: op for op in plan["operations"]}
    expected = {}
    for row in before["lines"]:
        key = row[0]
        if key in expected:
            raise HardwareCIError("duplicate original line")
        expected[key] = list(row)
        if key in intended:
            expected[key][2] = intended[key]["after_mil"]
    observed = {line[0]: line for line in after["lines"]}
    if len(observed) != len(after["lines"]) or not intended.keys() <= expected.keys():
        raise HardwareCIError("ambiguous line identity after reopen")
    wrong = [
        key for key in sorted(expected.keys() | observed.keys()) if expected.get(key) != observed.get(key)
    ]
    changes = [
        {"id": row[0], "net": row[1], "before_mil": row[2], "after_mil": observed[row[0]][2]}
        for row in before["lines"]
        if row[0] in observed and row[2] != observed[row[0]][2]
    ]

    def objects(data):
        return {
            "pcb": data["pcb"],
            "layers": sorted(data["layers"], key=lambda l: l["id"]),
            "components_pads": sorted(data["components"], key=lambda c: c["id"]),
            "netlist": data["netlist"],
            "rules": data["cfg"],
            "net_rules": data["netrules"],
            "schematic": data["schematic"],
            "nets": sorted(data["nets"], key=lambda n: n["net"]),
            "ddr_pads": data["ddrPads"],
            **{k: sorted(data[k], key=lambda r: r[0]) for k in ("vias", "arcs", "pours", "fills")},
        }

    original, reopened = objects(before), objects(after)

    # Refill can change polygon fragments. Require all original pours, their
    # boundaries, and nonempty filled copper on the same layers after reboot.
    def copper(data):
        return sorted((key, layer) for key, layer, n in data["copper"] if n > 0)

    unchanged = {key: original[key] == reopened[key] for key in original}
    expected_pours = sorted((p[0], p[2]) for p in before["pours"])
    unchanged["filled_pour_ids"] = bool(expected_pours) and expected_pours == copper(before) == copper(after)
    geometries = [{(key, layer): sha for key, layer, sha in d["copper_geometry"]} for d in (before, after)]
    changed = [
        key
        for key, layer in expected_pours
        if geometries[0].get((key, layer)) != geometries[1].get((key, layer))
    ]
    unchanged["non_top_copper"] = all(sorted(g) == expected_pours for g in geometries) and all(
        layer == 1 for key, layer in expected_pours if key in changed
    )
    return {
        "line_count": len(observed),
        "width_changes": changes,
        "unexpected_line_ids": wrong,
        "repoured_geometry_changes": [
            {"net": p[1], "layer": p[2], "id": p[0]} for p in before["pours"] if p[0] in changed
        ],
        "unchanged": unchanged,
        "matches": not wrong and all(unchanged.values()) and {c["id"] for c in changes} == intended.keys(),
    }


def apply_widths(adapter: EasyEDAAdapter, source: Path, out: Path, plan: dict, approval: str) -> dict:
    source, out = source.absolute(), out.absolute()
    if source.suffix.lower() != ".eprj2" or out.resolve().is_relative_to(source.resolve().parent):
        raise HardwareCIError("choose an isolated output directory outside the .eprj2 source")
    sha = design_hash(source)
    check_approval(plan, approval, sha)
    out.mkdir(parents=True, exist_ok=False)
    result = {
        "schema_version": 1,
        "status": "REPAIR_FAILED",
        "plan_sha256": approval,
        "source_hash_before": sha,
        "reasons": [],
        "scope": "H618 SDC track width only",
        "manufacturing_release": False,
        "si_timing": "NOT_RUN",
    }
    reasons = result["reasons"]
    try:
        pre, original = audit(adapter, source, out / "before", h618.PCB)
        if (
            pre.get("plan_sha256") != approval
            or pre["pin_check"]["status"] not in {"PASS", "REVIEW"}
            or pre["schematic"]["by_severity"].get("error")
            or original["pcbCount"] != 1
        ):
            raise HardwareCIError("fresh native inspection did not reproduce the approved plan")
        regenerated = h618.width_plan(sha, h618.PCB, original, pre["pcb_drc"]["findings"])
        if regenerated != plan:
            raise HardwareCIError("wrong or stale PCB plan")
        work = isolated_copy(source, out / "edit-session", sha)
        mutation, evidence = adapter._invoke(
            work,
            script("pcb_width.js", {"pcb": h618.PCB, "operations": regenerated["operations"]}),
            verify_session=True,
        )
        result["mutation"] = {**mutation, "evidence": evidence}
        if (
            mutation["saved"] is not True
            or mutation["pcb"] != h618.PCB
            or mutation["modified"] != [op["id"] for op in regenerated["operations"]]
            or sorted(mutation["rebuilt"]) != sorted([p[0], 1] for p in original["pours"] if p[2] == 1)
            or not mutation["rebuilt"]
        ):
            raise HardwareCIError("incomplete save or repour confirmation")
        # .save() returning true is not evidence of persistence. Open a byte
        # copy of the saved file in a different session with no in-memory state.
        saved_hash = design_hash(work)
        post, reopened = audit(adapter, work, out / "after", h618.PCB)
        result.update(
            {
                "saved_sha256": saved_hash,
                "before": "before/report.json",
                "after": "after/report.json",
                "violations": [pre["pcb_drc"]["violations"], post["pcb_drc"]["violations"]],
                "ratlines": [pre["pcb_drc"]["ratlines"], post["pcb_drc"]["ratlines"]],
                "pin_check": post["pin_check"],
                "diff": verify_readback(plan, original, reopened),
            }
        )
        sessions = [s["cli"]["session_id"] for s in (pre["evidence"], evidence, post["evidence"])]
        versions = {s["cli"]["version"] for s in (pre["evidence"], evidence, post["evidence"])}
        if len(set(sessions)) != 3 or len(versions) != 1:
            reasons.append("inconsistent native sessions")
        if saved_hash == sha or post["project_sha256"] != saved_hash:
            reasons.append("persistence not established")
        if post["exit_code"] != 0 or post["pcb_drc"]["gate"] is not True or post["pcb_drc"]["ratlines"]:
            reasons.append("native checks failed after reopening")
        if (
            not result["diff"]["matches"]
            or pre["pin_check"] != post["pin_check"]
            or pre["ddr3l"] != post["ddr3l"]
        ):
            reasons.append("readback differs from the approved scope")
        if not reasons and design_hash(source) == sha:
            final = isolated_copy(work, out / "verified-copy", saved_hash)
            h618.write_notice(final.parent, approval)
            result["isolated_project"] = final.relative_to(out).as_posix()
    except (HardwareCIError, OSError, ValueError, KeyError, TypeError) as exc:
        reasons.append(str(exc))
    try:
        result["source_hash_after"] = design_hash(source)
        if result["source_hash_after"] != sha:
            reasons.append("source changed during repair")
    except (HardwareCIError, OSError) as exc:
        reasons.append(str(exc))
    if not reasons and "isolated_project" in result:
        result["status"] = "VERIFIED_FIX"
    write_json(out / "repair.json", result)
    if result["status"] == "VERIFIED_FIX":
        write_pcb_html(out / "index.html", post, reopened, repair=result, before=pre["pcb_drc"])
    return result
