"""Read a selected JLCEDA project through the logged-in desktop editor, without switching it."""

from __future__ import annotations

import base64
import json
import re
import secrets
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from zipfile import BadZipFile, ZipFile

from . import inputs
from .adapters.easyeda import EasyEDAAdapter
from .errors import CliError, HardwareCIError
from .reporting import write_json

SCRIPT = Path(__file__).with_name("adapters") / "eda_import.js"
INLINE = 4 * 1024**2
MESSAGES = {
    "login": "请先登录嘉立创 EDA 专业版桌面客户端，再重新连接。",
    "changed": "窗口、账号或工程已变化，请刷新列表并重新选择。",
    "missing": "当前账号找不到该工程，请核对工程链接和访问权限。",
    "download": "EDA 未返回工程包。请在桌面端打开一个工程，并核对网络和「工程管理 > 下载工程」权限。",
    "write": "EDA 未能写入较大的工程包。请手动导出 .epro2，再从本机打开。",
    "size": "工程包超过 256 MiB，未导入。",
    "mismatch": "工程身份、大小或校验值不一致，未使用这个工程包。",
}


def project_id(link: str) -> str:
    """Parse an editor link locally. Never fetch a supplied URL or pass it to EDA."""
    value = link.strip()
    if re.search(r"[\x00-\x20\x7f]", value):
        raise ValueError("无效的工程链接")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", value):
        try:
            url = urlsplit(value)
            fields = parse_qsl(url.query, keep_blank_values=True, max_num_fields=24)
            fields += parse_qsl(url.fragment, keep_blank_values=True, max_num_fields=24)
        except ValueError:
            raise ValueError("无效的工程链接") from None
        ids = [v for k, v in fields if k == "id"]
        if (
            url.scheme != "https"
            or url.netloc.lower() not in {"pro.lceda.cn", "pro.easyeda.com"}
            or url.path not in {"/editor", "/editor/"}
            or len(ids) != 1
            or not re.fullmatch(r"[0-9a-fA-F]{32}", ids[0])
        ):
            raise ValueError("请粘贴专业版编辑器工程链接或 32 位工程 UUID。")
        value = ids[0]
    return value.lower()


def validate_request(data: dict) -> dict:
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError("invalid EDA request")
    if data == {"action": "list"}:
        return data
    if not re.fullmatch("[0-9a-f]{32}", data.get("entry", "")):
        raise ValueError("invalid EDA selection")
    if set(data) == {"action", "entry"} and data["action"] in {"browse", "import"}:
        return data
    if set(data) == {"action", "entry", "link"} and data["action"] == "lookup":
        return {**data, "link": project_id(data["link"])}
    raise ValueError("invalid EDA request")


def _users(adapter: EasyEDAAdapter) -> list[dict]:
    return [
        w
        for w in adapter._json(["session", "list"])["value"]
        if w.get("origin") == "user"
        and w.get("headless") is False
        and w.get("status") == "alive"
        and w.get("sessionId")
        and w.get("renderId") is not None
    ]


def _identity(window: dict) -> tuple:
    return window["sessionId"], window["renderId"]


def _invoke(adapter: EasyEDAAdapter, window: dict, args: dict) -> dict:
    # Do not use EasyEDAAdapter._invoke: that owns a *new* unlogged-in session.
    session = window["sessionId"]
    result = adapter._json(
        [
            "invoke",
            "--session",
            session,
            "--code-file",
            str(SCRIPT.resolve()),
            "--args",
            json.dumps(args, separators=(",", ":")),
            "--timeout",
            str(adapter.timeout),
        ],
        timeout=adapter.timeout + 10000,
    ).get("value")
    if [_identity(w) for w in _users(adapter) if w["sessionId"] == session] != [
        _identity(window)
    ]:
        raise HardwareCIError(MESSAGES["changed"])
    if not isinstance(result, dict):
        raise HardwareCIError("EDA 没有返回可用的工程信息。")
    if error := result.get("error"):
        raise HardwareCIError(MESSAGES.get(error, "EDA 请求失败，请重新连接。"))
    scope = result.get("scope")
    if (
        not isinstance(scope, dict)
        or not re.fullmatch("[0-9a-f]{64}", scope.get("account", ""))
        or not isinstance(scope.get("current"), str)
        or args.get("scope", scope) != scope
    ):
        raise HardwareCIError(MESSAGES["changed"])
    return result


