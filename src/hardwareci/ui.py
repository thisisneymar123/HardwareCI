"""Loopback UI. Accept project contents and registered audit IDs, never shell commands or local paths."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
import webbrowser
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import examples, h618, inputs, pcb, pcb_references
from .adapters.easyeda import EasyEDAAdapter
from .errors import HardwareCIError
from .reporting import write_json
from .review import TITLES, board_title, catalog

WEB = Path(__file__).with_name("web")
INPUT_ERRORS = (
    HardwareCIError,
    OSError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def render(data: dict, token: str = "", targets: list | None = None) -> bytes:
    """Make the browser and standalone export use the same assets and data boundary."""

    def asset(name):
        return (WEB / name).read_text("utf-8")

    content = json.dumps(
        {**data, "token": token, "targets": targets or []},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    html = (
        asset("index.html")
        .replace("{{NONCE}}", secrets.token_hex(16))
        .replace("{{CONNECT}}", "'self'" if token else "'none'")
        .replace("{{CSS}}", asset("app.css"))
        .replace("{{ICONS}}", asset("icons.svg"))
        .replace("{{CODE}}", asset("board.js") + "\n" + asset("app.js"))
        .replace("{{DATA}}", content)
    )
    return html.encode("utf-8")


@dataclass(frozen=True)
class Target:
    kind: str
    title: str
    project: Path | None = None
    uuid: str | None = None
    sha: str | None = None
    members: tuple[Target, ...] = ()
    skipped: int = 0


def _choices(path: Path, boards: list[dict]) -> list[Target]:
    sha = pcb.design_hash(path)
    if not boards:
        raise HardwareCIError("没有可检查的 PCB，未判定为通过。")
    skipped = 0
    if path.suffix.lower() == ".eprj3":
        count = len(json.loads(path.read_text("utf-8-sig"))["profile"]["pcbs"])
        skipped = max(0, count - len(boards))
    titles = Counter(board_title(doc) for doc in boards)
    items = []
    for doc in boards:
        title = board_title(doc)
        duplicate = titles[title] > 1
        if title == doc["name"] and path.stem != title:
            title = f"{path.stem} · {title}"
        if duplicate:
            title += " · " + doc["uuid"]
        items.append(Target("pcb", title, path, doc["uuid"], sha, skipped=skipped))
    if 1 < len(items) <= 16:
        items.append(
            Target(
                "batch",
                f"{path.stem} · 全部 {len(items)} 块 PCB",
                path,
                sha=sha,
                members=tuple(items),
                skipped=skipped,
            )
        )
    return items


def _targets(projects: list[Path], root: Path, runs: Path) -> list[Target]:
    targets = []
    for path in projects:
        if path.is_dir():
            indexes = list(path.glob("*.eprj3"))
            if path.is_symlink() or len(indexes) != 1:
                raise HardwareCIError("文件夹内应直接包含唯一的 .eprj3 工程索引。")
            path = indexes[0]
        if runs.resolve().is_relative_to(path.resolve().parent):
            raise HardwareCIError("choose --runs outside the project directory")
        sha = inputs.input_hash(path)
        if path.suffix.lower() == ".epro2":
            targets.append(Target("index", path.name, path, sha=sha))
            continue
        if path.suffix.lower() == ".eprj2":
            title = TITLES["h618"] if sha == h618.FILES[h618.PROJECT] else path.stem
            known = sha == h618.FILES[h618.PROJECT]
            targets.append(
                Target(
                    "pcb" if known else "index",
                    title,
                    path,
                    h618.PCB if known else None,
                    sha,
                )
            )
            continue
        targets.extend(_choices(path, inputs.folder_boards(path)))
    if not any(t.sha == h618.FILES[h618.PROJECT] for t in targets):
        targets.append(
            Target("reference", TITLES["h618"], sha=h618.FILES[h618.PROJECT])
        )
    if (root / "examples" / examples.CASES[0] / "expected.json").is_file():
        targets.append(Target("examples", "回归用例 · 10 组"))
    return targets


class Workshop:
    def __init__(
        self,
        runs: Path,
        repairs: list[Path],
        projects: list[Path],
        executable=None,
        root=Path("."),
    ):
        self.runs, self.repairs, self.executable, self.root = (
            runs.absolute(),
            repairs,
            executable,
            root,
        )
        self.token = secrets.token_hex(32)
        self.targets = _targets(projects, root, runs)
        self.lock = threading.Lock()
        self.job = {"state": "idle"}
        self._publish(catalog(runs, repairs, root))

    def _publish(self, data: dict) -> None:
        # A catalog refresh can reorder the list. A stale tab must never receive
        # the board now occupying a different revision's numeric index.
        self.snapshot = (secrets.token_hex(12), data)

    def choices(self) -> list[dict]:
        return [
            {
                "title": t.title,
                "kind": t.kind,
                "id": i,
                "sha": t.sha,
                "pcb": t.uuid,
                "skipped": t.skipped,
            }
            for i, t in enumerate(self.targets)
        ]

    def page(self) -> bytes:
        version, data = self.snapshot
        boards = []
        for board in data["boards"]:
            r = board["report"]
            summary = {
                "id": board["id"],
                "title": board["title"],
                "deferred": True,
                "report": {
                    "project_sha256": r["project_sha256"],
                    "pcb": r["pcb"],
                    "copper_layers": r["copper_layers"],
                    "inventory": r["inventory"],
                    "pcb_drc": {"violations": r["pcb_drc"]["violations"]},
                },
            }
            if fix := board.get("fix"):
                summary["fix"] = {
                    "after": {"id": fix["after"]["id"]},
                    "record": {"violations": fix["record"]["violations"]},
                }
            boards.append(summary)
        return render(
            {
                "version": version,
                "boards": boards,
                "notices": data["notices"],
                "suite": {"deferred": True} if data["suite"] else None,
            },
            self.token,
            self.choices(),
        )

    def detail(self, version: str, key: str) -> bytes | None:
        current, data = self.snapshot
        if version != current:
            return None
        if key == "suite":
            entry = data["suite"]
        elif key.isdecimal() and len(key) <= 8 and int(key) < len(data["boards"]):
            entry = data["boards"][int(key)]
        else:
            return None
        if not entry:
            return None
        return json.dumps(
            entry, allow_nan=False, ensure_ascii=False, separators=(",", ":")
        ).encode()

    def _reserve(self, kind: str, title: str) -> str | None:
        with self.lock:
            if self.job["state"] == "running":
                return None
            uid = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
            self.job = {
                "state": "running",
                "id": uid,
                "title": title,
                "kind": kind,
                "started": time.time(),
            }
            return uid

    def _finish(self, **result):
        with self.lock:
            self.job = {**self.job, **result}

    def _directory(self, name: str, uid: str) -> Path:
        folder = self.runs / name / uid
        if not folder.resolve().is_relative_to(self.runs.resolve()) or folder.exists():
            raise HardwareCIError("unexpected output directory")
        return folder

    def add(self, stream, length: int) -> bool:
        uid = self._reserve("index", "读取工程目录")
        if not uid:
            return False
        folder = None
        try:
            folder = self._directory("ui-inputs", uid)
            project = inputs.receive(stream, length, folder / "source")
        except INPUT_ERRORS as exc:
            if (
                folder
                and folder.exists()
                and folder.resolve().is_relative_to(self.runs.resolve())
            ):
                shutil.rmtree(folder, ignore_errors=True)
            self._finish(state="error", error=str(exc)[:350])
            return True
        self._finish(title=project.name)
        target = Target("index", project.name, project)
        threading.Thread(
            target=self._run, args=(target, uid, folder), daemon=False
        ).start()
        return True

    def start(self, index: int) -> bool:
        target = self.targets[index]
        uid = self._reserve(target.kind, target.title)
        if not uid:
            return False
        # A headless EDA session must be closed even if the browser goes away.
        threading.Thread(target=self._run, args=(target, uid), daemon=False).start()
        return True

    def _run(self, target: Target, uid: str, staged: Path | None = None) -> None:
        result = {"state": "error", "error": "检查中止。当前仍显示之前的记录。"}
        try:
            if target.kind == "index":
                source = target.project
                if not source or (
                    target.sha and inputs.input_hash(source) != target.sha
                ):
                    raise HardwareCIError("工程已变化，请重新选择。")
                directory = staged or self._directory("ui-inputs", uid)
                directory.mkdir(parents=True, exist_ok=staged is not None)
                project, boards = inputs.inspect(source, directory, self.executable)
                choices = _choices(project, boards)
                ids = []
                with self.lock:
                    for choice in choices:
                        existing = next(
                            (
                                i
                                for i, t in enumerate(self.targets)
                                if (t.kind, t.sha, t.uuid)
                                == (choice.kind, choice.sha, choice.uuid)
                            ),
                            None,
                        )
                        if existing is None:
                            ids.append(len(self.targets))
                            self.targets.append(choice)
                        else:
                            ids.append(existing)
                            self.targets[existing] = choice
                result = {"state": "ready", "options": ids, "choices": self.choices()}
            elif target.kind == "examples":
                out = self._directory("ui", uid)
                examples.run_examples(out, root=self.root, executable=self.executable)
                data = catalog(self.runs, self.repairs, self.root)
                if not data["suite"] or not data["suite"]["path"].endswith(uid):
                    raise HardwareCIError("新回归记录不完整，未替换历史结果。")
                self._publish(data)
                result = {"state": "done", "suite": True}
            else:
                result = self._audits(target, uid)
        except INPUT_ERRORS as exc:
            print(f"Job {uid}: {exc}", flush=True)
            result = {"state": "error", "error": str(exc)[:350]}
        finally:
            self._finish(**result)

    def _audits(self, target: Target, uid: str) -> dict:
        out = self._directory("ui", uid)
        adapter = EasyEDAAdapter(self.executable, timeout=300000)
        source = target.project
        if target.kind == "reference":
            source = pcb_references.prepare(adapter, "h618", out)
            out = out / "audit"
        if not source or pcb.design_hash(source) != target.sha:
            raise HardwareCIError("工程已变化，请重新选择工程。")
        results, failures = [], []
        items = target.members or (target,)
        for n, item in enumerate(items):
            self._finish(
                title=item.title,
                step=n + 1,
                total=len(items),
                phase="原生 PCB DRC 与引脚核对",
            )
            dest = out / f"pcb-{n + 1}" if target.members else out
            try:
                if pcb.design_hash(source) != item.sha:
                    raise HardwareCIError("工程在检查期间发生变化")
                report = pcb.audit(adapter, source, dest, item.uuid, view=True)[0]
                key = report["project_sha256"] + ":" + report["pcb"]["uuid"]
                write_json(dest / "input.json", {"id": key, "title": item.title})
                results.append(
                    {
                        "board": key,
                        "title": item.title,
                        "drc": report["pcb_drc"]["violations"],
                        "ratlines": report["pcb_drc"]["ratlines"],
                        "pins": report["pin_check"]["status"],
                    }
                )
            except INPUT_ERRORS as exc:
                failures.append({"title": item.title, "reason": str(exc)[:350]})
        if not results:
            raise HardwareCIError(
                "；".join(f["title"] + "：" + f["reason"] for f in failures)
            )
        self._finish(phase="核验报告与原始记录")
        data = catalog(self.runs, self.repairs, self.root)
        loaded = set()
        for b in data["boards"]:
            for view in [b, *([b["fix"]["after"]] if b.get("fix") else [])]:
                if uid in view["path"]:
                    loaded.add(view["id"])
        for item in results:
            if item["board"] not in loaded:
                failures.append(
                    {"title": item["title"], "reason": "新记录未通过完整性核验"}
                )
        ready = [r for r in results if r["board"] in loaded]
        if not ready:
            reason = next((n for n in data["notices"] if uid in n), "")
            raise HardwareCIError("新证据未通过完整性检查，未替换历史结果。" + reason)
        self._publish(data)
        return {
            "state": "done",
            "board": ready[0]["board"],
            "drc": ready[0]["drc"],
            "results": ready,
            "failures": failures,
        }


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, app: Workshop, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.host = f"127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: ReviewServer

    def _send(self, status, content=b"", mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(content)

    def _local(self):
        origin = self.headers.get("Origin")
        navigation = (
            self.command == "GET"
            and self.path == "/"
            and self.headers.get("Sec-Fetch-Mode") == "navigate"
            and self.headers.get("Sec-Fetch-Dest") == "document"
        )
        return (
            self.headers.get("Host") == self.server.host
            and origin in {None, "http://" + self.server.host}
            and (
                navigation
                or self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")
            )
        )

    def do_GET(self):
        if not self._local():
            return self._send(403)
        if self.path == "/":
            return self._send(200, self.server.app.page(), "text/html")
        if self.headers.get("X-HardwareCI") != self.server.app.token:
            return self._send(403)
        if self.path == "/api/job":
            return self._send(200, json.dumps(self.server.app.job).encode())
        match = re.fullmatch(r"/api/data/([a-f0-9]{24})/(suite|[0-9]{1,8})", self.path)
        if match:
            body = self.server.app.detail(*match.groups())
            if body:
                return self._send(200, body)
        self._send(404)

    def do_POST(self):
        app = self.server.app
        if (
            not self._local()
            or self.path not in {"/api/job", "/api/project"}
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
            or self.headers.get("X-HardwareCI") != app.token
        ):
            return self._send(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            self.connection.settimeout(90)
            if self.path == "/api/project":
                if not 0 < size <= inputs.MAX_INPUT + inputs.MAX_MANIFEST:
                    return self._send(413)
                if self.headers.get("Content-Type") != "application/octet-stream":
                    return self._send(400)
                if not app.add(self.rfile, size):
                    return self._send(409)
                return self._send(202, json.dumps(app.job).encode())
            if (
                not 0 < size <= 128
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self._send(400)
            payload = json.loads(self.rfile.read(size))
            if (
                not isinstance(payload, dict)
                or set(payload) != {"target"}
                or type(payload["target"]) is not int
                or not 0 <= payload["target"] < len(app.targets)
            ):
                return self._send(400)
        except (ValueError, TypeError):
            return self._send(400)
        if not app.start(payload["target"]):
            return self._send(409)
        self._send(202, json.dumps(app.job).encode())

    def log_message(self, fmt, *args):
        pass


def launch(args) -> int:
    if any(not (p / "repair.json").is_file() for p in args.repair):
        raise HardwareCIError("--repair expects the folder containing repair.json")
    if args.export:
        if args.project or args.export.suffix.lower() != ".html":
            raise HardwareCIError("use --export new-file.html without --project")
        data = catalog(args.runs, args.repair)
        if not data["boards"] and not data["suite"]:
            raise HardwareCIError("no complete audits or regression results to export")
        args.export.parent.mkdir(parents=True, exist_ok=True)
        with args.export.open("xb") as stream:
            stream.write(render(data))
        print(args.export.resolve())
        if args.open:
            webbrowser.open(args.export.resolve().as_uri())
        return 0
    if not 0 <= args.port <= 65535:
        raise HardwareCIError("invalid port")
    app = Workshop(args.runs, args.repair, args.project, args.executable)
    with ReviewServer(app, args.port) as server:
        url = "http://" + server.host + "/"
        print("HardwareCI: " + url, flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
