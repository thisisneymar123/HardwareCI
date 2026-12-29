"""Stage browser drops under a generated name; only native project data crosses the loopback API."""

from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import zlib
from pathlib import Path
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

from . import pcb
from .adapters.easyeda import EasyEDAAdapter
from .errors import HardwareCIError
from .reporting import write_json

MAX_INPUT = 256 * 1024**2
MAX_FILES = 4096
MAX_MANIFEST = 1024**2
DESIGN = {
    "pcb": {".epcb2", ".ecfg"},
    "sch": {".esch2", ".ecfg"},
    "panel": {".epan2", ".ecfg"},
}
_RESERVED = re.compile(
    r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.IGNORECASE
)


def _path(name: str) -> Path:
    if not isinstance(name, str) or not name or len(name) > 512:
        raise HardwareCIError("文件名无效或过长")
    parts = name.split("/")
    if len(parts) > 10 or any(
        not part
        or part.endswith((".", " "))
        or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
        or _RESERVED.match(part)
        for part in parts
    ):
        raise HardwareCIError("不安全的工程路径")
    return Path(*parts)


def _manifest(header: bytes, total: int) -> tuple[Path, dict[Path, int]]:
    items = json.loads(header)
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_FILES:
        raise HardwareCIError("请一次选择一个工程，文件数量不得超过 4096")
    files, indexes, seen = {}, [], set()
    for entry in items:
        if (
            not isinstance(entry, list)
            or len(entry) != 2
            or type(entry[1]) is not int
            or entry[1] < 0
        ):
            raise HardwareCIError("文件清单无效")
        path, size = _path(entry[0]), entry[1]
        key = path.as_posix().casefold()
        if key in seen:
            raise HardwareCIError("文件名重复")
        seen.add(key)
        ext = path.suffix.lower()
        if len(path.parts) == 1 and ext in {".eprj3", ".eprj2", ".epro2"}:
            indexes.append(path)
        elif key != "hardwareci-constraints.json" and ext not in DESIGN.get(
            path.parts[0], set()
        ):
            raise HardwareCIError("只接受工程索引、原理图、PCB 和拼板数据")
        files[path] = size
    if len(indexes) != 1 or files[indexes[0]] == 0 or sum(files.values()) != total:
        raise HardwareCIError("工程索引缺失、不唯一或文件大小不匹配")
    index = indexes[0]
    if index.suffix.lower() == ".eprj3":
        if not any(p.suffix.lower() in {".epcb2", ".esch2"} for p in files):
            raise HardwareCIError(
                ".eprj3 只是索引，请选择含原理图或 PCB 数据的完整工程文件夹。"
            )
    elif len(files) != 1:
        raise HardwareCIError("请一次选择一个工程")
    return index, files


def _check_package(path: Path) -> None:
    try:
        with ZipFile(path) as z:
            items = z.infolist()
            if (
                len(items) > MAX_FILES
                or sum(i.file_size for i in items) > MAX_INPUT * 2
            ):
                raise HardwareCIError("工程包解压后过大")
            seen = set()
            for item in items:
                name = _path(item.filename.removesuffix("/")).as_posix().casefold()
                if (
                    name in seen
                    or item.flag_bits & 1
                    or stat.S_ISLNK(item.external_attr >> 16)
                    or item.orig_filename != item.filename
                ):
                    raise HardwareCIError("工程包包含重复、加密或链接文件")
                seen.add(name)
            if (
                "project2.json" not in seen
                or z.getinfo("project2.json").file_size > MAX_MANIFEST
                or not any(s.endswith(".epru") for s in seen)
            ):
                raise HardwareCIError("不是完整的嘉立创 EDA .epro2 工程包")
            title = json.loads(z.read("project2.json")).get("title")
            if len(_path(title).parts) != 1:
                raise HardwareCIError("工程包名称无效")
    except (
        BadZipFile,
        KeyError,
        ValueError,
        AttributeError,
        NotImplementedError,
        EOFError,
        zlib.error,
    ) as exc:
        raise HardwareCIError("工程包损坏或格式不支持") from exc


