"""Build a read-only workspace from local HardwareCI artifacts, never from canned results."""

from __future__ import annotations

import base64
import re
from datetime import datetime
from pathlib import Path

from . import examples, h618, pcb
from .errors import HardwareCIError
from .pcb_references import REFERENCES
from .repair.pcb import check_approval, verify_readback
from .repair.planner import digest

_BAD_INPUT = (
    HardwareCIError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
)
TITLES = {"h618": "H618 开发板", "usb3": "USB 3.0 ReDriver", "m2": "M.2 E-Key 转接板"}


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise HardwareCIError(message)


def _file(folder: Path, name: str) -> Path:
    path = folder / name
    _require(
        path.resolve().is_relative_to(folder.resolve()) and path.is_file(),
        "missing local artifact",
    )
    return path


def _read(folder: Path, name: str) -> dict:
    return examples.read_json(_file(folder, name))


def _label(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd()).as_posix()
    except ValueError:
        return "/".join(path.parts[-3:])


def _stamp(path: Path) -> str:
    return (
        datetime.fromtimestamp(path.stat().st_mtime)
        .astimezone()
        .isoformat(timespec="seconds")
    )


def _session(evidence: dict) -> str:
    cli = evidence["cli"]
    closed = evidence["session_close"]
    value = closed["value"]
    commands = cli["commands"]
    _require(
        all(isinstance(cli[k], str) and cli[k] for k in ("version", "session_id"))
        and isinstance(commands, list)
        and all(isinstance(c, str) for c in commands)
        and "doctor" in commands
        and any(c.startswith("open ") and "--headless true" in c for c in commands)
        and commands[-2:] == ["invoke --code-file", "session close --destroy"]
        and closed["ok"] is True
        and value["headless"] is True
        and value["status"] == "closed"
        and value["sessionId"] == cli["session_id"],
        "incomplete EDA session",
    )
    return cli["session_id"]


def board_title(board: dict) -> str:
    for name, spec in REFERENCES.items():
        if board["uuid"] == spec["pcb"]:
            return TITLES[name]
    match = re.fullmatch(
        r"PCB\d+_\d+-(usb2-highspeed|pcie-x1-carrier)_(good|bad)", board["name"]
    )
    if match:
        kind = "USB 2.0" if match[1] == "usb2-highspeed" else "PCIe x1"
        return kind + (" · 正常版" if match[2] == "good" else " · 故障版")
    return board.get("name") or board.get("board") or board["uuid"]


def _load_board(folder: Path) -> tuple[dict, dict]:
    raw = _read(folder, "native.json")
    data, evidence = raw["data"], raw["evidence"]
    _session(evidence)
    saved = _read(folder, "report.json")
    sha = saved["project_sha256"]
    _require(
        evidence["source_scope"] == "LOCAL_ISOLATED_COPY"
        and evidence["client_mode"] in ("ONLINE", "HALF_OFFLINE")
        and bool(re.fullmatch("[0-9a-f]{64}", sha)),
        "missing audit provenance",
    )
    routes = {}
    report = pcb.summarize(data, sha, evidence, geometry=routes)
    # Early audits predate these optional measurements; derive them only from native data.
    for key, value in report.items():
        if key not in {"ddr3l", "signal_groups"} or key in saved:
            _require(
                key in saved and value == saved[key], f"report/native mismatch: {key}"
            )
    board = report["pcb"]
    result = {
        "id": f"{sha}:{board['uuid']}",
        "title": board_title(board),
        "report": report,
        "path": _label(folder / "report.json"),
        "stamp": _stamp(folder / "report.json"),
        "routes": routes if report.get("ddr3l", {}).get("status") != "UNKNOWN" else {},
    }
    if (folder / "input.json").is_file():
        origin = _read(folder, "input.json")
        _require(
            origin.get("id") == result["id"] and isinstance(origin.get("title"), str),
            "wrong project identity",
        )
        result["title"] = origin["title"]
        if "eda" in origin:
            meta = origin["eda"]
            _require(
                isinstance(meta, dict)
                and set(meta)
                == {
                    "mode",
                    "title",
                    "version",
                    "stamp",
                    "archive_sha256",
                    "pages",
                    "pcbs",
                }
                and all(
                    isinstance(meta[k], str) and meta[k]
                    for k in ("version", "title", "stamp")
                )
                and meta["mode"] in {"ONLINE", "HALF_OFFLINE"}
                and bool(re.fullmatch("[0-9a-f]{64}", meta["archive_sha256"]))
                and all(
                    type(meta[k]) is int and meta[k] >= 0 for k in ("pages", "pcbs")
                )
                and meta["pcbs"] > 0,
                "invalid EDA snapshot metadata",
            )
            result["eda"] = meta
    copper = data.get("view", {}).get("copper", [])
    if copper:
        _require(
            [[key, layer, digest({"paths": fills})] for key, layer, fills in copper]
            == data["copper_geometry"],
            "filled copper fingerprint mismatch",
        )
    if saved.get("plan_sha256"):
        h618.require_baseline(report, data)
        plan = _read(folder, "plan.json")
        check_approval(plan, saved["plan_sha256"], sha)
        _require(
            plan
            == h618.width_plan(sha, board["uuid"], data, report["pcb_drc"]["findings"]),
            "plan does not match DRC",
        )
        result["plan"] = plan
        report["plan_sha256"] = plan["plan_sha256"]
    if saved.get("plan_blocked"):
        report["plan_blocked"] = saved["plan_blocked"]
    for spec in REFERENCES.values():
        if spec["pcb"] == board["uuid"]:
            result["reference"] = {
                k: spec[k] for k in ("repository", "revision", "license")
            }
    return result, data


