"""Materialize a JLCEDA Pro archive as local folder-format design data, never a new cloud project."""

from __future__ import annotations

import hashlib
import json
import re
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .errors import HardwareCIError
from .inputs import MAX_FILES, MAX_INPUT, _path, input_hash
from .ir.normalize import project_sha256
from .reporting import write_json

LIBRARIES = ("SYMBOL", "FOOTPRINT", "DEVICE")
DESIGN = {"SCH", "SCH_PAGE", "PCB", "PANEL"}
TYPES = DESIGN | set(LIBRARIES) | {"BOARD", "CONFIG", "BLOB", "FONT"}
MAX_RECORD_BYTES = 64 * 1024**2
MAX_DOCUMENTS = 65536
PROFILE = {
    "BOARD": "boards",
    "SCH": "schematics",
    "SCH_PAGE": "sheets",
    "PCB": "pcbs",
    "PANEL": "panels",
}

# lceda-pro doc format --class-name TYAxisDirection. Only schematic coordinates
# change convention. In particular PCB paths, pads, copper, rules and rotations do not.
Y_FIELDS = {
    "ATTR": ("y",),
    "TEXT": ("y",),
    "PIN": ("y",),
    "COMPONENT": ("y",),
    "CANVAS": ("originY",),
    "LINE": ("startY", "endY"),
    "ARC": ("startY", "referY", "endY"),
    "OBJ": ("startY",),
    "TABLE": ("startY",),
    "CIRCLE": ("centerY",),
    "ELLIPSE": ("centerY",),
    "RECT": ("dotY1", "dotY2"),
    "MASK_REGION": ("dotY1", "dotY2"),
    "BUSENTRY": ("pointY",),
    "POLY": (),
    "BEZIER": (),
    "BUS": (),
}


def _flip(obj, key):
    if type(obj.get(key)) in (int, float):
        obj[key] = -obj[key]


def _up(tag: str, body: dict) -> None:
    if body.get("yAxisDirection") == "up":
        return
    if body.get("yAxisDirection") not in (None, "down"):
        raise HardwareCIError("未知的原理图坐标方向。")
    for key in Y_FIELDS[tag]:
        _flip(body, key)
    if tag in {"RECT", "CIRCLE", "ELLIPSE"} and isinstance(body.get("text"), dict):
        _flip(body["text"], "y")
    if tag == "POLY":
        for point in body.get("points") or []:
            _flip(point, "y")
    if tag == "BEZIER":
        points = body.get("controls") or []
        for index in range(1, len(points), 2):
            points[index] = -points[index]
    if tag == "BUS":
        for point in body.get("busEntry") or []:
            _flip(point, "pointY")
    body["yAxisDirection"] = "up"


@dataclass
class Document:
    kind: str
    uid: str
    head: dict
    meta: dict = field(default_factory=dict)
    links: set[tuple[str, str]] = field(default_factory=set)
    blobs: set[str] = field(default_factory=set)
    data: bytearray = field(default_factory=bytearray)
    counts: Counter = field(default_factory=Counter)

    def append(self, head: dict, body: dict | None, line: bytes, prefix: bytes) -> None:
        tag = head["type"]
        # Keep deleted sheet markers in both the stream and the index, so the
        # existing native page-coverage check cannot claim a missing sheet passed.
        if (
            tag == "DELETE_DOC"
            and body
            and body.get("isDelete")
            and self.kind != "SCH_PAGE"
        ):
            raise HardwareCIError(
                "工程包含已删除文档的历史记录，请从 EDA 重新导出当前版本。"
            )
        if body is not None:
            self.counts[tag] += 1
            if tag == "META":
                if self.counts[tag] > 1:
                    raise HardwareCIError("工程文档包含多个生效的 META 记录。")
                self.meta = body
            if tag == "BLOB" and self.kind == "BLOB":
                self.blobs.add(head["id"])
            elif tag == "OBJ":
                for key in ("content", "path"):
                    value = body.get(key)
                    if isinstance(value, str) and value.startswith("blob:"):
                        self.blobs.add(value[5:])
            attrs = {}
            if self.kind in ("SCH_PAGE", "PCB") and tag == "ATTR":
                attrs = {body.get("key"): body.get("value")}
            elif self.kind in ("SCH_PAGE", "PCB") and tag == "COMPONENT":
                attrs = body.get("attrs") or {}
            elif self.kind == "DEVICE" and tag == "META":
                attrs = body.get("attributes") or {}
            for kind in LIBRARIES:
                if ref := attrs.get(kind.title()):
                    if not isinstance(ref, str):
                        raise HardwareCIError("器件的库文档标识无效。")
                    self.links.add((kind, ref))
            if self.kind in {"SYMBOL", "SCH_PAGE", "SCH"} and tag in Y_FIELDS:
                _up(tag, body)
                line = (
                    prefix
                    + b"||"
                    + json.dumps(
                        body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                    ).encode()
                )
        if self.data:
            self.data.extend(b"|\n")
        self.data.extend(line)