@dataclass(frozen=True)
class Snapshot:
    archive: Path
    title: str
    sha256: str
    mode: str
    version: str
    stamp: str
    documents: dict[str, dict[str, str]]

    def summary(self) -> dict:
        return {
            "title": self.title,
            "archive_sha256": self.sha256,
            "mode": self.mode,
            "version": self.version,
            "stamp": self.stamp,
            "pages": len(self.documents["SCH_PAGE"]),
            "pcbs": len(self.documents["PCB"]),
        }

    def check_index(self, path: Path) -> None:
        profile = json.loads(path.read_text("utf-8-sig"))["profile"]
        for group, kind in (
            ("pcbs", "PCB"),
            ("schematics", "SCH"),
            ("sheets", "SCH_PAGE"),
        ):
            if set(profile.get(group, {})) != self.documents[kind].keys():
                raise HardwareCIError(
                    "导入后的 PCB 或原理图目录与工程包不一致，已停止。"
                )


def _documents(z: ZipFile) -> dict[str, dict[str, str]]:
    """Read only native document identities and labels, not geometry or a substitute DRC."""
    docs = {"PCB": {}, "SCH": {}, "SCH_PAGE": {}}
    for name in z.namelist():
        if not name.lower().endswith(".epru"):
            continue
        kind, uid = None, None
        with z.open(name) as stream:
            for line in stream:
                end = line.find(b"||")
                if end < 0:
                    continue
                head = line[:end]
                if b"DOCHEAD" not in head and b"META" not in head:
                    continue
                tag = json.loads(head.decode("utf-8-sig")).get("type")
                if tag == "DOCHEAD":
                    item = json.loads(line[end + 2 :].rstrip().removesuffix(b"|"))
                    kind, uid = item.get("docType"), item.get("uuid")
                    if kind in docs:
                        if not isinstance(uid, str) or not uid or uid in docs[kind]:
                            raise HardwareCIError("工程包内的文档标识缺失或重复。")
                        docs[kind][uid] = uid
                elif tag == "META" and kind in docs:
                    title = json.loads(line[end + 2 :].rstrip().removesuffix(b"|")).get(
                        "title"
                    )
                    if isinstance(title, str) and title:
                        docs[kind][uid] = title
    return docs


def _verify(path: Path, project: dict, result: dict) -> dict:
    size = result.get("size")
    if (
        result.get("project") != project
        or type(size) is not int
        or not 0 < size <= inputs.MAX_INPUT
        or not re.fullmatch("[0-9a-f]{64}", result.get("sha256", ""))
    ):
        raise HardwareCIError(MESSAGES["mismatch"])
    if size <= INLINE:
        try:
            content = base64.b64decode(result["data"], validate=True)
        except (KeyError, ValueError, TypeError):
            raise HardwareCIError(MESSAGES["mismatch"]) from None
        with path.open("xb") as stream:
            stream.write(content)
    if (
        path.is_symlink()
        or not path.is_file()
        or not path.resolve().is_relative_to(path.parent.resolve())
        or path.stat().st_size != size
        or inputs.input_hash(path) != result["sha256"]
    ):
        raise HardwareCIError(MESSAGES["mismatch"])
    try:
        with ZipFile(path) as z:
            if (
                z.testzip()
                or json.loads(z.read("project2.json"))["title"] != project["title"]
            ):
                raise HardwareCIError(MESSAGES["mismatch"])
            return _documents(z)
    except (BadZipFile, KeyError, NotImplementedError, ValueError, zlib.error):
        raise HardwareCIError("EDA 工程包损坏或格式不支持。") from None


