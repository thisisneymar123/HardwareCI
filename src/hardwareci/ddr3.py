"""Independent, pinned Zynq DDR3 reference test. Not an EasyEDA session."""

from __future__ import annotations

import copy
import hashlib
import math
import urllib.request
from collections import defaultdict
from pathlib import Path

from .adapters.kicad5 import Board, measure_paths, read_board, read_netlist
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .ir.normalize import parse_value
from .reporting import write_json
from .rules.engine import check_snapshot

REPO = "juliancoy/zynqPCB"
REV = "5cb7c703f831d22c567289728a168692498f59f9"
FILES = {
    "LICENSE": "099208fb16fcc2befc8d44ada8072d39b44c635417f9bf464dc6df7d70264b9d",
    "README.md": "59c40d675d668b366ca4cc8941d16ea5c9bf67ed2c9cfc528db04e33dbf3fcf2",
    "DDR3.sch": "ded9daa042b3758b75f08a2b232fbe94540d1f98ef29afa6ffcbdf9e0801fd57",
    "DFTBoard.net": "1011dba22d73cab5d5aa7fce76a9bc1ff3c9230bdde01c0ade93ebc806806a31",
    "DFTBoard.kicad_pcb": "47de818404869c9907b4abd017d671519739c747d1cd0543d7c4bc5f8279d892",
}
CONTROLLER = "U20"
MEMORY = ("U16", "U15")
BGAS = {CONTROLLER, *MEMORY}
RESISTORS = {f"R{i}" for i in range(46, 75)}
REFS = BGAS | RESISTORS
DATA = {f"DDR3_DQ{i}" for i in range(32)} | {f"DDR3_DM{i}" for i in range(4)}
STROBES = {f"DDR3_DQS{i}_{p}" for i in range(4) for p in "PN"}
SHARED = (
    {f"DDR3_A{i}" for i in range(15)}
    | {f"DDR3_BA{i}" for i in range(3)}
    | {f"DDR3_{n}" for n in ("RAS#", "CAS#", "WE#", "CKE", "CS#", "ODT", "DRST#", "CK_P", "CK_N")}
)
SIGNALS = DATA | STROBES | SHARED
SCOPE = "DT01-DDR3"


