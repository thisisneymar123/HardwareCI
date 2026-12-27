"""A local report of the actual EDA readback; do not commit the embedded geometry."""

import json
from pathlib import Path

from . import h618


def write_pcb_html(path: Path, report: dict, data: dict, *, repair=None, before=None) -> None:
    context = {
        "title": "H618 / DDR3L"
        if data["pcb"]["uuid"] == h618.PCB
        else data["pcb"].get("board") or data["pcb"]["name"],
        "report": report,
        "repair": repair,
        "before": before,
        "lines": data["lines"],
        "vias": [[v[1], v[2], v[3], v[5]] for v in data["vias"]],
    }
    payload = json.dumps(context, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("pcb.html").read_text("utf-8")
    path.write_text(template.replace("__PCB_REPORT__", payload), "utf-8", newline="\n")