class ProjectBrowser:
    """One short-lived selection page per workbench. Only opaque handles cross the API."""

    def __init__(self, executable=None):
        self.executable = executable
        self.entries = {}

    def _entry(self, action: str, window: dict, **args) -> str:
        key = secrets.token_hex(16)
        self.entries[key] = (action, _identity(window), args)
        return key

    def request(self, request: dict, directory: Path) -> dict | Snapshot:
        request = validate_request(request)
        try:
            adapter = EasyEDAAdapter(self.executable, timeout=120000)
            # These independent process-level reads do not touch the editor.
            # The selected window and account are still checked before and after invoke.
            with ThreadPoolExecutor(max_workers=2) as pool:
                mode_read = pool.submit(adapter._json, ["mode", "query"])
                sessions = pool.submit(_users, adapter)
                probe = adapter.probe()
                if probe["status"] != "VERIFIED":
                    raise HardwareCIError(
                        "EDA 连接未通过验证，请检查桌面客户端和 CLI 版本。"
                    )
                mode = mode_read.result()["value"]["mode"]
                if mode not in {"HALF_OFFLINE", "ONLINE"}:
                    raise HardwareCIError("当前 EDA 不是联网模式，请使用本机工程。")
                windows = sessions.result()
            return self._request(adapter, request, directory, mode, probe["version"], windows)
        except CliError:
            # CLI errors may contain arguments, local paths or the upstream response.
            raise HardwareCIError(
                "未能读取嘉立创 EDA。请打开并登录专业版桌面客户端，确认 CLI 可连接后刷新。"
            ) from None

    def _request(self, adapter, request, directory, mode, version, windows):
        if not windows:
            raise HardwareCIError(
                "未找到 EDA 窗口，请在本机打开并登录嘉立创 EDA 专业版。"
            )
        action = request["action"]
        info = {"state": "sources", "mode": mode, "version": version}
        if action == "list":
            self.entries.clear()
            if len(windows) > 1:
                return {
                    **info,
                    "windows": [
                        {
                            "title": w.get("title") or f"窗口 {i + 1}",
                            "entry": self._entry("browse", w),
                        }
                        for i, w in enumerate(windows)
                    ],
                }
            window, args = windows[0], {}
        else:
            entry = self.entries.get(request["entry"])
            if not entry or entry[0] != action:
                raise HardwareCIError(MESSAGES["changed"])
            matches = [w for w in windows if _identity(w) == entry[1]]
            if len(matches) != 1:
                raise HardwareCIError(MESSAGES["changed"])
            window, args = matches[0], entry[2].copy()
            if action == "lookup":
                args["lookup"] = request["link"]
            if action == "import":
                self.entries.clear()
                return self._download(adapter, window, args, directory, mode, version)
        result = _invoke(adapter, window, args)
        scope = result["scope"]
        self.entries.clear()
        rows = []
        partial = result.get("partial", False)
        for item in result["rows"]:
            uid = item["id"]
            if (
                not all(
                    isinstance(item.get(k), str)
                    for k in ("id", "title", "team", "folder")
                )
                or not item["title"]
                or not (
                    re.fullmatch("[0-9a-fA-F]{32}", uid)
                    or (
                        uid == scope["current"] and re.fullmatch("[0-9a-fA-F]{64}", uid)
                    )
                )
                or (args.get("folder") and item["folder"] != args["folder"])
                or (args.get("lookup") and uid != args["lookup"])
            ):
                partial = True
                continue
            rows.append(
                {
                    "title": item["title"],
                    "short": uid[:8],
                    "active": uid == scope["current"],
                    "entry": self._entry("import", window, scope=scope, project=item),
                }
            )
        if action == "lookup" and len(rows) != 1:
            raise HardwareCIError(MESSAGES["missing"])

        def browse(**options):
            return self._entry("browse", window, scope=scope, **options)

        team = result.get("team")
        offset, end = result.get("offset", 0), result.get("end", len(rows))
        total = result.get("total", len(rows))
        page = {k: args[k] for k in ("team", "folder") if k in args}
        return {
            **info,
            "rows": rows,
            "partial": partial,
            "matched": bool(result.get("matched")),
            "lookup": self._entry("lookup", window, scope=scope),
            "root": browse(),
            "teams": [
                {
                    "name": t["name"],
                    "selected": t["id"] == team,
                    "entry": browse(team=t["id"]),
                }
                for t in result.get("teams", [])
            ],
            "folders": [
                {
                    "name": f["name"],
                    "selected": f["id"] == args.get("folder"),
                    "entry": browse(team=team, folder=f["id"]),
                }
                for f in result.get("folders", [])
            ],
            "total": total,
            "offset": offset,
            "end": end,
            "previous": browse(**page, offset=max(0, offset - 40)) if offset else None,
            "next": browse(**page, offset=end) if end < total else None,
        }

    @staticmethod
    def _download(adapter, window, args, directory, mode, version) -> Snapshot:
        source = directory / "source"
        directory.mkdir(parents=True, exist_ok=False)
        archive = source / "HardwareCI.epro2"
        project = args["project"]
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            incoming = Path(tmp).absolute() / archive.name
            result = _invoke(
                adapter,
                window,
                {
                    **args,
                    "limit": inputs.MAX_INPUT,
                    "inline": INLINE,
                    "output": incoming.as_posix(),
                },
            )
            method = (
                "getProjectFile"
                if len(project["id"]) == 64
                else "getProjectFileByProjectUuid"
            )
            if result.get("method") != method:
                raise HardwareCIError(MESSAGES["mismatch"])
            documents = _verify(incoming, project, result)
            source.mkdir()
            incoming.rename(archive)
        snap = Snapshot(
            archive,
            project["title"],
            result["sha256"],
            mode,
            version,
            datetime.now().astimezone().isoformat(timespec="seconds"),
            documents,
        )
        write_json(
            directory / "source-evidence.json",
            {
                **snap.summary(),
                "project": project,
                "archive": "source/HardwareCI.epro2",
                "documents": documents,
                "size": result["size"],
                "method": result["method"],
                "session_lifecycle": "USER_SESSION_PRESERVED",
                "cli": {
                    "version": version,
                    "session_id": window["sessionId"],
                    "commands": [
                        "doctor",
                        "mode query",
                        "session list",
                        "invoke --code-file eda_import.js --args <selection>",
                        "session list",
                    ],
                },
            },
        )
        return snap
