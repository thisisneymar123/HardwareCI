"""Geometry review for the H618 reference, independent of the native DRC gate."""

from __future__ import annotations

import math
from collections import defaultdict
from itertools import combinations, pairwise

from .errors import HardwareCIError

MEMORY = {f"U{i}" for i in range(3, 11)}
PAIRS = ["SDQS0", "SDQS1", "SDQS2", "SDQS3", "SCK"]
SIGNALS = (
    {f"SDQ{i}" for i in range(32)}
    | {f"SDQM{i}" for i in range(4)}
    | {name + side for name in PAIRS for side in "PN"}
)
MIL_MM = 0.0254


def _projection(center, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((center[0] - a[0]) * dx + (center[1] - a[1]) * dy) / (dx * dx + dy * dy)
    if not 0 < t < 1:
        return a if t <= 0 else b
    return (a[0] + t * dx, a[1] + t * dy, a[2])


def trace(lines, vias, pads, *, geometry: dict | None = None):
    """Planar track length to each receiver. Via barrels and pad interiors add no length."""
    import networkx as nx

    g = nx.Graph()
    ends = defaultdict(float)
    for _, _, width, x, y, u, v, layer, _ in sorted(lines):
        a, b = (x, y, layer), (u, v, layer)
        if a == b or g.has_edge(a, b) or width <= 0:
            return {"status": "UNKNOWN", "reason": "duplicate or zero segment"}
        g.add_edge(a, b, weight=math.dist(a, b))
        for end in (a, b):
            ends[end] = max(ends[end], width / 2)
    # A via can meet the middle of a trace, not just its endpoint. Project
    # only within the actual circular land; never jump a positive copper gap.
    contacts = []
    for via in vias:
        key, _, x, y, drill, diameter, kind, *_ = via
        if kind != 0 or not 0 < drill < diameter:
            return {"status": "UNKNOWN", "reason": "unsupported via"}
        contacts.append((key, (x, y), None, diameter / 2))
    for ref, (_, _, x, y, layer, shape) in pads.items():
        if shape[0] != "ELLIPSE" or shape[1] != shape[2] or shape[1] <= 0:
            return {"status": "UNKNOWN", "reason": "unsupported BGA land"}
        contacts.append((ref, (x, y), layer, shape[1] / 2))
    edges = list(g.edges)
    initial = {pt: i for i, comp in enumerate(nx.connected_components(g)) for pt in comp}
    splits = defaultdict(set)
    joins = []
    for key, center, layer, radius in contacts:
        nearest = {}
        for a, b in edges:
            if layer is not None and layer != a[2]:
                continue
            p = _projection(center, a, b)
            dist = math.dist(center, p[:2])
            if dist <= radius:
                island = initial[a]
                hit = (dist, p, a, b)
                if island not in nearest or hit < nearest[island]:
                    nearest[island] = hit
        if not nearest or (layer is None and len({hit[1][2] for hit in nearest.values()}) < 2):
            return {"status": "UNKNOWN", "reason": "unresolved pad or via: " + key}
        for dist, p, a, b in nearest.values():
            splits[a, b].add(p)
            joins.append((key, p, dist))
    for (a, b), points in splits.items():
        g.remove_edge(a, b)
        order = sorted({a, b, *points}, key=lambda p: math.dist(a, p))
        for start, end in pairwise(order):
            g.add_edge(start, end, weight=math.dist(start, end))
    for key, p, _ in joins:
        g.add_edge(key, p, weight=0)
    # Some tuned straight sections terminate just inside another round end.
    # Account explicitly for those overlaps, only on the same copper layer.
    links = []
    for a, b in combinations(sorted(p for p in ends if g.degree[p] == 1), 2):
        gap = math.dist(a, b)
        if a[2] == b[2] and gap <= ends[a] + ends[b] and not nx.has_path(g, a, b):
            g.add_edge(a, b, weight=0)
            links.append(round(gap, 6))
    if "U1" not in g or not nx.is_tree(g) or len(pads) < 2:
        return {"status": "UNKNOWN", "reason": "route is not a single unambiguous tree"}
    lengths = nx.single_source_dijkstra_path_length(g, "U1")
    if geometry is not None:
        # Highlight the actual branch, not every stub on a multi-drop clock.
        # Zero-length graph joins through pads, vias and overlaps are not traces.
        for ref in sorted(pads.keys() - {"U1"}):
            geometry[ref] = [
                [*a[:2], *b[:2], a[2]]
                for a, b in pairwise(nx.shortest_path(g, "U1", ref))
                if g[a][b]["weight"] > 0
            ]
    return {
        "status": "TRACED_XY",
        "paths_mm": {ref: round(lengths[ref] * MIL_MM, 6) for ref in sorted(pads) if ref != "U1"},
        "overlapping_ends_mil": links,
        "max_land_offset_mil": round(max(j[2] for j in joins), 6),
        "vias": len(vias),
        "segments": len(lines),
    }


def review(data: dict, *, geometry: dict | None = None) -> dict:
    """Check design identities, then distinguish net totals from receiver-specific paths."""
    routes = defaultdict(list)
    vias = defaultdict(list)
    pads = defaultdict(dict)
    for line in data["lines"]:
        routes[line[1]].append(line)
    for via in data["vias"]:
        vias[via[1]].append(via)
    components = {c["props"]["Designator"]: c for c in data["schematic"]["components"].values()}
    for ref, pins in data["ddrPads"]:
        for pin in pins:
            num, net = pin[:2]
            if net not in SIGNALS:
                continue
            if ref in pads[net] or components[ref]["pinInfoMap"][num]["net"] != net:
                raise HardwareCIError("ambiguous or mismatched DDR endpoint")
            pads[net][ref] = pin
    if set(pads) != SIGNALS or any("U1" not in part for part in pads.values()):
        raise HardwareCIError("missing H618 DDR signals")
    lengths = {n["net"]: n["length"] * MIL_MM for n in data["nets"] if n["net"] in SIGNALS}
    if set(lengths) != SIGNALS or not all(math.isfinite(v) and v > 0 for v in lengths.values()):
        raise HardwareCIError("missing H618 trace lengths")
    if not all(components[ref]["props"].get("Manufacturer Part") == "MT41K1G4RH-107:E" for ref in MEMORY):
        raise HardwareCIError("unexpected memory device")
    warnings = []
    pairs = data["netlist"]["differentialPair"]
    for prefix in PAIRS:
        positive, negative = prefix + "P", prefix + "N"
        matches = [p for p in pairs.values() if {p["positiveNet"], p["negativeNet"]} == {positive, negative}]
        if len(matches) != 1:
            raise HardwareCIError("missing or ambiguous DDR pair: " + prefix)
        if matches[0]["positiveNet"] != positive:
            warnings.append({"id": "PAIR_METADATA_REVERSED", "pair": prefix, "name": matches[0]["name"]})
        for net in (positive, negative):
            if components["U1"]["pinInfoMap"][pads[net]["U1"][0]]["name"] != net:
                raise HardwareCIError("controller signal mismatch: " + net)
            expected = ("CK" if prefix == "SCK" else "DQS") + ("#" if net == negative else "")
            for ref, pad in pads[net].items():
                if ref != "U1" and components[ref]["pinInfoMap"][pad[0]]["name"] != expected:
                    raise HardwareCIError("receiver polarity mismatch: " + ref + " " + net)
    lanes = []
    used = set()
    for i in range(4):
        strobe = "SDQS" + str(i)
        dqs = {strobe + side for side in "PN"}
        data_bits = {f"SDQ{j}" for j in range(8 * i, 8 * i + 8)}
        mask = "SDQM" + str(i)
        group = data_bits | dqs | {mask}
        refs = set(pads[strobe + "P"]) - {"U1"}
        if (
            len(refs) != 2
            or used & refs
            or not refs <= MEMORY
            or any(set(pads[n]) - {"U1"} != refs for n in dqs | {mask})
            or any(len(pads[n]) != 2 or not (set(pads[n]) & refs) for n in data_bits)
            or any(sum(ref in pads[n] for n in data_bits) != 4 for ref in refs)
        ):
            raise HardwareCIError("inconsistent H618 byte lane: " + str(i))
        used.update(refs)
        name = "DATAG" + str(i + 1)
        if set(data["netlist"]["equalLengthNetGroup"][name]["nets"]) != group:
            raise HardwareCIError("DDR length group membership mismatch: " + name)
        lo, hi = min(group, key=lengths.get), max(group, key=lengths.get)
        lanes.append(
            {
                "group": name,
                "receivers": sorted(refs),
                "shortest": lo,
                "longest": hi,
                "net_total_range_mm": round(lengths[hi] - lengths[lo], 6),
            }
        )
    if any(set(pads[n]) != MEMORY | {"U1"} for n in ("SCKP", "SCKN")):
        raise HardwareCIError("incomplete DDR clock endpoints")
    unsupported = {row[1] for kind in ("arcs", "pours", "fills") for row in data[kind]}
    paths = {}
    for net in sorted(SIGNALS):
        total = math.fsum(math.dist(row[3:5], row[5:7]) for row in routes[net]) * MIL_MM
        if net in unsupported or not math.isclose(total, lengths[net], abs_tol=1e-5):
            paths[net] = {"status": "UNKNOWN", "reason": "incomplete linear route coverage"}
        else:
            branches = geometry.setdefault(net, {}) if geometry is not None else None
            paths[net] = trace(routes[net], vias[net], pads[net], geometry=branches)
    endpoints = sum(len(p.get("paths_mm", {})) for p in paths.values())
    deltas = {}
    for name in PAIRS:
        pos = paths[name + "P"].get("paths_mm", {})
        neg = paths[name + "N"].get("paths_mm", {})
        deltas[name] = {ref: round(abs(pos[ref] - neg[ref]), 6) for ref in sorted(pos.keys() & neg.keys())}
    return {
        "status": "UNKNOWN" if endpoints != 72 else "REVIEW" if warnings else "TRACED_XY",
        "chips": sorted(used),
        "lanes": lanes,
        "warnings": warnings,
        "net_lengths_mm": {n: round(l, 6) for n, l in lengths.items()},
        "net_total_pair_delta_mm": {n: round(abs(lengths[n + "P"] - lengths[n + "N"]), 6) for n in PAIRS},
        "paths": paths,
        "receiver_paths": endpoints,
        "expected_receiver_paths": 72,
        "receiver_pair_delta_mm": deltas,
        "model": "XY trace centerlines only; no via Z, pad interior, package, impedance or timing model",
    }