def _drawing(data: dict) -> dict:
    components = []
    for c in data["components"]:
        props = data["netlist"]["components"].get(c["uid"], {}).get("props", {})
        components.append(
            [
                c["ref"],
                c["x"],
                c["y"],
                c["layer"],
                props.get("Manufacturer Part") or props.get("DeviceName") or "",
            ]
        )
    view = data.get("view") or {}
    return {
        "lines": data["lines"],
        "arcs": data["arcs"],
        "vias": data["vias"],
        "components": components,
        "nets": data["nets"],
        "pads": view.get("pads") or data.get("ddrPads", []),
        "outline": view.get("outline", []),
        "missing": view.get("missing", []),
        "extended": bool(view.get("pads")),
        "copper": view.get("copper", []),
        "pairs": list(data["netlist"]["differentialPair"].values()),
        "groups": list(data["netlist"]["equalLengthNetGroup"].values()),
        "rats": data["rats"],
    }


def _verify_pair(folder: Path, boards: dict, raw: dict) -> tuple[str, str, dict]:
    fix = _read(folder, "repair.json")
    _require(
        fix["status"] == "VERIFIED_FIX" and not fix["reasons"], "unverified repair"
    )
    before = fix["source_hash_before"] + ":" + h618.PCB
    after = fix["saved_sha256"] + ":" + h618.PCB
    base, post = boards[before], boards[after]
    original, reopened = base["report"], post["report"]
    plan = base["plan"]
    change = fix["mutation"]
    sessions = []
    for rel, selected in (("before", base), ("after", post)):
        audited, _ = _load_board(folder / rel)
        _require(
            audited["id"] == selected["id"]
            and audited.get("plan") == selected.get("plan"),
            "wrong repair artifact",
        )
        sessions.append(audited["report"]["evidence"])
    sessions.append(change["evidence"])
    _require(
        len({_session(e) for e in sessions}) == 3
        and len({e["cli"]["version"] for e in sessions}) == 1
        and fix["source_hash_after"] == fix["source_hash_before"] != fix["saved_sha256"]
        and fix["plan_sha256"] == plan["plan_sha256"]
        and change["saved"] is True
        and change["pcb"] == h618.PCB
        and change["modified"] == [op["id"] for op in plan["operations"]]
        and sorted(change["rebuilt"])
        == sorted([p[0], 1] for p in raw[before]["pours"] if p[2] == 1)
        and fix["violations"]
        == [original["pcb_drc"]["violations"], reopened["pcb_drc"]["violations"]]
        and fix["ratlines"]
        == [original["pcb_drc"]["ratlines"], reopened["pcb_drc"]["ratlines"]]
        == [0, 0]
        and original["pin_check"] == reopened["pin_check"] == fix["pin_check"]
        and original["ddr3l"] == reopened["ddr3l"]
        and reopened["exit_code"] == 0
        and reopened["pcb_drc"]["gate"] is True,
        "repair identity, session or DRC mismatch",
    )
    # Compare the actual selected runs, including newer independent rechecks of both files.
    delta = verify_readback(plan, raw[before], raw[after])
    _require(delta["matches"] and delta == fix["diff"], "unexpected repair delta")
    changes = {entry["id"] for entry in delta["repoured_geometry_changes"]}
    copper = [
        entry
        for entry in raw[after].get("view", {}).get("copper", [])
        if entry[0] in changes
    ]
    return (
        before,
        after,
        {
            "record": fix,
            "path": _label(folder / "repair.json"),
            "stamp": _stamp(folder / "repair.json"),
            "updatedCopper": copper,
        },
    )


