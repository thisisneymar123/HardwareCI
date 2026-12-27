"""Build a read-only workspace from local HardwareCI artifacts, never from canned results."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime
from pathlib import Path

from . import examples, h618, pcb
from .errors import HardwareCIError
from .ir.normalize import covered
from .pcb_references import REFERENCES
from .repair.pcb import check_approval, verify_readback
from .repair.planner import digest
from .rules.engine import check_snapshot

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


def _fingerprint(folder: Path) -> tuple:
    # Even restored timestamps must not conceal a changed archive or plan.
    def sha(name):
        with _file(folder, name).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    return (
        sha("native.json"), sha("report.json"), _stamp(folder / "report.json"),
        *(sha(name) if (folder / name).is_file() else None for name in ("input.json", "plan.json")),
    )


def _load_board(folder: Path, signature: tuple | None = None) -> tuple[dict, dict]:
    raw = _read(folder, "native.json")
    data, evidence = raw["data"], raw["evidence"]
    _session(evidence)
    saved = _read(folder, "report.json")
    if "native_sha256" in saved:
        _require(saved["native_sha256"] == (signature or _fingerprint(folder))[0], "changed native data")
    sha = saved["project_sha256"]
    _require(
        evidence["source_scope"] == "LOCAL_ISOLATED_COPY"
        and evidence["client_mode"] in ("ONLINE", "HALF_OFFLINE")
        and bool(re.fullmatch("[0-9a-f]{64}", sha)),
        "missing audit provenance",
    )
    routes = {}
    report = pcb.summarize(data, sha, evidence, geometry=routes)
    if "native_sha256" in saved:
        report["native_sha256"] = saved["native_sha256"]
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


def _verify_pair(folder: Path, boards: dict, raw: dict, verified: dict) -> tuple[str, str, dict]:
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
        audited = verified[folder / rel]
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


def _suite(folder: Path, snapshots: dict) -> dict:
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
            snapshots[f"case:{name}:{variant}"] = snapshot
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


def _schematic(folder: Path) -> tuple[dict, dict]:
    source = _read(folder, "schematic.json")
    snap = _read(folder, "snapshot.json")
    cli = snap["evidence"]["cli"]
    _session(snap["evidence"])
    pages = snap["evidence"]["pages"]
    ids = [p["uuid"] for p in pages]
    loaded = [p["uuid"] for p in snap["evidence"]["loaded_pages"]]
    sha, uid = source["project_sha256"], source["schematic_uuid"]
    _require(
        source["snapshot_sha256"] == digest(snap) and covered(snap)
        and snap["source"]["adapter"] == "easyeda"
        and snap["source"]["project_sha256"] == sha and re.fullmatch("[a-f0-9]{64}", sha)
        and snap["source"]["client_version"] == cli["version"]
        and isinstance(source["pages"], list)
        and len(ids) == len(loaded) == len(set(ids)) == len(source["pages"]) == snap["coverage"]["pages_expected"]
        and set(ids) == set(loaded) == set(source["pages"]) and all(ids)
        and all(c["page_id"] in ids for c in snap["components"])
        and isinstance(source["title"], str) and isinstance(uid, str) and uid,
        "unverified schematic coverage",
    )
    image = None
    if source.get("preview_sha256"):
        png = _file(folder, "sheet.png").read_bytes()
        _require(
            len(ids) == 1 and png.startswith(b"\x89PNG\r\n\x1a\n")
            and hashlib.sha256(png).hexdigest() == source["preview_sha256"],
            "schematic preview mismatch",
        )
        image = base64.b64encode(png).decode("ascii")
    native = check_snapshot(snap, {"schema_version": 1, "rules": [{"id": "SCH-DRC", "type": "native_drc"}]})
    return {
        "id": f"sch:{sha}:{uid}", "title": source["title"], "sha": sha, "uuid": uid,
        "stamp": _stamp(folder / "schematic.json"), "image": image, "pages": pages,
        "drc": native["results"][0], "components": len(snap["components"]), "nets": len(snap["nets"]),
        "parts": [{k: c[k] for k in ("refdes", "page_id", "value_raw", "pins")} for c in snap["components"]],
        "evidence": {k: snap["evidence"][k] for k in ("cli", "session_close")},
        "path": _label(folder / "snapshot.json"),
    }, snap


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
                    "design",
                }
            ):
                yield from _folders(item, depth - 1)


def catalog(runs: Path, repairs: list[Path], root=Path("."), *, cache=None, sources=None) -> dict:
    """Group identical board revisions by hash+PCB. Never merge on a display name."""
    folders = {f.resolve() for base in [runs, *repairs] for f in _folders(base)}
    boards, raw, history, notices = {}, {}, {}, []
    verified, refreshed = {}, {}
    sheets = {}
    by_key = {}
    suites = [root / "docs/evidence/online-six-20261221"]
    fixes = []
    def latest(folder):
        try:
            return _stamp(folder / "report.json")
        except OSError:
            return ""

    for folder in sorted(sorted(folders), key=latest, reverse=True):
        if sources is not None and (folder / "schematic.json").is_file():
            try:
                entry, snap = _schematic(folder)
                key = entry["id"]
                if key not in sheets or entry["stamp"] > sheets[key]["stamp"]:
                    sheets[key] = entry
                    sources[key] = snap
            except _BAD_INPUT as exc:
                notices.append(f"{_label(folder)}: {exc}")
        if (folder / "repair.json").is_file() or folder in [
            p.resolve() for p in repairs
        ]:
            fixes.append(folder)
        if (folder / "evidence").is_dir() and (folder / "summary.json").is_file():
            suites.append(folder)
        if not (folder / "native.json").is_file():
            continue
        try:
            signature = _fingerprint(folder)
            cached = cache.get(folder) if cache is not None else None
            if cached and cached[0] == signature:
                _, board, data = cached
            else:
                board, data = _load_board(folder, signature)
                _require(signature == _fingerprint(folder), "changed during verification")
            verified[folder] = board
            key = board["id"]
            if key not in boards or board["stamp"] > boards[key]["stamp"]:
                # A previously superseded report can become current again.
                if data is None:
                    board, data = _load_board(folder, signature)
                if "drawing" not in board:
                    board = {**board, "drawing": _drawing(data)}
                boards[key] = dict(board)
                by_key[key] = folder
                if board["report"]["pcb"]["uuid"] == h618.PCB:
                    raw[key] = data
                else:
                    data = {k: data[k] for k in ("pcb", "nets", "schematic", "schError", "incomplete_schematic") if k in data}
            refreshed[folder] = (signature, board, data if by_key[key] == folder else None)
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
            before, after, result = _verify_pair(folder, boards, raw, verified)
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
            snapshots = {}
            suite = _suite(folder, snapshots)
            if sources is not None:
                sources.update(snapshots)
            break
        except _BAD_INPUT as exc:
            notices.append(f"{_label(folder)}: {exc}")
    if sources is not None:
        for b in items:
            signature, _, data = refreshed[by_key[b["id"]]]
            sources[b["id"]] = (b["report"], data, signature[0])
    if cache is not None:
        cache.clear()
        for folder, (signature, board, data) in refreshed.items():
            if by_key[board["id"]] != folder:
                board = {k: v for k, v in board.items() if k not in ("drawing", "routes")}
                data = None
            cache[folder] = (signature, board, data)
    return {"boards": sorted(items, key=priority), "suite": suite, "notices": notices,
            "sheets": sorted(sheets.values(), key=lambda s: s["stamp"], reverse=True)}
