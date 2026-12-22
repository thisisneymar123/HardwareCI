"""Self-contained trace viewer. All geometry comes from the pinned PCB."""

import json
from pathlib import Path


def write_report(out, summary, board, routes):
    geometry = {}
    for name, tracks in sorted(board.segments.items()):
        # Coordinates in mm, kept in the same frame as the original board.
        geometry[name] = {
            "lines": " ".join(f"M{x},{y}L{u},{v}" for (x, y), (u, v), layer in tracks),
            "vias": list(board.vias[name]),
            "pads": [
                pos[:2] for (ref, pin), pos in board.balls.items() if board.parts[ref]["pins"][pin] == name
            ],
        }
    data = json.dumps(
        {"summary": summary, "routes": routes, "geometry": geometry}, ensure_ascii=False, allow_nan=False
    ).replace("<", "\\u003c")
    template = Path(__file__).with_name("ddr3.html").read_text("utf-8")
    (out / "index.html").write_text(template.replace("__REPORT__", data), encoding="utf-8")
