"""Opt-in, native PCB DRC. Read using disposable local copies, even for .eprj2."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import tempfile
import threading
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from . import h618, native_ddr
from .adapters.easyeda import EasyEDAAdapter
from .errors import HardwareCIError
from .ir.normalize import copy_design, project_sha256
from .pcb_report import write_pcb_html
from .repair.planner import digest
from .reporting import write_json


def design_hash(project: Path) -> str:
    if not project.is_file() or project.is_symlink():
        raise HardwareCIError("expected a regular project file")
    if project.suffix.lower() == ".eprj3":
        return project_sha256(project)
    if project.suffix.lower() != ".eprj2":
        raise HardwareCIError("expected a native .eprj2 or .eprj3 project")
    if any(Path(str(project) + ext).exists() for ext in ("-wal", "-journal", "-shm")):
        raise HardwareCIError("close the .eprj2 file before auditing it")
    with project.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def isolated_copy(project: Path, folder: Path, expected_hash: str) -> Path:
    if folder.resolve().is_relative_to(project.resolve().parent):
        raise HardwareCIError("choose a new location outside the source folder")
    target = folder / project.name
    if project.suffix.lower() == ".eprj3":
        copy_design(project, target)
    elif project.suffix.lower() == ".eprj2":
        folder.mkdir(parents=True, exist_ok=False)
        with project.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    else:
        raise HardwareCIError("unsupported project format")
    if design_hash(target) != expected_hash:
        raise HardwareCIError("project changed during copy")
    return target


def script(name: str, options: dict) -> str:
    folder = Path(__file__).parent / "adapters"
    start = (folder / "pcb_open.js").read_text("utf-8")
    return (
        start.replace("__OPTIONS__", json.dumps(options, allow_nan=False))
        + "\n"
        + (folder / name).read_text("utf-8")
    )


def flatten_drc(group: list) -> list[dict]:
    """EasyEDA returns categories, subgroups, then actual objects. Never count groups."""
    if not isinstance(group, list):
        raise HardwareCIError("UNKNOWN: invalid PCB DRC result")
    result = []
    for item in group:
        if isinstance(item, dict) and "list" in item:
            if not item["list"]:
                raise HardwareCIError("UNKNOWN: empty PCB DRC subgroup")
            result.extend(flatten_drc(item["list"]))
        elif isinstance(item, dict) and item.get("errorType") and item.get("errorObjType"):
            result.append(item)
        else:
            raise HardwareCIError("UNKNOWN: unrecognized PCB DRC detail")
    return result


def drc_report(data: dict) -> dict:
    findings = flatten_drc(data["detail"])
    if type(data["gate"]) is not bool or data["gate"] == bool(findings):
        raise HardwareCIError("UNKNOWN: PCB DRC Boolean gate and detail tree disagree")
    total = data["rats"].get("total")
    if (
        type(total) is not int
        or total < 0
        or not isinstance(data["rats"]["items"], list)
        or total < len(data["rats"]["items"])
        or data["rats"].get("hasMore") is not (total > len(data["rats"]["items"]))
    ):
        raise HardwareCIError("UNKNOWN: missing ratline count")
    if not findings and total:
        raise HardwareCIError("UNKNOWN: clean gate but outstanding ratlines")
    return {
        "status": "FAIL" if findings else "PASS",
        "gate": data["gate"],
        "strict": True,
        "ratlines": total,
        "violations": len(findings),
        "by_category": dict(Counter(e["errorType"] for e in findings)),
        "findings": findings,
    }


def pin_check(data: dict) -> dict:
    """Compare connected (unique ID, designator, pin) across SCH, PCB netlist and actual pads."""
    if data.get("incomplete_schematic"):
        return {"status": "UNKNOWN", "reason": data["incomplete_schematic"]["reason"]}
    sch = data["schematic"]
    if not sch:
        return {"status": "UNKNOWN", "reason": data["schError"]}

    def pins(components):
        table = {}
        for uid, c in components.items():
            ref = c["props"]["Designator"]
            if not uid or not ref or not c.get("pinInfoMap"):
                raise HardwareCIError("UNKNOWN: missing component identity or pin map")
            for pin in c["pinInfoMap"].values():
                key = (uid, ref, str(pin["number"]))
                if key in table or not pin["number"] or "net" not in pin:
                    raise HardwareCIError("UNKNOWN: ambiguous pin data")
                table[key] = pin["net"] or ""
        return table

    sch_ids = {(uid, c["props"]["Designator"]) for uid, c in sch["components"].items()}
    pages = {tuple(part) for page in sch["sheets"] for part in page["parts"]}
    placed = [(c["uid"], c["ref"]) for c in data["components"]]
    board = data["netlist"]["components"]
    pcb_ids = {(uid, c["props"]["Designator"]) for uid, c in board.items()}
    if (
        not sch_ids
        or len(set(placed)) != len(placed)
        or len({ref for _, ref in placed}) != len(placed)
        or not sch_ids == pages == set(placed) == pcb_ids
    ):
        return {
            "status": "UNKNOWN",
            "reason": "component identities differ across pages, netlists or placements",
        }
    logical, physical = pins(sch["components"]), pins(board)
    pads = defaultdict(list)
    for c in data["components"]:
        for pad in c["pads"]:
            pads[c["uid"], c["ref"], str(pad["padNumber"])].append(pad["net"] or "")
    connected = {key for key, net in logical.items() if net}
    mismatches, missing_nc = [], []
    for key, net in sorted(logical.items()):
        if not net and key not in pads and key not in physical:
            missing_nc.append(list(key))
        elif physical.get(key) != net or set(pads.get(key, [])) != {net}:
            mismatches.append(
                {"pin": list(key), "schematic": net, "pcb": physical.get(key), "pads": pads.get(key, [])}
            )
    extra = (pads.keys() | physical.keys()) - logical.keys()
    extra_wired = [list(key) for key in sorted(extra) if physical.get(key) or any(pads.get(key, []))]
    status = "FAIL" if mismatches else "REVIEW" if missing_nc or extra else "PASS"
    return {
        "status": status if connected else "UNKNOWN",
        "components": len(placed),
        "schematic_pins": len(logical),
        "pad_records": sum(map(len, pads.values())),
        "connected": len(connected),
        "matched_connected": len(connected) - sum(bool(m["schematic"]) for m in mismatches),
        "mismatches": mismatches,
        "missing_unassigned": missing_nc,
        "pcb_only_pin_keys": len(extra),
        "pcb_only_connected": extra_wired,
    }


def signal_groups(data: dict) -> dict:
    """Describe declared pairs and length groups, without inferring timing or pin polarity."""
    by_net = defaultdict(list)
    for row in data["nets"]:
        by_net[row["net"]].append(row.get("length"))
    routed = {row[1] for kind in ("lines", "arcs") for row in data[kind]}

    def measure(name, nets):
        if not isinstance(nets, list) or not all(isinstance(n, str) and n for n in nets):
            nets = []
        members, lengths = [], []
        for net in nets:
            values = by_net.get(net, [])
            length = values[0] if len(values) == 1 else None
            valid = (net in routed and type(length) in (int, float)
                     and math.isfinite(length) and length > 0)
            mm = length * native_ddr.MIL_MM if valid else None
            if valid:
                lengths.append(mm)
            members.append({"net": net, "length_mm": round(mm, 6) if valid else None})
        complete = len(lengths) == len(nets) == len(set(nets)) and len(lengths) > 1
        return {
            "name": name, "members": members,
            "status": "MEASURED" if complete else "UNKNOWN",
            "spread_mm": round(max(lengths) - min(lengths), 6) if complete else None,
        }

    # Raw evidence is saved with sorted map keys. Group arrays must retain
    # identical order when recomputed from that file during report verification.
    netlist = data["netlist"]
    return {
        "pairs": [measure(p.get("name") or key, [p.get("positiveNet"), p.get("negativeNet")])
                  for key, p in sorted(netlist["differentialPair"].items())],
        "groups": [measure(g.get("name") or key, g.get("nets"))
                   for key, g in sorted(netlist["equalLengthNetGroup"].items())],
    }


def summarize(data: dict, sha: str, evidence: dict, *, geometry: dict | None = None) -> dict:
    if not data["pcb"]["uuid"] or not data["components"] or not data["nets"]:
        raise HardwareCIError("UNKNOWN: no populated PCB coverage")
    drc = drc_report(data)
    # A placed but unrouted board can have real, actionable native findings.
    # Never turn a missing routing extraction into a clean report.
    if not (data["lines"] or data["arcs"]) and not (drc["violations"] and drc["ratlines"]):
        raise HardwareCIError("UNKNOWN: no routed PCB coverage")
    # EPCB_LayerStatus: HIDDEN=2 is still manufactured; only NOT_USED=0 is absent.
    layers = [
        layer for layer in data["layers"]
        if layer["type"] in ("SIGNAL", "PLANE") and layer["layerStatus"] in (1, 2)
    ]
    if not layers:
        raise HardwareCIError("UNKNOWN: no copper layers")
    incomplete = data.get("incomplete_schematic")
    sch = None if incomplete else data["schematic"]
    try:
        pins = pin_check(data)
    except (HardwareCIError, TypeError, KeyError, AttributeError) as exc:
        pins = {"status": "UNKNOWN", "reason": str(exc)}
    report = {
        "schema_version": 1,
        "mode": "NATIVE_EASYEDA_PCB",
        "project_sha256": sha,
        "pcb": data["pcb"],
        "pcb_count": data["pcbCount"],
        "copper_layers": layers,
        "inventory": {
            k: len(data[k]) for k in ("components", "nets", "lines", "vias", "arcs", "pours", "fills")
        },
        "constraints": {
            k: len(data["netlist"][k]) for k in ("netClass", "differentialPair", "equalLengthNetGroup")
        },
        "signal_groups": signal_groups(data),
        "pcb_drc": drc,
        "schematic": {
            "pages": [p["name"] for p in sch["sheets"]],
            "drc": sch["drc"],
            "by_severity": dict(Counter(e["type"] for e in sch["drc"])),
        }
        if sch
        else incomplete or {"status": "UNKNOWN", "reason": data["schError"]},
        "pin_check": pins,
        "evidence": evidence,
        "raw_artifact": "native.json",
        "si_timing": "NOT_RUN",
        "manufacturing_release": False,
    }
    report["exit_code"] = 1 if report["pcb_drc"]["violations"] else 0
    if report["pin_check"]["status"] == "UNKNOWN":
        report["exit_code"] = 2
    elif report["pin_check"]["status"] == "FAIL" or any(
        report["schematic"]["by_severity"].get(level) for level in ("error", "fatalError")
    ):
        report["exit_code"] = 1
    if data["pcb"]["uuid"] == h618.PCB:
        try:
            if not sch:
                raise HardwareCIError("incomplete linked schematic")
            report["ddr3l"] = native_ddr.review(data, geometry=geometry)
        except (HardwareCIError, KeyError, ValueError, TypeError, IndexError) as exc:
            report["ddr3l"] = {"status": "UNKNOWN", "reason": str(exc)}
        if report["ddr3l"]["status"] == "UNKNOWN":
            report["exit_code"] = 2
    return report


def check_index(project: Path, data: dict) -> None:
    """Match the selected native document to the disk index, not just a display name."""
    if project.suffix.lower() != ".eprj3":
        return
    profile = json.loads(project.read_text("utf-8-sig"))["profile"]
    selected = profile["pcbs"].get(data["pcb"]["uuid"])
    if not selected or len(profile["pcbs"]) != data["pcbCount"]:
        raise HardwareCIError("UNKNOWN: wrong or incomplete PCB project")
    sch = data.get("schematic")
    if sch:
        expected = {uid for uid, page in profile["sheets"].items() if page["schematic_uuid"] == sch["uuid"]}
        actual = {p["uuid"] for p in sch["sheets"]}
        linked = profile["schematics"].get(sch["uuid"], {}).get("board")
        if (not linked or linked != selected.get("board") or not expected
                or expected != actual or len(actual) != len(sch["sheets"])):
            # Native PCB geometry and DRC are still independently usable. Quarantine
            # the schematic side instead of silently checking only returned pages.
            data["incomplete_schematic"] = {
                "status": "UNKNOWN",
                "reason": "schematic coverage disagrees with PCB index",
                "expected_pages": len(expected),
                "returned_pages": len(actual),
                "missing_pages": [profile["sheets"][uid]["title"] for uid in sorted(expected - actual)],
                "unexpected_pages": sorted(actual - expected),
            }


RESULT_LIMIT = 256 * 1024 * 1024


def _native_payload(reply: dict, result_file: Path, evidence: dict) -> dict:
    if reply.get("transport") == "temporary-json":
        size = reply.get("bytes")
        if (
            type(size) is not int
            or not 0 < size <= RESULT_LIMIT
            or not result_file.is_file()
            or result_file.is_symlink()
            or result_file.stat().st_size != size
        ):
            raise HardwareCIError("UNKNOWN: invalid native result file")
        raw = result_file.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if len(raw) != size or sha != reply.get("sha256") or not raw.isascii():
            raise HardwareCIError("UNKNOWN: damaged native result file")
        evidence["transport"] = {"type": "temporary-json", "bytes": size, "sha256": sha}
        text = raw.decode("ascii")
    else:
        text = reply.get("asciiJson")
    if not isinstance(text, str) or not text.isascii() or "\\ufffd" in text.lower():
        raise HardwareCIError("UNKNOWN: damaged native result encoding")
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("pcb"), dict):
        raise HardwareCIError("UNKNOWN: invalid native result")
    return data


_PHASES = {
    "consistent": "核对所有图页和器件身份",
    "netlist": "提取原理图网表与原生 DRC",
    "board": "加载 PCB",
    "drc": "执行 PCB 原生 DRC，核对飞线",
    "geometry": "读取走线、铺铜和焊盘",
    "close": "回读数据，关闭隔离会话",
}


def _phase(path: Path) -> str | None:
    try:
        with path.open("rb") as stream:
            item = json.loads(stream.read(256))
        label = _PHASES.get(item["phase"])
        if item["phase"] == "sheet":
            done, total = item["done"], item["total"]
            if type(done) is int and type(total) is int and 0 <= done <= total and 0 < total <= 10000:
                label = f"读取原理图 · 已核对 {done} / {total} 页"
        observed = item.get("observed")
        if label and isinstance(observed, dict):
            gate, rats = observed.get("gate"), observed.get("ratlines")
            if type(gate) is bool and type(rats) is int and 0 <= rats <= 10**8 and not (gate and rats):
                status = "暂未见违规" if gate else "发现违规"
                return f"PCB 初读：{status}，{rats} 条飞线（待核验）\n{label}"
        return label
    except (OSError, ValueError, TypeError, KeyError):
        return None  # includes reads overlapping a progress update


@contextmanager
def progress_reader(path: Path, notify: Callable[[str], None] | None):
    if notify is None:
        yield
        return
    stopped = threading.Event()

    def follow():
        previous = None
        while not stopped.wait(0.4):
            phase = _phase(path)
            if phase and phase != previous:
                notify(phase)
                previous = phase

    worker = threading.Thread(target=follow, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()
        worker.join()


def audit(
    adapter: EasyEDAAdapter, project: Path, out: Path, pcb: str | None = None, *,
    view: bool = False, progress: Callable[[str], None] | None = None,
) -> tuple[dict, dict]:
    project = project.absolute()
    if out.resolve().is_relative_to(project.resolve().parent):
        raise HardwareCIError("choose an output outside the source project")
    sha = design_hash(project)
    out.mkdir(parents=True, exist_ok=False)
    # The bridge can open local project files in either client mode. Record
    # the actual mode; do not reconfigure the user's global EDA settings.
    mode = adapter._json(["mode", "query"])["value"]["mode"]
    if mode not in {"ONLINE", "HALF_OFFLINE"}:
        raise HardwareCIError(f"BLOCKED: unsupported EDA mode: {mode}")
    with tempfile.TemporaryDirectory(prefix="hardwareci-pcb-") as tmp:
        # On Windows the .eprj2 handle can outlive session close. Keep only
        # that disposable database in the ignored run rather than in %TEMP%.
        database = project.suffix.lower() == ".eprj2"
        folder = out.absolute() / "read-session" if database else Path(tmp) / "design"
        copy = isolated_copy(project, folder, sha)
        result_file = Path(tmp) / "pcb-result.json"
        stage = Path(tmp) / "stage.json"
        operation = script("pcb_read.js", {
            "pcb": pcb, "h618Pcb": h618.PCB, "view": view,
            "boardFirst": bool(view and progress),
            "resultPath": result_file.as_posix(), "resultLimit": RESULT_LIMIT,
            "progressPath": stage.as_posix() if progress else None,
        })
        if progress:
            progress("打开嘉立创 EDA 隔离副本")
        with progress_reader(stage, progress):
            reply, evidence = adapter._invoke(copy, operation, verify_session=True)
        if progress:
            progress("核对网表、引脚及源文件指纹")
        data = _native_payload(reply, result_file, evidence)
    paths = data.pop("copperPaths")
    data["copper_geometry"] = [[key, layer, digest({"paths": fills})] for key, layer, fills in paths]
    if view and "view" in data:
        data["view"]["copper"] = paths
    evidence["client_mode"] = mode
    evidence["source_scope"] = "LOCAL_ISOLATED_COPY"
    evidence["cli"]["commands"].insert(0, "mode query")
    if design_hash(project) != sha or (pcb and pcb != data["pcb"]["uuid"]):
        raise HardwareCIError("BLOCKED: source changed or wrong PCB loaded")
    check_index(project, data)
    write_json(out / "native.json", {"data": data, "evidence": evidence})
    report = summarize(data, sha, evidence)
    with (out / "native.json").open("rb") as stream:
        report["native_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    if (
        sha == h618.FILES[h618.PROJECT]
        and report["exit_code"] == 1
        and report["pin_check"]["status"] in {"PASS", "REVIEW"}
        and not report["schematic"]["by_severity"].get("error")
    ):
        try:
            h618.require_baseline(report, data)
            plan = h618.width_plan(sha, data["pcb"]["uuid"], data, report["pcb_drc"]["findings"])
        except HardwareCIError as exc:
            report["plan_blocked"] = str(exc)
        else:
            write_json(out / "plan.json", plan)
            report["plan_sha256"] = plan["plan_sha256"]
    write_json(out / "report.json", report)
    write_pcb_html(out / "index.html", report, data)
    return report, data
