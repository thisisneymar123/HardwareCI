"""Read the legacy KiCad 5 PCB + exported Eeschema netlist used by the DDR study.

Not a general importer. Only the selected front-side BGAs are path endpoints.
Trace lengths describe XY centre lines, not barrel, package or propagation delay.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

import networkx as nx
import sexpdata

from ..errors import HardwareCIError


def children(node, tag):
    return [v for v in node if isinstance(v, list) and v and str(v[0]) == tag]


def one(node, tag):
    matches = children(node, tag)
    if len(matches) != 1:
        raise HardwareCIError(f"expected exactly one {tag} in {node[0]}")
    return matches[0]


def parse(raw, root):
    tree = sexpdata.loads(raw.decode("utf-8"), nil=None, true=None)
    if str(tree[0]) != root:
        raise HardwareCIError(f"expected {root}")
    return tree


def read_netlist(raw):
    tree = parse(raw, "export")
    if str(one(tree, "version")[1]) != "D":
        raise HardwareCIError("unsupported Eeschema netlist version")
    pins, values, mpns = {}, {}, {}
    for part in children(one(tree, "components"), "comp"):
        ref = str(one(part, "ref")[1])
        if ref in values:
            raise HardwareCIError(f"duplicate reference {ref}")
        values[ref] = str(one(part, "value")[1])
        for fields in children(part, "fields"):
            for entry in children(fields, "field"):
                if str(one(entry, "name")[1]) == "MPN":
                    if ref in mpns or len(entry) != 3:
                        raise HardwareCIError(f"ambiguous MPN: {ref}")
                    mpns[ref] = str(entry[2])
    for net in children(one(tree, "nets"), "net"):
        for node in children(net, "node"):
            pin = str(one(node, "ref")[1]), str(one(node, "pin")[1])
            if pin in pins or pin[0] not in values:
                raise HardwareCIError(f"ambiguous netlist endpoint {pin}")
            pins[pin] = str(one(net, "name")[1])
    return pins, values, mpns


@dataclass
class Board:
    layers: list[str]
    counts: dict
    parts: dict = field(default_factory=dict)
    balls: dict = field(default_factory=dict)
    segments: dict = field(default_factory=lambda: defaultdict(list))
    vias: dict = field(default_factory=lambda: defaultdict(dict))


def _ball(module, pad, layer):
    x, y, angle = (one(module, "at")[1:] + [0])[:3]
    px, py = one(pad, "at")[1:3]
    if angle % 90 or str(one(module, "layer")[1]) != layer or str(one(pad, "layers")[1]) != layer:
        raise HardwareCIError("unsupported BGA placement")
    pos = complex(x, y) + complex(px, py) * (-1j) ** (angle // 90)
    return round(pos.real, 6), round(pos.imag, 6), layer


def read_board(raw, refs, bga_refs, signals):
    tree = parse(raw, "kicad_pcb")
    if one(tree, "version")[1] != 20171130 or children(tree, "arc"):
        raise HardwareCIError("only legacy straight-track KiCad 5 boards are supported")
    layers = [str(v[1]) for v in one(tree, "layers")[1:] if 0 <= v[0] <= 31]
    nets = {v[1]: str(v[2]) for v in children(tree, "net")}
    modules, segments, vias = (children(tree, t) for t in ("module", "segment", "via"))
    sizes = {"modules": len(modules), "nets": len(nets), "tracks": len(segments) + len(vias)}
    if (
        len(nets) != len(children(tree, "net"))
        or len(set(nets.values())) != len(nets)
        or any(one(one(tree, "general"), k)[1] != v for k, v in sizes.items())
    ):
        raise HardwareCIError("incomplete PCB inventory")
    if not signals.issubset(nets.values()) or any(
        str(one(z, "net_name")[1]) in signals for z in children(tree, "zone")
    ):
        raise HardwareCIError("missing signal or unsupported signal zone")
    board = Board(layers, {**sizes, "segments": len(segments), "vias": len(vias)})
    for module in modules:
        text = {str(v[1]): str(v[2]) for v in children(module, "fp_text")}
        ref = text["reference"]
        pins = {}
        for pad in children(module, "pad"):
            number = str(pad[1])
            name = None
            if children(pad, "net"):
                _, code, name = one(pad, "net")
                name = str(name)
                if nets[code] != name or (name in signals and ref not in refs):
                    raise HardwareCIError(f"unexpected pad/net binding {ref}.{number}")
            if ref not in refs:
                continue
            if not number or number in pins:
                raise HardwareCIError(f"ambiguous pad {ref}.{number}")
            pins[number] = name
            if ref in bga_refs and name in signals:
                board.balls[ref, number] = _ball(module, pad, layers[0])
        if ref in refs:
            if ref in board.parts or not pins:
                raise HardwareCIError(f"ambiguous footprint {ref}")
            board.parts[ref] = {"value": text["value"], "pins": pins}
    if refs != board.parts.keys():
        raise HardwareCIError("missing scoped footprints")
    for line in segments:
        name = nets[one(line, "net")[1]]
        if name in signals:
            layer = str(one(line, "layer")[1])
            if layer not in layers:
                raise HardwareCIError(f"invalid track layer {layer}")
            board.segments[name].append((tuple(one(line, "start")[1:]), tuple(one(line, "end")[1:]), layer))
    for via in vias:
        name = nets[one(via, "net")[1]]
        if name in signals:
            point = tuple(one(via, "at")[1:])
            if (
                list(map(str, one(via, "layers")[1:])) != [layers[0], layers[-1]]
                or point in board.vias[name]
                or not isinstance(via[1], list)
            ):
                raise HardwareCIError(f"unsupported via on {name}")
            board.vias[name][point] = one(via, "size")[1] / 2
    return board


def measure_paths(segments, vias, balls, controller):
    """Trace each sink independently. Never substitute summed multi-drop copper."""
    graph = nx.Graph()

    def node(xy, layer):
        return (*xy, "via" if xy in vias else layer)

    for start, end, layer in segments:
        a, b = node(start, layer), node(end, layer)
        if a == b or graph.has_edge(a, b):
            return {"status": "UNKNOWN", "reason": "degenerate or duplicate segment"}
        graph.add_edge(a, b, weight=math.dist(start, end))
    pads = {ref: node(xy[:2], xy[2]) for ref, xy in balls.items()}
    if controller not in pads or len(pads) < 2 or not all(p in graph for p in pads.values()):
        return {"status": "UNKNOWN", "reason": "missing BGA endpoint"}
    # Some legacy tracks stop inside the via land, not at its centre. Only
    # bridge a unique such contact between separate islands of the same net.
    contacts = []
    for pt in sorted(graph):
        if pt[2] == "via" or graph.degree[pt] != 1:
            continue
        near = [(*xy, "via") for xy, radius in vias.items() if math.dist(pt[:2], xy) <= radius]
        if len(near) > 1:
            return {"status": "UNKNOWN", "reason": "ambiguous via contact"}
        if near and near[0] in graph and not nx.has_path(graph, pt, near[0]):
            graph.add_edge(pt, near[0], weight=0)
            contacts.append({"end": pt, "via": near[0][:2]})
    if not nx.is_tree(graph) or any((*xy, "via") not in graph for xy in vias):
        return {"status": "UNKNOWN", "reason": "disconnected route, cycle or orphan via"}
    lengths = nx.single_source_dijkstra_path_length(graph, pads[controller])
    return {
        "status": "TRACED",
        "paths_mm": {ref: round(lengths[pad], 6) for ref, pad in pads.items() if ref != controller},
        "via_contacts": contacts,
        "segments": len(segments),
        "vias": len(vias),
        "layers": sorted({s[2] for s in segments}),
    }
