"""Loopback UI. Accept project contents and registered audit IDs, never shell commands or local paths."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import sys
import threading
import time
import webbrowser
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, eda_import, examples, h618, inputs, pcb, pcb_references
from .adapters.easyeda import EasyEDAAdapter, _find_executable
from .agent import bridge
from .agent.inbox import public_cases
from .design import DesignLab
from .errors import CliError, HardwareCIError
from .repair.planner import digest
from .reporting import write_json
from .review import TITLES, board_title, catalog

WEB = Path(__file__).with_name("web")
# Only place the R1 callout on the two reviewed renderings, never on a
# same-named re-export whose symbols or page geometry may have moved.
R1_IMAGES = {
    "good": "54097460326dac95d71f147b8f08128700fdd1008c7138f80768eb9b90ae1127",
    "bad": "2219ecd96be03fd65a5ec4e0d0367c71064d60c96781f572ef260275aaa787c6",
}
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


def _job_error(exc: Exception) -> str:
    if isinstance(exc, CliError):
        # CLI envelopes can contain paths and invocation arguments, not user instructions.
        if "timeout" in str(exc).lower():
            return "嘉立创 EDA 响应超时，未取得完整结果。请确认桌面客户端可响应后重试。"
        return "嘉立创 EDA 原生检查未完成。请启动专业版桌面客户端，确认 CLI 已连接且版本匹配后重试。"
    if isinstance(exc, OSError):
        return "本机读写失败，请检查目录权限、文件名长度和可用空间。"
    return str(exc)[:350]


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
        .replace(
            "{{CSS}}",
            "\n".join(asset(f) for f in ("app.css", "design.css", "mcp.css", "guide.css")),
        )
        .replace("{{ICONS}}", asset("icons.svg"))
        .replace(
            "{{CODE}}",
            "\n".join(
                asset(f)
                for f in ("board.js", "eda.js", "design.js", "chat.js", "mcp.js", "guide.js", "app.js")
            ),
        )
        .replace("{{DATA}}", content)
    )
    return html.encode("utf-8")


def _suite_index(suite):
    """Skip all 20 base64 PNGs on startup. Offline HTML still embeds every image."""
    cases = []
    for i, original in enumerate(suite["cases"]):
        case = original.copy()
        for variant, expected in R1_IMAGES.items():
            item = case[variant] = original[variant].copy()
            image = item.pop("image")
            item["imageKey"] = f"c{i}-{variant}"
            if case["name"] == "02-resistor-regression":
                item["r1Focus"] = hashlib.sha256(image.encode("ascii")).hexdigest() == expected
        cases.append(case)
    return {**suite, "cases": cases}


@dataclass(frozen=True)
class Target:
    kind: str
    title: str
    project: Path | None = None
    uuid: str | None = None
    sha: str | None = None
    members: tuple[Target, ...] = ()
    skipped: int = 0
    source: eda_import.Snapshot | None = None


def _choices(
    path: Path, boards: list[dict], source: eda_import.Snapshot | None = None
) -> list[Target]:
    sha = pcb.design_hash(path)
    if not boards:
        uid = inputs.schematic_id(path)
        return [Target("schematic", source.title if source else path.stem, path, uid, sha, source=source)]
    skipped = 0
    if path.suffix.lower() == ".eprj3":
        count = len(json.loads(path.read_text("utf-8-sig"))["profile"]["pcbs"])
        skipped = max(0, count - len(boards))
    titles = Counter(board_title(doc) for doc in boards)
    items = []
    for doc in boards:
        title = board_title(doc)
        duplicate = titles[title] > 1
        if source and title != source.title:
            title = f"{source.title} · {title}"
        elif title == doc["name"] and path.stem != title:
            title = f"{path.stem} · {title}"
        if duplicate:
            title += " · " + doc["uuid"]
        items.append(
            Target("pcb", title, path, doc["uuid"], sha, skipped=skipped, source=source)
        )
    if 1 < len(items) <= 16:
        items.append(
            Target(
                "batch",
                f"{path.stem} · 全部 {len(items)} 块 PCB",
                path,
                sha=sha,
                members=tuple(items),
                skipped=skipped,
                source=source,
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
        self.job_changed = threading.Condition(self.lock)
        self.job = {"state": "idle"}
        self.eda = eda_import.ProjectBrowser(executable)
        self.download: tuple[str, eda_import.Snapshot] | None = None
        self.recent: dict | None = None
        self.cache = {}
        self._publish(self._catalog())

    def _catalog(self):
        sources = {}
        data = catalog(self.runs, self.repairs, self.root, cache=self.cache, sources=sources)
        return {**data, "_sources": sources}

    def _publish(self, data: dict) -> None:
        # A catalog refresh can reorder the list. A stale tab must never receive
        # the board now occupying a different revision's numeric index.
        version = secrets.token_hex(12)
        lab = DesignLab(version, data.pop("_sources", {}), data, self.runs, self.root)
        data["publicCases"] = public_cases(lab)
        with self.lock:
            self.lab = lab
            self.snapshot = (version, data)

    def choices(self) -> list[dict]:
        return [
            {
                "title": t.title,
                "kind": t.kind,
                "id": i,
                "sha": t.sha,
                "pcb": t.uuid,
                "skipped": t.skipped,
                "layout": bool(t.kind == "pcb" and t.project and t.project.suffix.lower() == ".eprj3"),
                **({"source": t.source.summary()} if t.source else {}),
            }
            for i, t in enumerate(self.targets)
        ]

    def page(self, *, mcp=False) -> bytes:
        version, data = self.snapshot
        boards = []
        for board in data["boards"]:
            r = board["report"]
            summary = {
                "id": board["id"],
                "title": board["title"],
                "stamp": board["stamp"],
                "deferred": True,
                "report": {
                    "project_sha256": r["project_sha256"],
                    "pcb": r["pcb"],
                    "copper_layers": r["copper_layers"],
                    "inventory": r["inventory"],
                    "pcb_drc": {"violations": r["pcb_drc"]["violations"]},
                    "pin_check": {"status": r["pin_check"]["status"]},
                },
            }
            if "eda" in board:
                summary["eda"] = board["eda"]
            if fix := board.get("fix"):
                summary["fix"] = {
                    "after": {"id": fix["after"]["id"]},
                    "record": {"violations": fix["record"]["violations"]},
                }
            boards.append(summary)
        return render(
            {
                "version": version,
                "appVersion": __version__,
                "edaAvailable": bool(_find_executable(self.executable)),
                "publicCases": data["publicCases"],
                "mcp": mcp,
                "recent": self.recent,
                "boards": boards,
                "sheets": [
                    {k: item[k] for k in ("id", "title", "sha", "uuid", "stamp", "components", "nets")}
                    for item in data.get("sheets", [])
                ],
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
            entry = _suite_index(data["suite"]) if data["suite"] else None
        elif match := re.fullmatch(r"c([0-9]{1,3})-(good|bad)", key):
            cases = (data["suite"] or {}).get("cases", [])
            i = int(match[1])
            if i >= len(cases):
                return None
            entry = {"image": cases[i][match[2]]["image"]}
        elif re.fullmatch(r"s[0-9]{1,8}", key) and int(key[1:]) < len(data.get("sheets", [])):
            entry = data["sheets"][int(key[1:])]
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
                "revision": 0,
                "id": uid,
                "title": title,
                "kind": kind,
                "started": time.time(),
            }
            self.job_changed.notify_all()
            return uid

    def _finish(self, **result):
        with self.job_changed:
            self.job = {**self.job, **result, "revision": self.job.get("revision", 0) + 1}
            self.job_changed.notify_all()

    def job_status(self, uid, revision):
        # Return as soon as the selection is usable, even for sub-second local imports.
        with self.job_changed:
            job = self.job
            if (job["state"] == "running" and uid == job.get("id")
                    and str(job.get("revision")) == revision):
                self.job_changed.wait_for(lambda: self.job is not job, timeout=0.8)
            return self.job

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
            self._finish(state="error", error=_job_error(exc))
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

    def eda_request(self, payload: dict) -> bool:
        selection = eda_import.validate_request(payload)
        title = {
            "list": "连接嘉立创 EDA",
            "browse": "读取工程目录",
            "lookup": "核对工程链接",
            "import": "获取 EDA 工程快照",
        }[selection["action"]]
        uid = self._reserve("eda", title)
        if not uid:
            return False
        threading.Thread(
            target=self._run_eda, args=(selection, uid), daemon=False
        ).start()
        return True

    def _run_eda(self, selection: dict, uid: str) -> None:
        result = {"state": "error", "error": "未能完成 EDA 请求，请重新连接。"}
        try:
            directory = self._directory("ui-inputs", uid)
            response = self.eda.request(selection, directory)
            if isinstance(response, dict):
                result = response
            else:
                self.download = (uid, response)
                result = {
                    "state": "downloaded",
                    "source": response.summary(),
                    "layouts": list(response.documents["PCB"].values()),
                }
                if not response.documents["PCB"] and not response.documents["SCH_PAGE"]:
                    result["reason"] = "工程包中没有 PCB 或原理图图页，未执行 DRC。"
                else:
                    self._finish(title=response.title)
                    try:
                        result.update(
                            self._index(response.archive, directory, response)
                        )
                    except HardwareCIError as exc:
                        result["reason"] = f"已取回工程包，未执行 DRC。{str(exc)[:250]}"
                    except OSError:
                        result["reason"] = (
                            "本机展开工程包失败，请检查磁盘空间和目录权限。未执行 DRC。"
                        )
                    except INPUT_ERRORS:
                        result["reason"] = (
                            "工程包的文档目录不完整或格式不受支持，未执行 DRC。"
                        )
        except HardwareCIError as exc:
            result = {"state": "error", "error": str(exc)[:350]}
        except OSError:
            result = {
                "state": "error",
                "error": "本机文件读写失败，请检查空间和目录权限。",
            }
        except INPUT_ERRORS:
            result = {"state": "error", "error": "EDA 工程信息不完整或格式不支持。"}
        finally:
            self._finish(**result)

    def _index(
        self, source: Path, directory: Path, snapshot: eda_import.Snapshot | None = None
    ) -> dict:
        if source.suffix.lower() == ".epro2":
            self._finish(phase="在本机展开工程包，核对原理图和 PCB")
        project, boards = inputs.inspect(source, directory, self.executable, allow_schematic=True)
        if snapshot:
            snapshot.check_index(project)
            if inputs.input_hash(source) != snapshot.sha256:
                raise HardwareCIError("导入时工程包发生变化。")
        return self._register(source, project, boards, snapshot)

    def _register(self, source, project, boards, snapshot=None):
        choices = _choices(project, boards, snapshot)
        ids = []
        recent = {
            "title": snapshot.title if snapshot else project.stem,
            "stamp": snapshot.stamp
            if snapshot
            else datetime.now().isoformat(timespec="seconds"),
            "options": ids,
        }
        if not snapshot:
            recent["file"] = source.name
            if project.suffix.lower() == ".eprj3":
                profile = json.loads(project.read_text("utf-8-sig"))["profile"]
                recent["pages"] = len(profile.get("sheets", {}))
                recent["pcbs"] = len(profile["pcbs"])
        with self.lock:
            for choice in choices:
                existing = next(
                    (
                        i
                        for i, t in enumerate(self.targets)
                        if (t.kind, t.sha, t.uuid, t.source)
                        == (choice.kind, choice.sha, choice.uuid, choice.source)
                    ),
                    None,
                )
                if existing is None:
                    ids.append(len(self.targets))
                    self.targets.append(choice)
                else:
                    ids.append(existing)
                    self.targets[existing] = choice
            self.recent = recent
        return {
            "state": "ready",
            "options": ids,
            "choices": self.choices(),
            "recent": recent,
        }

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
                result = self._index(source, directory)
            elif target.kind == "schematic":
                result = self._schematic(target, uid)
            elif target.kind == "examples":
                out = self._directory("ui", uid)
                examples.run_examples(out, root=self.root, executable=self.executable, quiet=True)
                data = self._catalog()
                if not data["suite"] or not data["suite"]["path"].endswith(uid):
                    raise HardwareCIError("新回归记录不完整，未替换历史结果。")
                self._publish(data)
                result = {"state": "done", "suite": True}
            else:
                result = self._audits(target, uid)
        except INPUT_ERRORS as exc:
            print(f"Job {uid}: {exc}", file=sys.stderr, flush=True)
            result = {"state": "error", "error": _job_error(exc)}
        finally:
            self._finish(**result)

    def _schematic(self, target: Target, uid: str) -> dict:
        source = target.project
        if (not source or inputs.schematic_id(source) != target.uuid or pcb.design_hash(source) != target.sha
                or target.source and inputs.input_hash(target.source.archive) != target.source.sha256):
            raise HardwareCIError("工程已变化，请重新导入。")
        out = self._directory("ui", uid)
        out.mkdir(parents=True, exist_ok=False)
        pages = list(json.loads(source.read_text("utf-8-sig"))["profile"]["sheets"])
        preview = out / "sheet.png" if len(pages) == 1 else None
        self._finish(phase=f"读取 {len(pages)} 页原理图、网表与原生 DRC")
        adapter = EasyEDAAdapter(self.executable, timeout=300000)
        mode = adapter._json(["mode", "query"])["value"]["mode"]
        if mode not in {"ONLINE", "HALF_OFFLINE"}:
            raise HardwareCIError("当前 EDA 模式不支持检查。")
        snap = adapter.extract(source, preview=preview)
        if snap["source"]["project_sha256"] != target.sha or pcb.design_hash(source) != target.sha:
            raise HardwareCIError("原理图提取期间工程发生变化。")
        snap["source"]["project_path"] = source.name
        snap["evidence"].update(client_mode=mode, source_scope="LOCAL_ISOLATED_COPY")
        snap["evidence"]["cli"]["commands"].insert(0, "mode query")
        write_json(out / "snapshot.json", snap)
        write_json(out / "schematic.json", {
            "title": target.title, "project_sha256": target.sha, "schematic_uuid": target.uuid,
            "pages": pages, "snapshot_sha256": digest(snap),
            "preview_sha256": hashlib.sha256(preview.read_bytes()).hexdigest() if preview else None,
        })
        self._finish(phase="核验原理图快照与会话记录")
        data = self._catalog()
        key = f"sch:{target.sha}:{target.uuid}"
        if not any(s["id"] == key and uid in s["path"] for s in data["sheets"]):
            raise HardwareCIError("原理图记录未通过完整性核验。")
        self._publish(data)
        return {"state": "done", "sheet": key}

    def _audits(self, target: Target, uid: str) -> dict:
        out = self._directory("ui", uid)
        adapter = EasyEDAAdapter(self.executable, timeout=300000)
        source = target.project
        if target.kind == "reference":
            source = pcb_references.prepare(adapter, "h618", out)
            out = out / "audit"
        if not source or pcb.design_hash(source) != target.sha:
            raise HardwareCIError("工程已变化，请重新选择工程。")
        if (
            target.source
            and inputs.input_hash(target.source.archive) != target.source.sha256
        ):
            raise HardwareCIError("EDA 快照已变化，请重新导入。")
        results, failures = [], []
        items = target.members or (target,)
        for n, item in enumerate(items):
            self._finish(
                title=item.title,
                step=n + 1,
                total=len(items),
                phase="核验工程指纹并准备隔离副本",
            )
            dest = out / f"pcb-{n + 1}" if target.members else out
            try:
                if pcb.design_hash(source) != item.sha:
                    raise HardwareCIError("工程在检查期间发生变化")
                report = pcb.audit(
                    adapter, source, dest, item.uuid, view=True,
                    progress=lambda phase: self._finish(phase=phase),
                )[0]
                key = report["project_sha256"] + ":" + report["pcb"]["uuid"]
                origin = {"id": key, "title": item.title}
                if item.source:
                    origin["eda"] = item.source.summary()
                write_json(dest / "input.json", origin)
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
                failures.append({"title": item.title, "reason": _job_error(exc)})
        if not results:
            raise HardwareCIError(
                "；".join(f["title"] + "：" + f["reason"] for f in failures)
            )
        self._finish(phase="核验报告与原始记录")
        data = self._catalog()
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


    def repair(self, body):
        uid = self._reserve("repair", "复核计划，修复隔离副本并重开验证")
        if not uid:
            return None
        try:
            execute = self.lab.approved_repair(body)
        except INPUT_ERRORS:
            self._finish(state="error", error="修复未获批准或凭据已失效。")
            raise

        def run():
            result = {"state": "error", "error": "REPAIR_FAILED · 预条件不满足或未能完成复验。"}
            try:
                result = {"state": "repaired", "repair": execute(EasyEDAAdapter(self.executable, timeout=300000))}
            except INPUT_ERRORS:
                pass
            finally:
                self._finish(**result)

        threading.Thread(target=run, daemon=False).start()
        return {"id": uid, "state": "running", "kind": "repair"}


class ReviewServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR would allow sharing a live port with another process.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, app: Workshop, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.endpoint = self.inbox = None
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
            return self._send(200, self.server.app.page(mcp=self.server.inbox is not None), "text/html")
        if self.path == bridge.ROUTE:
            # Only the stdio transport probes and posts on one loopback connection.
            ep = self.server.endpoint
            if (not ep or "Origin" in self.headers or "Sec-Fetch-Site" in self.headers
                    or "Content-Length" in self.headers or "Transfer-Encoding" in self.headers):
                return self._send(403)
            self.protocol_version = "HTTP/1.1"
            self.close_connection = False
            self.connection.settimeout(5)
            return self._send(200, ep.instance.encode(), "text/plain")
        if self.headers.get("X-HardwareCI") != self.server.app.token:
            return self._send(403)
        if self.path == "/api/job":
            job = self.server.app.job_status(
                self.headers.get("X-HardwareCI-Job"), self.headers.get("X-HardwareCI-Revision")
            )
            # A new tab polling for audits does not need another tab's private project list.
            if (
                job.get("kind") in {"eda", "repair"}
                and self.headers.get("X-HardwareCI-Job") != job["id"]
            ):
                job = {"state": "idle", "busy": job["state"] == "running"}
            return self._send(200, json.dumps(job).encode())
        match = re.fullmatch(r"/api/layout/([0-9]{1,8})/([a-f0-9]{64})", self.path)
        if match:
            try:
                target = self.server.app.targets[int(match[1])]
                if target.kind == "pcb" and target.sha == match[2] and target.project:
                    sketch = inputs.layout_preview(target.project, target.uuid, target.sha)
                    if sketch:
                        return self._send(200, json.dumps(sketch, separators=(",", ":")).encode())
            except INPUT_ERRORS:
                pass  # Unsupported display geometry never blocks the complete native audit.
            return self._send(204)
        download = self.server.app.download
        if download and self.path == f"/api/eda/archive/{download[0]}":
            snap = download[1]
            try:
                if inputs.input_hash(snap.archive) != snap.sha256:
                    return self._send(409)
                size = snap.archive.stat().st_size
                archive = snap.archive.open("rb")
            except INPUT_ERRORS:
                return self._send(409)
            with archive:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header(
                    "Content-Disposition", 'attachment; filename="HardwareCI.epro2"'
                )
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.end_headers()
                shutil.copyfileobj(archive, self.wfile)
            return
        match = re.fullmatch(
            r"/api/data/([a-f0-9]{24})/(suite|s?[0-9]{1,8}|c[0-9]{1,3}-(?:good|bad))",
            self.path,
        )
        if match:
            body = self.server.app.detail(*match.groups())
            if body:
                return self._send(200, body)
        self._send(404)

    def do_POST(self):
        app = self.server.app
        if self.path == bridge.ROUTE:
            self.close_connection = True
            ep = self.server.endpoint
            key = self.headers.get("X-HardwareCI-Bridge", "")
            caller = self.headers.get("X-HardwareCI-Caller", "")
            if (not ep or not self._local() or "Origin" in self.headers or "Sec-Fetch-Site" in self.headers
                    or self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1
                    or not re.fullmatch("[a-f0-9]{48}", caller) or not re.fullmatch("[a-f0-9]{64}", key)
                    or not secrets.compare_digest(key, ep.key)):
                return self._send(403)
            return self._review_request(caller)
        if (
            not self._local()
            or self.path not in {"/api/job", "/api/project", "/api/eda", "/api/design", bridge.BROWSER_ROUTE}
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
            or self.headers.get("X-HardwareCI") != app.token
        ):
            return self._send(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            self.connection.settimeout(90)
            if self.path in {"/api/design", bridge.BROWSER_ROUTE}:
                return self._review_request()
            if self.path == "/api/project":
                if not 0 < size <= inputs.MAX_INPUT + inputs.MAX_MANIFEST:
                    return self._send(413)
                if self.headers.get("Content-Type") != "application/octet-stream":
                    return self._send(400)
                if not app.add(self.rfile, size):
                    return self._send(409)
                return self._send(202, json.dumps(app.job).encode())
            if (
                not 0 < size <= (2048 if self.path == "/api/eda" else 128)
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self._send(400)
            payload = json.loads(self.rfile.read(size))
            if self.path == "/api/eda":
                if not app.eda_request(payload):
                    return self._send(409)
                return self._send(202, json.dumps(app.job).encode())
            if (
                not isinstance(payload, dict)
                or set(payload) != {"target"}
                or type(payload["target"]) is not int
                or not 0 <= payload["target"] < len(app.targets)
            ):
                return self._send(400)
        except (ValueError, TypeError, RecursionError):
            return self._send(400)
        if not app.start(payload["target"]):
            return self._send(409)
        self._send(202, json.dumps(app.job).encode())

    def _review_request(self, caller=None):
        try:
            size = int(self.headers["Content-Length"])
        except (ValueError, TypeError):
            return self._send(400)
        if self.headers.get("Content-Type") != "application/json" or not 0 < size <= bridge.MAX_BODY:
            return self._send(400)
        app = self.server.app

        def unique(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("duplicate key")
            return dict(pairs)

        try:
            body = json.loads(self.rfile.read(size), object_pairs_hook=unique)
            if not isinstance(body, dict):
                return self._send(400)
            if self.path in {bridge.BROWSER_ROUTE, bridge.ROUTE}:
                inbox = self.server.inbox
                if inbox is None:
                    return self._send(404)
                result = inbox.agent(caller, body) if caller else inbox.browser(body)
            elif body.get("action") == "repair":
                result = app.repair(body)
                if not result:
                    return self._send(409)
                return self._send(202, json.dumps(result).encode())
            else:
                result = app.lab.request(body)
            encoded = json.dumps(result, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()
        except HardwareCIError as exc:
            error = str(exc)[:320]
            if str(app.root.resolve()) in error or str(app.runs) in error or isinstance(exc, CliError):
                error = "本机证据或模型服务不可用，未执行规则。"
            return self._send(422, json.dumps({"error": error}).encode())
        except INPUT_ERRORS:
            return self._send(400, json.dumps({"error": "数据格式或证据无效，操作未完成。"}).encode())
        self._send(200, encoded)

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
    with ReviewServer(app, args.port) as server, (
        nullcontext() if getattr(args, "no_mcp", False) else bridge.advertise(server)
    ):
        url = "http://" + server.host + "/"
        print("HardwareCI: " + url, flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