def _nonfinite(token: str):
    raise HardwareCIError(f"工程记录含无效数值：{token}。")


def _parse(z: ZipFile) -> dict[tuple[str, str], Document]:
    docs = {}
    decoder = json.JSONDecoder(parse_constant=_nonfinite)
    for member in z.infolist():
        if not member.filename.lower().endswith(".epru"):
            continue
        doc = None
        with z.open(member) as stream:
            records = iter(lambda: stream.readline(MAX_RECORD_BYTES + 1), b"")
            for num, raw in enumerate(records, 1):
                if len(raw) > MAX_RECORD_BYTES:
                    raise HardwareCIError("单条 EDA 记录超过 64 MiB。")
                line = raw.rstrip(b"\r\n")
                if num == 1:
                    line = line.removeprefix(b"\xef\xbb\xbf")
                if not line:
                    continue
                # An empty body is a deletion record; keep its two separator bars.
                if line.endswith(b"|") and (
                    line.endswith(b"|||") or not line.endswith(b"||")
                ):
                    line = line[:-1]
                text = line.decode("utf8")
                head, end = decoder.raw_decode(text)
                if text[end : end + 2] != "||":
                    raise HardwareCIError(f"第 {num} 行不是完整的 EDA 记录。")
                body = None
                if len(text) > end + 2:
                    body = decoder.decode(text[end + 2 :])
                    if not isinstance(body, dict):
                        raise HardwareCIError(f"第 {num} 行的 EDA 记录格式无效。")
                tag = head["type"]
                if tag == "DOCHEAD":
                    if len(docs) >= MAX_DOCUMENTS:
                        raise HardwareCIError("工程文档与库数量超过限制。")
                    kind, uid = body["docType"], body["uuid"]
                    if kind not in TYPES:
                        raise HardwareCIError(
                            f"暂不支持工程文档类型：{kind}。已停止导入以避免漏检。"
                        )
                    if (
                        not isinstance(uid, str)
                        or not re.fullmatch(r"[-a-zA-Z0-9_]{1,128}", uid)
                        or (kind, uid) in docs
                    ):
                        raise HardwareCIError("工程包内存在重复或无效的文档标识。")
                    doc = docs[kind, uid] = Document(kind, uid, body)
                if doc is None:
                    raise HardwareCIError("工程包缺少文档头。")
                doc.append(head, body, line, text[:end].encode())
    return docs


def _filename(title: str) -> str:
    # EDA keeps e.g. "Keys/RGB" as the sheet label but writes "KeysRGB.esch2".
    # Never interpret a label as an absolute, parent, or device path.
    if re.search(r"^/|[\\:\x00-\x1f]|(?:^|/)\.{1,2}(?:/|$)", title):
        raise HardwareCIError("工程包含不安全的文档名。")
    name = re.sub(r'[/<>|"?*]', "", title)
    if len(name) > 240 or len(_path(name).parts) != 1:
        raise HardwareCIError("文档名无效或过长。")
    return name


def _profile(docs: dict) -> dict:
    profile = {group: {} for group in PROFILE.values()}
    profile["blockSymbols"] = {}
    for (kind, uid), doc in docs.items():
        if kind not in PROFILE:
            continue
        meta = doc.meta
        title = meta.get("title")
        if not isinstance(title, str) or not title.strip():
            raise HardwareCIError(f"工程包缺少 {kind} 文档标题。")
        item = {"uuid": uid, "name" if kind == "SCH" else "title": title}
        if kind != "SCH" and "zIndex" in meta:
            item["zIndex"] = meta["zIndex"]
        if kind in ("SCH", "SCH_PAGE", "PCB"):
            for field_name in ("version", "updateTime"):
                if field_name in doc.head:
                    item[field_name] = doc.head[field_name]
            item["source"] = meta.get("source", "")
        if kind == "SCH_PAGE":
            item["schematic_uuid"] = meta["schematic"]
            if ("SCH", meta["schematic"]) not in docs:
                raise HardwareCIError("原理图图页缺少所属原理图。")
        if kind in ("PCB", "SCH"):
            item["board"] = meta.get("board", "")
            if item["board"] and ("BOARD", item["board"]) not in docs:
                raise HardwareCIError("原理图或 PCB 缺少索引中的板。")
        if kind == "PCB":
            item["parent_uuid"] = meta.get("parent", "")
        profile[PROFILE[kind]][uid] = item
    if not profile["pcbs"] and not profile["sheets"]:
        raise HardwareCIError("工程包没有 PCB 或原理图图页，未执行检查。")
    return profile