def input_hash(path: Path) -> str:
    if path.suffix.lower() != ".epro2":
        return pcb.design_hash(path)
    if (
        not path.is_file()
        or path.is_symlink()
        or not 0 < path.stat().st_size <= MAX_INPUT
    ):
        raise HardwareCIError("请选择本机 .epro2 工程包，限 256 MiB。")
    _check_package(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def receive(stream: BinaryIO, size: int, folder: Path) -> Path:
    """The first UTF-8 line describes binary file lengths. Never decode PCB data as text."""
    if not 0 < size <= MAX_INPUT + MAX_MANIFEST:
        raise HardwareCIError("工程为空或超过 256 MiB")
    header = stream.readline(min(size, MAX_MANIFEST + 1))
    if (
        len(header) > MAX_MANIFEST
        or not header.endswith(b"\n")
        or size - len(header) > MAX_INPUT
    ):
        raise HardwareCIError("工程过大或缺少文件清单")
    index, files = _manifest(header, size - len(header))
    folder.mkdir(parents=True, exist_ok=False)
    for rel, remaining in files.items():
        dest = folder / rel
        if not dest.resolve().is_relative_to(folder.resolve()):
            raise HardwareCIError("工程路径越界")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as output:
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise HardwareCIError("工程传输中断")
                output.write(chunk)
                remaining -= len(chunk)
    project = folder / index
    if project.suffix.lower() == ".epro2":
        _check_package(project)
    if project.suffix.lower() == ".eprj2":
        with project.open("rb") as source:
            if source.read(16) != b"SQLite format 3\x00":
                raise HardwareCIError("不是可识别的 .eprj2 工程")
    return project


def _layout(path: Path) -> tuple[str, bool]:
    """Resolve by the PCB document UUID, not the filename or a footprint inside the file."""
    decoder = json.JSONDecoder()
    current = None
    uid = None
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            header, end = decoder.raw_decode(line)
            kind = header.get("type")
            if kind == "DOCHEAD":
                doc, _ = decoder.raw_decode(line, end + 2)
                current = doc["docType"]
                if current == "PCB":
                    uid = doc["uuid"]
            elif (
                current == "PCB"
                and kind in {"LINE", "ARC", "COMPONENT", "PAD_NET"}
                and line[end + 2 :].rstrip().removesuffix("|")
            ):
                return uid, True
    if not uid:
        raise HardwareCIError(f"PCB 文档标识缺失：{path.name}")
    return uid, False


def layout_preview(project: Path, uid: str, sha: str) -> dict | None:
    """Read only placement points and straight segments, not an electrical verdict."""
    if project.suffix.lower() != ".eprj3" or pcb.design_hash(project) != sha:
        return None
    decoder = json.JSONDecoder()
    fields = {
        "LINE": ("startX", "startY", "endX", "endY", "layerId", "width"),
        "COMPONENT": ("x", "y"),
        "VIA": ("centerX", "centerY"),
    }
    for path in (project.parent / "pcb").rglob("*.epcb2"):
        if _layout(path) != (uid, True):
            continue
        rows = {tag: {} for tag in fields}
        selected = False
        count = 0
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                head, end = decoder.raw_decode(line)
                tag = head["type"]
                if tag == "DOCHEAD":
                    doc, _ = decoder.raw_decode(line, end + 2)
                    selected = doc["docType"] == "PCB" and doc["uuid"] == uid
                elif selected and tag in fields:
                    key = head["id"]
                    raw = line[end + 2:].rstrip().removesuffix("|")
                    if not raw:
                        rows[tag].pop(key, None)
                        continue
                    data = decoder.decode(raw)
                    coords = [data.get(k) for k in fields[tag]]
                    if not all(type(v) in (float, int) and math.isfinite(v) and abs(v) <= 1e8 for v in coords):
                        continue
                    count += 1
                    if count > 60000:
                        return None
                    rows[tag][key] = coords
        if not any(rows.values()) or pcb.design_hash(project) != sha:
            return None
        return {tag: list(entries.values()) for tag, entries in rows.items()}
    return None


def folder_boards(project: Path) -> list[dict]:
    pcb.design_hash(project)  # Includes link checks on the complete design tree.
    profile = json.loads(project.read_text("utf-8-sig"))["profile"]
    index = profile["pcbs"]
    layouts = {}
    for path in (project.parent / "pcb").rglob("*.epcb2"):
        uid, populated = _layout(path)
        if uid in layouts:
            raise HardwareCIError("PCB 文档标识重复")
        layouts[uid] = populated
    if (
        (not index and not profile.get("sheets"))
        or layouts.keys() != index.keys()
        or any(i["uuid"] != uid for uid, i in index.items())
    ):
        raise HardwareCIError("工程索引与 PCB 文件不一致，请选择完整的 .eprj3 文件夹。")
    if profile.get("sheets") and not any((project.parent / "sch").rglob("*.esch2")):
        raise HardwareCIError(
            "工程缺少索引中列出的原理图，请选择完整的 .eprj3 文件夹。"
        )
    return [
        {"uuid": uid, "name": entry["title"], "board": entry.get("board", "")}
        for uid, entry in index.items()
        if layouts[uid]
    ]


def schematic_id(project: Path) -> str:
    """Only an explicitly empty PCB inventory may use schematic-only extraction."""
    if project.suffix.lower() != ".eprj3" or folder_boards(project):
        raise HardwareCIError("不能忽略非空 PCB。")
    profile = json.loads(project.read_text("utf-8-sig"))["profile"]
    sheets = profile.get("sheets", {})
    schemas = profile.get("schematics", {})
    ids = {p["schematic_uuid"] for p in sheets.values()}
    if len(ids) != 1 or ids != schemas.keys() or not all(ids):
        raise HardwareCIError("仅原理图模式需要一份完整的原理图及其全部图页。")
    uid = next(iter(ids))
    if (schemas[uid].get("uuid") != uid or any(s.get("uuid") != k for k, s in sheets.items())
            or len(list((project.parent / "sch").rglob("*.esch2"))) != len(sheets)):
        raise HardwareCIError("原理图索引与图页不一致。")
    return uid


def inspect(
    project: Path, out: Path, executable: str | None, *, allow_schematic: bool = False
) -> tuple[Path, list[dict]]:
    ext = project.suffix.lower()
    if ext == ".epro2":
        # Both EDA downloads and file uploads are snapshots, not requests to
        # import into the user's account. Only the later audit needs the CLI.
        from .native_archive import unpack

        project = unpack(project, out)
    if project.suffix.lower() == ".eprj3":
        boards = folder_boards(project)
    elif ext == ".eprj2":
        sha = pcb.design_hash(project)
        adapter = EasyEDAAdapter(executable, timeout=300000)
        mode = adapter._json(["mode", "query"])["value"]["mode"]
        if mode not in {"HALF_OFFLINE", "ONLINE"}:
            raise HardwareCIError(f"当前 EDA 模式不支持检查：{mode}")
        # The Desktop CLI can echo a relative path in its session list without
        # actually loading the database. Always open an absolute isolated path.
        copy = pcb.isolated_copy(project, out.absolute() / "index-session", sha)
        code = (Path(__file__).parent / "adapters/pcb_open.js").read_text("utf-8")
        result, evidence = adapter._invoke(
            copy, code.replace("__OPTIONS__", '{"indexOnly":true}'), verify_session=True
        )
        boards = result["pcbs"]
        evidence.update({"client_mode": mode, "source_scope": "LOCAL_ISOLATED_COPY"})
        evidence["cli"]["commands"].insert(0, "mode query")
        write_json(
            out / "index-evidence.json",
            {"project_sha256": sha, "boards": boards, "evidence": evidence},
        )
        if pcb.design_hash(project) != sha:
            raise HardwareCIError("读取期间工程发生变化")
    else:
        raise HardwareCIError("不支持的工程格式")
    if not boards:
        if allow_schematic and ext in (".eprj3", ".epro2"):
            schematic_id(project)
            return project, []
        raise HardwareCIError("未找到有器件或布线的 PCB，未判定为通过。")
    ids = {b["uuid"] for b in boards}
    if len(ids) != len(boards) or not all(isinstance(i, str) and i for i in ids):
        raise HardwareCIError("PCB 索引不唯一")
    return project, boards