def fetch(directory: Path):
    directory.mkdir()
    inputs = {}
    for filename, sha in FILES.items():
        url = f"https://raw.githubusercontent.com/{REPO}/{REV}/{filename}"
        with urllib.request.urlopen(url, timeout=60) as response:
            raw = response.read(8 * 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != sha:
            raise HardwareCIError(f"BLOCKED: source SHA-256 mismatch: {filename}")
        (directory / filename).write_bytes(raw)
        inputs[filename] = raw
    return inputs


def nominal(value):
    # Only remove the explicit tolerance notation used by this pinned design.
    return value.removesuffix(" 1%")


def reference_rules(pins, values, pair_mm, lane_mm):
    rules = []
    for (ref, pin), net in sorted(pins.items()):
        if ref in REFS and (ref != CONTROLLER or net in SIGNALS or net == "/DDR3/VREF"):
            rules.append(
                {
                    "id": f"PIN-{ref}.{pin}",
                    "type": "pin_connected_to",
                    "component": ref,
                    "pin": pin,
                    "net": net,
                    "source": "DFTBoard.net",
                }
            )
    for ref in sorted(RESISTORS):
        parsed = parse_value(nominal(values[ref]), "resistor")
        if not parsed:
            raise HardwareCIError(f"unsupported resistor {ref}")
        rules.append(
            {
                "id": f"VALUE-{ref}",
                "type": "component_value",
                "component": ref,
                "component_kind": "resistor",
                "value": {"equals": parsed[0], "unit": "ohm"},
                "source": "DFTBoard.net",
            }
        )
    for i in range(4):
        dqs = [f"DDR3_DQS{i}_{p}" for p in "PN"]
        data = [f"DDR3_DQ{j}" for j in range(i * 8, i * 8 + 8)] + [f"DDR3_DM{i}"]
        rules.extend(
            [
                {
                    "id": f"DQS-{i}",
                    "type": "length_match",
                    "nets": dqs,
                    "max_skew_mm": pair_mm,
                    "severity": "warning",
                    "source": "screening-only",
                },
                {
                    "id": f"LANE-{i}",
                    "type": "ddr_byte_lane",
                    "nets": data,
                    "dqs": dqs,
                    "max_skew_mm": lane_mm,
                    "severity": "warning",
                    "source": "screening-only",
                },
            ]
        )
    return {"schema_version": 1, "scope": {"board": SCOPE}, "rules": rules}


def snapshot(board: Board, expected, variant):
    components, nets, balls = [], {}, defaultdict(dict)
    for ref, part in sorted(board.parts.items()):
        key = f"{SCOPE}:{ref}"
        pins = []
        for num, net in sorted(part["pins"].items()):
            pins.append({"number": num, "net_name": net})
            if not net:
                continue
            entry = nets.setdefault(net, {"name": net, "id": f"name:{net}", "endpoints": []})
            entry["endpoints"].append({"component": key, "pin": num})
            if ref in BGAS and net in SIGNALS:
                if ref in balls[net] or (ref, num) not in board.balls:
                    raise HardwareCIError(f"ambiguous ball for {net}")
                balls[net][ref] = board.balls[ref, num]
        components.append(
            {
                "key": key,
                "refdes": ref,
                "kind": "resistor" if ref in RESISTORS else "ic",
                "value_raw": nominal(part["value"]),
                "footprint_value": part["value"],
                "page_id": SCOPE,
                "fixed_part": True,
                "pins": pins,
            }
        )
    routes = {}
    for name in sorted(SIGNALS):
        actual = {(p["component"].split(":")[1], p["pin"]) for p in nets.get(name, {}).get("endpoints", [])}
        if not actual or actual != expected[name]:
            routes[name] = {"status": "UNKNOWN", "reason": "PCB and exported netlist endpoints disagree"}
            continue
        route = measure_paths(board.segments[name], board.vias[name], balls[name], CONTROLLER)
        routes[name] = route
        if name not in SHARED and route["status"] == "TRACED":
            (nets[name]["length_mm"],) = route["paths_mm"].values()
            nets[name]["length_source"] = "kicad5-xy-controller-to-memory"
    for name, route in routes.items():
        if name in nets:
            nets[name]["path_status"] = route["status"]
            nets[name]["via_count"] = len(board.vias[name])
    return {
        "schema_version": 1,
        "project": {"name": "DT01 DDR3", "board_id": SCOPE},
        "source": {
            "format": "KiCad 5 PCB",
            "commit": REV,
            "variant": variant,
            "project_sha256": FILES["DFTBoard.kicad_pcb"] if variant == "original" else None,
        },
        "coverage": {
            "complete": True,
            "pages_expected": 1,
            "pages_loaded": 1,
            "unresolved": [],
            "scope": "single PCB; DDR footprint and pad inventory only",
            "refs": sorted(REFS),
        },
        "components": components,
        "nets": list(nets.values()),
        "evidence": {"routes": routes, "pcb_drc": "NOT_RUN", "schematic_drc": "NOT_RUN"},
    }


def evaluate(board, expected, rules, variant):
    snap = snapshot(board, expected, variant)
    report = check_snapshot(snap, rules)
    rows = {r["rule_id"]: r for r in report["results"]}
    statuses = {key: row["status"] for key, row in rows.items()}
    for name, route in snap["evidence"]["routes"].items():
        statuses["PATH-" + name] = route["status"]
    return snap, report, rows, statuses


def _track_change(board, signal, *, remove=False):
    tracks = board.segments[signal]
    longest = max(tracks, key=lambda s: math.dist(s[0], s[1]))
    tracks.remove(longest)
    if not remove:
        a, b, layer = longest
        if a[0] != b[0]:
            raise HardwareCIError("expected a vertical segment for the detour")
        c, d = (a[0] + 3, a[1]), (b[0] + 3, b[1])
        tracks.extend([(a, c, layer), (c, d, layer), (d, b, layer)])


def inject(board, case):
    if case in ("cross-byte", "reverse-dqs"):
        pins = board.parts["U16"]["pins"]
        a, b = ("E3", "D7") if case == "cross-byte" else ("F3", "G3")
        pins[a], pins[b] = pins[b], pins[a]
    elif case == "vtt":
        board.parts["R51"]["pins"]["2"] = "GND"
    elif case == "zq":
        board.parts["R46"]["value"] = "24 1%"
    elif case == "dq-delay":
        _track_change(board, "DDR3_DQ0")
    elif case == "dqs-delay":
        _track_change(board, "DDR3_DQS0_P")
    elif case == "trace-gap":
        _track_change(board, "DDR3_DQ23", remove=True)
    elif case == "clock-via":
        del board.vias["DDR3_CK_P"][min(board.vias["DDR3_CK_P"])]
    else:
        raise HardwareCIError("unknown variant")


# Expected new diagnostics are fixed before running the variants; existing
# baseline warnings, unrelated failures and generic exceptions cannot score.
CASES = {
    "cross-byte": ("U16 跨字节交换 DQ0 / DQ8", {"PIN-U16.E3": "FAIL", "PIN-U16.D7": "FAIL"}),
    "reverse-dqs": ("U16 反接 DQS0 P / N", {"PIN-U16.F3": "FAIL", "PIN-U16.G3": "FAIL"}),
    "vtt": ("R51 端接由 VTT 改接地", {"PIN-R51.2": "FAIL"}),
    "zq": ("R46 校准电阻 240 → 24 Ω", {"VALUE-R46": "FAIL"}),
    "dq-delay": ("DQ0 路径增加 6 mm", {"LANE-0": "FAIL"}),
    "dqs-delay": ("DQS0_P 路径增加 6 mm", {"DQS-0": "FAIL"}),
    "trace-gap": ("移除 DQ23 最长线段", {"PATH-DDR3_DQ23": "UNKNOWN", "LANE-2": "UNKNOWN"}),
    "clock-via": ("移除 CK_P 的一颗过孔", {"PATH-DDR3_CK_P": "UNKNOWN"}),
}
COMBINED = ("cross-byte", "vtt", "zq", "trace-gap", "clock-via")


def score(baseline, current, want):
    # A broken route can invalidate an already flagged lane. Require a new,
    # independently detected route loss as well as the propagated UNKNOWN.
    new_loss = any(
        k.startswith("PATH-") and v == "UNKNOWN" and baseline.get(k) == "TRACED" for k, v in want.items()
    )
    return all(
        current.get(k) == v
        and (
            baseline.get(k) in ("PASS", "TRACED")
            or (new_loss and v == "UNKNOWN" and baseline.get(k) == "FAIL")
        )
        for k, v in want.items()
    )


def controls(board, expected, rules, original, baseline):
    reordered = copy.deepcopy(board)
    for tracks in reordered.segments.values():
        tracks.reverse()
    snap, _, _, status = evaluate(reordered, expected, rules, "order-only")
    control = {"same_verdicts": status == baseline, "diff": diff_snapshots(original, snap)}
    combined = copy.deepcopy(board)
    for case in COMBINED:
        inject(combined, case)
    snap, _, _, status = evaluate(combined, expected, rules, "combined")
    hits = {case: score(baseline, status, CASES[case][1]) for case in COMBINED}
    return control, {"detected": hits, "diff": diff_snapshots(original, snap)}


def run_ddr3(out: Path, pair_mm=0.5, lane_mm=2.5):
    from .ddr3_report import write_report

    if out.exists() or any(not math.isfinite(x) or not 0 < x <= 1e30 for x in (pair_mm, lane_mm)):
        raise HardwareCIError("use a new output folder and positive finite screening limits")
    out.mkdir(parents=True)
    inputs = fetch(out / "source")
    pins, values, mpns = read_netlist(inputs["DFTBoard.net"])
    expected = {n: {pin for pin, name in pins.items() if name == n} for n in SIGNALS}
    for n, connections in expected.items():
        devices = {ref for ref, pin in connections if ref in BGAS}
        if (
            CONTROLLER not in devices
            or len(devices) != (3 if n in SHARED else 2)
            or len(connections) != (3 if n == "DDR3_CKE" else 4 if n in SHARED else 2)
        ):
            raise HardwareCIError(f"unexpected DDR3 topology: {n}")
    rules = reference_rules(pins, values, pair_mm, lane_mm)
    board = read_board(inputs["DFTBoard.kicad_pcb"], REFS, BGAS, SIGNALS)
    identity = {}
    for ref in MEMORY:
        pcb_value, mpn = board.parts[ref]["value"], mpns.get(ref)
        identity[ref] = {
            "pcb_value": pcb_value,
            "netlist_value": values[ref],
            "mpn": mpn,
            "status": "UNKNOWN" if not mpn else "MATCH" if pcb_value == values[ref] == mpn else "REVIEW",
        }
    if len(board.layers) != 8 or any(
        len(board.parts[r]["pins"]) != (484 if r == CONTROLLER else 96 if r in MEMORY else 2) for r in REFS
    ):
        raise HardwareCIError("unexpected stack or footprint inventory")
    original, report, rows, baseline = evaluate(board, expected, rules, "original")
    routes = original["evidence"]["routes"]
    write_json(out / "rules.json", rules)
    write_json(out / "snapshot.json", original)
    write_json(out / "checks.json", report)
    negative, combined = controls(board, expected, rules, original, baseline)
    stable = negative["same_verdicts"] and negative["diff"]["comparable"] and not negative["diff"]["events"]
    write_json(out / "variants" / "order-only.json", negative)
    write_json(out / "variants" / "combined.json", combined)
    faults = []
    for case, (description, want) in CASES.items():
        variant = copy.deepcopy(board)
        inject(variant, case)
        snap, _, diagnostics, statuses = evaluate(variant, expected, rules, case)
        delta = {k: v for k, v in statuses.items() if baseline.get(k) != v}
        hit = score(baseline, statuses, want)
        faults.append(
            {
                "case": case,
                "description": description,
                "expected": want,
                "changed": delta,
                "before": {k: baseline[k] for k in delta},
                "detected": hit,
            }
        )
        write_json(
            out / "variants" / f"{case}.json",
            {
                **faults[-1],
                "diff": diff_snapshots(original, snap),
                "diagnostics": {
                    k: diagnostics[k] if k in diagnostics else snap["evidence"]["routes"][k[5:]]
                    for k in delta
                },
            },
        )
    clocks = {}
    for ref in MEMORY:
        p, n = (routes["DDR3_CK_" + suffix].get("paths_mm", {}).get(ref) for suffix in "PN")
        skew = round(abs(p - n), 6) if None not in (p, n) else None
        clocks[ref] = {
            "p_mm": p,
            "n_mm": n,
            "skew_mm": skew,
            "review": skew > pair_mm if skew is not None else None,
        }
    traced = sum(route["status"] == "TRACED" for route in routes.values())
    hits = sum(f["detected"] for f in faults)
    result = {
        "mode": "KICAD5_SOURCE_STUDY",
        "repository": REPO,
        "commit": REV,
        "sha256": FILES,
        "inventory": board.counts,
        "copper_layers": board.layers,
        "signals": len(SIGNALS),
        "signal_pads": sum(map(len, expected.values())),
        "traced": traced,
        "ddr_segments": sum(map(len, board.segments.values())),
        "ddr_vias": sum(map(len, board.vias.values())),
        "via_contact_nets": [n for n, r in routes.items() if r.get("via_contacts")],
        "limits_mm": {"pair": pair_mm, "byte": lane_mm},
        "clock": clocks,
        "memory_identity": identity,
        "baseline": report["summary"],
        "screening": {k: v for k, v in rows.items() if v["severity"] == "warning"},
        "variants": faults,
        "detected": hits,
        "combined": combined["detected"],
        "order_control": stable,
        "native_drc": "NOT_RUN",
        "timing": "NOT_RUN",
        "exit_code": 2
        if traced != len(SIGNALS)
        else report["summary"]["exit_code"]
        or int(hits != len(CASES) or not stable or not all(combined["detected"].values())),
    }
    write_json(out / "summary.json", result)
    write_report(out, result, board, routes)
    return result