def _parts(main: Document, docs: dict) -> list[Document]:
    """Resolve placed components, then their device's symbol and footprint, by UUID."""
    needed = set()
    pending = list(main.links)
    while pending:
        key = pending.pop()
        if key in needed:
            continue
        if key not in docs:
            raise HardwareCIError(f"工程包缺少文档引用的 {key[0]} 库，无法完整检查。")
        needed.add(key)
        pending.extend(docs[key].links)
    deps = [
        d
        for kind in LIBRARIES
        for key, d in docs.items()
        if d.kind == kind and key in needed
    ]
    blobs = set().union(*(d.blobs for d in [main, *deps]))
    if blobs:
        resources = [d for d in docs.values() if d.kind == "BLOB" and d.blobs & blobs]
        if blobs.difference(*(d.blobs for d in resources)):
            raise HardwareCIError("工程包缺少设计文档引用的图形资源。")
        deps.extend(resources)
    if main.kind == "PCB":
        deps.extend(d for d in docs.values() if d.kind == "FONT")
    return [*deps, main]


def _relative(doc: Document, profile: dict) -> Path:
    title = _filename(doc.meta["title"])
    if doc.kind == "SCH_PAGE":
        parent = profile["schematics"][doc.meta["schematic"]]["name"]
        return Path("sch", _filename(parent), title + ".esch2")
    if doc.kind == "SCH":
        return Path("sch", title, title + ".ecfg")
    if doc.kind == "PANEL":
        return Path("panel", title + ".epan2")
    return Path("pcb", title + ".epcb2")


def _write(folder: Path, title: str, docs: dict, profile: dict) -> tuple[Path, dict]:
    config = "|\n".join(
        d.data.decode() for d in docs.values() if d.kind in {"BOARD", "CONFIG"}
    )
    index = {
        "name": title,
        "format": "folder",
        "cbb_project": 0,
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "config": config,
        "profile": profile,
    }
    directory = folder / title
    directory.mkdir(parents=True, exist_ok=False)
    project = directory / (title + ".eprj3")
    write_json(project, index)
    files = {}
    total = project.stat().st_size
    for doc in docs.values():
        if doc.kind not in DESIGN:
            continue
        rel = _relative(doc, profile)
        dest = directory / rel
        key = rel.as_posix().casefold()
        if key in files or not dest.resolve().is_relative_to(directory.resolve()):
            raise HardwareCIError("工程包的文档路径重复或越界。")
        parts = _parts(doc, docs) if doc.kind in ("SCH_PAGE", "PCB") else [doc]
        total += sum(len(p.data) for p in parts) + 2 * (len(parts) - 1)
        if total > MAX_INPUT * 2 or len(files) >= MAX_FILES - 1:
            raise HardwareCIError("工程展开后超出大小或文件数量限制。")
        dest.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with dest.open("xb") as stream:
            for i, part in enumerate(parts):
                if i:
                    stream.write(b"|\n")
                    digest.update(b"|\n")
                stream.write(part.data)
                digest.update(part.data)
        with dest.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").digest() != digest.digest():
                raise HardwareCIError("工程文档回读校验失败。")
        files[key] = {
            "uuid": doc.uid,
            "sha256": digest.hexdigest(),
            "documents": len(parts),
            "records": dict(doc.counts),
        }
    return project, files


def unpack(source: Path, out: Path) -> Path:
    """Build only the isolated design tree. No EDA session or cloud import is needed."""
    sha = input_hash(source)
    target = out / "local-import"
    manifest = out / "import.json"
    if (
        target.exists()
        or target.is_symlink()
        or manifest.exists()
        or manifest.is_symlink()
    ):
        raise HardwareCIError("导入目录已使用，未覆盖旧文件。")
    try:
        with ZipFile(source) as z:
            header = json.loads(z.read("project2.json"))
            if header.get("cbb_project"):
                raise HardwareCIError("请导入完整工程，而非复用模块。")
            if z.testzip():
                raise HardwareCIError("EDA 工程包 CRC 校验失败。")
            docs = _parse(z)
        profile = _profile(docs)
        out.mkdir(exist_ok=True, parents=True)
        # Publish only after all paths, dependencies, hashes and size limits check out.
        with TemporaryDirectory(dir=out) as temp:
            stage = Path(temp) / "design"
            index, files = _write(stage, _filename(header["title"]), docs, profile)
            project = target / index.relative_to(stage)
            digest = project_sha256(index)
            if input_hash(source) != sha:
                raise HardwareCIError("展开期间工程包发生变化，已中止。")
            if not target.resolve().is_relative_to(out.resolve()) or target.exists():
                raise HardwareCIError("导入目录已变化，未覆盖旧文件。")
            stage.rename(target)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        BadZipFile,
        NotImplementedError,
        EOFError,
        RecursionError,
        zlib.error,
    ) as exc:
        raise HardwareCIError(
            "无法完整读取 EDA 工程包，请确认是专业版导出的 .epro2。"
        ) from exc
    write_json(
        manifest,
        {
            "operation": "EPRU_TO_EPRJ3",
            "archive_sha256": sha,
            "project_sha256": digest,
            "documents": dict(Counter(k for k, _ in docs)),
            "files": files,
        },
    )
    return project