def _suite(folder: Path) -> dict:
    summary = _read(folder, "summary.json")
    _require(
        summary["mode"] == "online"
        and [c["name"] for c in summary["cases"]] == list(examples.CASES),
        "incomplete regression suite",
    )
    for case in summary["cases"]:
        name = case["name"]
        diff = _read(folder, name + "/diff.json")
        _require(
            diff == case["diff"] and diff["comparable"] is True,
            "missing comparable diff",
        )
        for variant, end in (("good", "base"), ("bad", "head")):
            item = case[variant]
            prefix = "evidence/" + name.replace("scenario-", "sc-") + "-" + variant
            snapshot = _read(folder, prefix + ".json")
            _session(snapshot["evidence"])
            report = _read(folder, f"{name}/{variant}/report.json")
            _require(
                report == item["report"]
                and report["snapshot_sha256"]
                == snapshot["source"]["project_sha256"]
                == diff[end + "_project_sha256"]
                and item["version"] == snapshot["evidence"]["cli"]["version"],
                "snapshot/report mismatch",
            )
            image = _file(folder, prefix + ".png").read_bytes()
            _require(image.startswith(b"\x89PNG\r\n\x1a\n"), "bad preview")
            item["image"] = base64.b64encode(image).decode("ascii")
            item["evidence"] = {
                k: snapshot["evidence"][k] for k in ("cli", "session_close")
            }
            item["refs"] = {c["key"]: c["refdes"] for c in snapshot["components"]}
            item["path"] = _label(folder / f"{name}/{variant}/report.json")
    return {
        "cases": summary["cases"],
        "stamp": _stamp(folder / "summary.json"),
        "path": _label(folder),
    }


def _folders(root: Path, depth=3):
    if not root.is_dir():
        return
    yield root
    if depth and not (root / "native.json").exists():
        for item in sorted(root.iterdir()):
            if (
                item.is_dir()
                and not item.is_symlink()
                and item.resolve().parent == root.resolve()
                and item.name
                not in {
                    "read-session",
                    "edit-session",
                    "upstream",
                    "local-import",
                    "evidence",
                    "ui-inputs",
                }
            ):
                yield from _folders(item, depth - 1)


def catalog(runs: Path, repairs: list[Path], root=Path(".")) -> dict:
    """Group identical board revisions by hash+PCB. Never merge on a display name."""
    folders = {f.resolve() for base in [runs, *repairs] for f in _folders(base)}
    boards, raw, history, notices = {}, {}, {}, []
    suites = [root / "docs/evidence/online-six-20261221"]
    fixes = []
    for folder in sorted(folders):
        if (folder / "repair.json").is_file() or folder in [
            p.resolve() for p in repairs
        ]:
            fixes.append(folder)
        if (folder / "evidence").is_dir() and (folder / "summary.json").is_file():
            suites.append(folder)
        if not (folder / "native.json").is_file():
            continue
        try:
            board, data = _load_board(folder)
            key = board["id"]
            if key not in boards or board["stamp"] > boards[key]["stamp"]:
                board["drawing"] = _drawing(data)
                boards[key] = board
                # Only the scoped H618 repair verifier needs both complete raw
                # netlists. Keep render primitives, not every large native export.
                if board["report"]["pcb"]["uuid"] == h618.PCB:
                    raw[key] = data
            del data
            history.setdefault(key, []).append(
                {
                    "path": board["path"],
                    "stamp": board["stamp"],
                    "evidence": board["report"]["evidence"],
                    **({"eda": board["eda"]} if "eda" in board else {}),
                    "drc": board["report"]["pcb_drc"]["violations"],
                }
            )
        except _BAD_INPUT as exc:
            notices.append(f"{_label(folder)}: {exc}")
    hidden = set()
    for folder in sorted(fixes, key=lambda f: f.stat().st_mtime):
        try:
            before, after, result = _verify_pair(folder, boards, raw)
            boards[before]["fix"] = {**result, "after": boards[after]}
            hidden.add(after)
        except _BAD_INPUT as exc:
            notices.append(f"{_label(folder)}/repair.json: {exc}")
    for key, board in boards.items():
        board["history"] = sorted(history[key], key=lambda h: h["stamp"], reverse=True)
        if key in hidden:
            board.pop("drawing", None)
            board.pop("routes", None)
    items = [b for key, b in boards.items() if key not in hidden]
    order = [s["pcb"] for s in REFERENCES.values()]

    def priority(item):
        uid = item["report"]["pcb"]["uuid"]
        return (
            order.index(uid) if uid in order else len(order),
            not item.get("fix"),
            item["report"]["project_sha256"],
            item["report"]["pcb"]["name"],
        )

    suite = None
    for folder in sorted(
        (f for f in suites if (f / "summary.json").is_file()),
        key=lambda f: (f / "summary.json").stat().st_mtime,
        reverse=True,
    ):
        try:
            suite = _suite(folder)
            break
        except _BAD_INPUT as exc:
            notices.append(f"{_label(folder)}: {exc}")
    return {"boards": sorted(items, key=priority), "suite": suite, "notices": notices}
