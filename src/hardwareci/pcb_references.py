"""Auditable external native designs. Fetch from the authors, never bundle them."""

from __future__ import annotations

import hashlib
import json
import urllib.parse
import urllib.request
from pathlib import Path
from zipfile import ZipFile

from . import h618
from .adapters.easyeda import EasyEDAAdapter
from .errors import HardwareCIError
from .reporting import write_json

REFERENCES = {
    "h618": {
        "repository": h618.REPO,
        "revision": h618.REV,
        "license": "CC-BY-NC-SA-4.0",
        "source": "project/" + h618.PROJECT,
        "pcb": h618.PCB,
        "sha256": h618.FILES[h618.PROJECT],
        "license_sha256": h618.FILES["LICENSE"],
        "readme_sha256": h618.FILES["README.md"],
    },
    "usb3": {
        "repository": "mnblzs/usb3-redriver-pi3eqx7502",
        "revision": "38ad2b4db401fbfe71c8ba3b912dc9e5cb1f4b82",
        "license": "CERN-OHL-S-2.0",
        "source": "hardware/source/ProPrj_USB 3.0 ReDriver \u4e2d\u7ee7\u677f_PI3EQX7502AIZDEX_2026-09-01.epro2",
        "pcb": "70c7fb20fc6615e5",
        "sha256": "58f125e3eab8b45c1d78fba2736c7480520c0fcd76814fd7242a470cae22b081",
        "license_sha256": "7f5f157ad0ef933d9fb61ef69aba5a13f9e65d6d3519da10f9e2e5ff0e01d7e1",
        "readme_sha256": "81447d31478ca2b803357a06e642045f59963836329a2b4c7468ab5af89db3c6",
    },
    "m2": {
        "repository": "AAAzhengdianmoney/nano-pi5-m2-wireless-card",
        "revision": "c3ba00a48fce1e5f500ad9d40db70871fa6b5881",
        "license": "MIT",
        "source": "ProPrj_NANOPI_M5\u65e0\u7ebf\u7f51\u5361_2026-12-22.epro2",
        "pcb": "7fab9d43a439c54a",
        "sha256": "c90b9241c42b0d6820c2b4f8f6558947c4920f568d44b041be81520ed96db4f8",
        "license_sha256": "d243811f8e5fb2de12c4b974c10af02af6587fe49fa7eb9dd5036be543551958",
        "readme_sha256": "9550e89f38d1bf00c2a1a75317f92e44880369f9a7b8663be1ef38474a9aec51",
    },
}

_IMPORT_JS = """
const args = __OPTIONS__;
const file = await eda.sys_FileSystem.readFileFromFileSystem(args.path);
if (!file || file.size !== args.size) throw Error('cannot read local project archive');
const item = await eda.sys_FileManager.importProjectByProjectFile(
  file, 'JLCEDA Pro', {importOption: 'ImportDocument'},
  {operation: 'Offline Client Local Path', folderPath: args.folder, fileFormat: 'eprj3'});
if (!item?.uuid || item.uuid.length !== 64 || item.folderUuid) throw Error('local import failed');
return {local: true, name: item.friendlyName};
"""


def prepare(adapter: EasyEDAAdapter, name: str, out: Path) -> Path:
    spec = REFERENCES[name]
    archive = spec["source"].endswith(".epro2")
    mode = adapter._json(["mode", "query"])["value"]["mode"] if archive else None
    if archive and mode not in {"ONLINE", "HALF_OFFLINE"}:
        raise HardwareCIError(f"unsupported EDA mode: {mode}")
    out.mkdir(parents=True, exist_ok=False)
    directory = out / "upstream"
    directory.mkdir()
    for path, field in (
        ("LICENSE", "license_sha256"),
        ("README.md", "readme_sha256"),
        (spec["source"], "sha256"),
    ):
        url = "https://raw.githubusercontent.com/{repository}/{revision}/".format(
            **spec
        ) + urllib.parse.quote(path)
        with urllib.request.urlopen(url, timeout=90) as response:
            raw = response.read(16 * 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != spec[field]:
            raise HardwareCIError(f"BLOCKED: source SHA-256 mismatch: {path}")
        with (directory / Path(path).name).open("xb") as stream:
            stream.write(raw)
    source = directory / Path(spec["source"]).name
    write_json(out / "source.json", spec)
    if not archive:
        return source
    if mode == "ONLINE":
        from .native_archive import unpack

        return unpack(source, out)
    return import_local_archive(adapter, source, out)


def import_local_archive(adapter: EasyEDAAdapter, source: Path, out: Path) -> Path:
    """Import only via the explicit local-folder operation, never a cloud project."""
    if adapter._json(["mode", "query"])["value"]["mode"] != "HALF_OFFLINE":
        raise HardwareCIError("当前模式不支持本地工程包导入，未创建云工程。请使用 .eprj2 或 .eprj3 文件夹。")
    with source.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    with ZipFile(source) as z:
        if (
            z.testzip()
            or "project2.json" not in z.namelist()
            or not any(p.endswith(".epru") for p in z.namelist())
        ):
            raise HardwareCIError("invalid native EasyEDA archive")
    target = (out / "local-import").absolute()
    target.mkdir()
    options = {"path": str(source.resolve()), "size": source.stat().st_size, "folder": str(target)}
    result, evidence = adapter._invoke(
        None, _IMPORT_JS.replace("__OPTIONS__", json.dumps(options)), verify_session=True
    )
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise HardwareCIError("source archive changed during import")
    evidence.update({"client_mode": "HALF_OFFLINE", "source_scope": "LOCAL_ARCHIVE"})
    evidence["cli"]["commands"].insert(0, "mode query")
    write_json(
        out / "import.json",
        {"result": result, "evidence": evidence, "operation": "Offline Client Local Path", "archive_sha256": sha},
    )
    indexes = list(target.glob("*/*.eprj3"))
    if (
        len(indexes) != 1
        or result.get("local") is not True
        or not indexes[0].resolve().is_relative_to(target.resolve())
    ):
        raise HardwareCIError("local import produced no unique .eprj3 project")
    return indexes[0]
