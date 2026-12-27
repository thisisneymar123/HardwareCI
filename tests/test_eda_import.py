"""Protocol contracts, not hardware results. Only the final opt-in case touches EDA."""

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import threading
from http.client import HTTPConnection
from pathlib import Path
from zipfile import ZipFile

import pytest

from hardwareci import eda_import as eda
from hardwareci import inputs, ui
from hardwareci.errors import CliError, HardwareCIError

UID = "a" * 32
LINK = "https://pro.lceda.cn/editor#id=" + UID
CURRENT = "b" * 32
TITLE = "多板样例"
ITEM = {"id": UID, "title": TITLE, "team": "team", "folder": ""}
WINDOW = {
    "sessionId": "user-session",
    "renderId": 1,
    "origin": "user",
    "headless": False,
    "status": "alive",
    "title": "editor",
}


def package(title=TITLE, extra=0):
    content = io.BytesIO()
    with ZipFile(content, "w") as z:
        z.writestr("project2.json", json.dumps({"title": title}))
        z.writestr(
            "project.epru",
            (
                '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb-1"}|\n'
                '{"type":"META"}||{"title":"A"}|\n'
                '{"type":"LINE","id":"a"}||{"startY":12,"endY":15}|\n'
                '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb-2"}|\n'
                '{"type":"META"}||{"title":"B"}|\n'
                '{"type":"LINE","id":"b"}||{"startY":9,"endY":18}|\n'
                '{"type":"DOCHEAD"}||{"docType":"SCH","uuid":"schematic"}|\n'
                '{"type":"META"}||{"title":"SCH"}|\n'
                '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"sheet-1"}|\n'
                '{"type":"META"}||{"title":"Sheet","schematic":"schematic"}'
            ),
        )
        if extra:
            z.writestr("IMAGE/payload.bin", bytes(extra))
    return content.getvalue()


class Protocol:
    """Restrict the simulated CLI to session reads and the packaged operation."""

    timeout = 120000

    def __init__(self):
        self.mode = "HALF_OFFLINE"
        self.windows = [
            WINDOW.copy(),
            {**WINDOW, "origin": "cli", "headless": True, "sessionId": "ignored"},
        ]
        self.scope = {"account": "0" * 64, "current": CURRENT}
        self.invokes = []
        self.directory = {
            "team": "team",
            "teams": [{"id": "team", "name": "Team"}],
            "folders": [{"id": "folder", "name": "Projects"}],
            "rows": [ITEM, {**ITEM, "id": CURRENT, "title": "Active"}],
        }
        self.content = package()
        self.overrides = {}
        self.change_window = False

    def probe(self):
        return {"status": "VERIFIED", "version": "contract"}

    def _json(self, args, timeout=None):
        if args == ["mode", "query"]:
            return {"value": {"mode": self.mode}}
        if args == ["session", "list"]:
            return {"value": [w.copy() for w in self.windows]}
        assert args[:5] == [
            "invoke",
            "--session",
            "user-session",
            "--code-file",
            str(eda.SCRIPT.resolve()),
        ]
        assert args[5] == "--args" and args[7:] == ["--timeout", "120000"]
        opts = json.loads(args[6])
        self.invokes.append(opts)
        if self.change_window:
            self.windows[0]["renderId"] += 1
        if "project" in opts:
            assert opts["project"] == ITEM
            reply = {
                "project": ITEM,
                "size": len(self.content),
                "method": "getProjectFileByProjectUuid",
                "sha256": hashlib.sha256(self.content).hexdigest(),
            }
            if len(self.content) > opts["inline"]:
                path = Path(opts["output"])
                assert not path.exists()
                path.write_bytes(self.content)
            else:
                reply["data"] = base64.b64encode(self.content).decode()
        elif "lookup" in opts:
            assert opts["lookup"] == UID
            reply = {"rows": [ITEM], "matched": True}
        else:
            reply = self.directory
        return {"value": {"scope": self.scope.copy(), **reply, **self.overrides}}


@pytest.fixture
def protocol(monkeypatch):
    client = Protocol()
    monkeypatch.setattr(eda, "EasyEDAAdapter", lambda *a, **kw: client)
    return client


@pytest.mark.parametrize(
    "link",
    [
        UID.upper(),
        LINK,
        "https://pro.easyeda.com/editor/?id=" + UID,
        "https://pro.lceda.cn/editor?workspace=one#id=" + UID + "&tab=pcb",
    ],
)
def test_only_id_is_kept(link):
    assert eda.project_id(link) == UID


@pytest.mark.parametrize(
    "link",
    [
        "",
        "http://pro.lceda.cn/editor#id=" + UID,
        "https://other.invalid/editor#id=" + UID,
        "https://pro.lceda.cn@invalid.local/editor#id=" + UID,
        "file:///project.epro2",
        "https://pro.lceda.cn/redirect#id=" + UID,
        LINK + "&id=" + CURRENT,
        LINK.replace("#", "?id=" + CURRENT + "#"),
        LINK + "z",
        UID * 2,
        "x\n" + UID,
    ],
)
def test_no_arbitrary_url_or_ambiguous_id(link):
    with pytest.raises(ValueError):
        eda.project_id(link)


def select(browser, folder):
    listing = browser.request({"action": "list"}, folder)
    assert [r["active"] for r in listing["rows"]] == [False, True]
    assert UID not in json.dumps(listing) and "user-session" not in json.dumps(listing)
    assert not folder.exists()
    return {"action": "import", "entry": listing["rows"][0]["entry"]}


@pytest.mark.parametrize("large", [False, True])
def test_lookup_confirm_download_and_archive_identity(protocol, tmp_path, large):
    browser = eda.ProjectBrowser()
    folder = tmp_path / "in"
    if large:
        protocol.content = package(extra=eda.INLINE + 1)
    listing = browser.request({"action": "list"}, folder)
    preview = browser.request(
        {"action": "lookup", "entry": listing["lookup"], "link": LINK}, folder
    )
    assert preview["matched"] and not folder.exists()
    assert "https" not in json.dumps(protocol.invokes)
    selection = {"action": "import", "entry": preview["rows"][0]["entry"]}
    snap = browser.request(selection, folder)
    assert snap.archive.read_bytes() == protocol.content
    assert snap.archive.parent == folder / "source"
    assert snap.documents["PCB"] == {"pcb-1": "A", "pcb-2": "B"}
    assert snap.summary()["pcbs"] == 2 and snap.summary()["pages"] == 1
    evidence = json.loads((folder / "source-evidence.json").read_text("utf8"))
    assert evidence["session_lifecycle"] == "USER_SESSION_PRESERVED"
    assert (
        evidence["cli"]["session_id"] == "user-session"
        and "session_close" not in evidence
    )
    assert evidence["archive_sha256"] == inputs.input_hash(snap.archive)
    assert "account" not in evidence and "data" not in evidence
    with pytest.raises(HardwareCIError, match="变化"):
        browser.request(selection, tmp_path / "retry")
    assert len(protocol.invokes) == 3
    index = tmp_path / "mock.eprj3"
    profile = {
        "pcbs": {"pcb-1": {}, "pcb-2": {}},
        "schematics": {"schematic": {}},
        "sheets": {"sheet-1": {}},
    }
    index.write_text(json.dumps({"profile": profile}), encoding="utf8")
    snap.check_index(index)
    profile["sheets"] = {}
    index.write_text(json.dumps({"profile": profile}), encoding="utf8")
    with pytest.raises(HardwareCIError, match="目录"):
        snap.check_index(index)


def test_explicit_window_and_folder_scope(protocol, tmp_path):
    protocol.windows.append({**WINDOW, "sessionId": "other", "renderId": 9})
    b = eda.ProjectBrowser()
    page = b.request({"action": "list"}, tmp_path)
    assert len(page["windows"]) == 2 and not protocol.invokes
    choice = page["windows"][0]["entry"]
    with pytest.raises(HardwareCIError):
        b.request({"action": "import", "entry": choice}, tmp_path)
    listing = b.request({"action": "browse", "entry": choice}, tmp_path)
    protocol.directory["rows"].append({**ITEM, "id": "d" * 32, "folder": "folder"})
    result = b.request(
        {"action": "browse", "entry": listing["folders"][0]["entry"]}, tmp_path
    )
    assert (
        result["partial"]
        and len(result["rows"]) == 1
        and result["rows"][0]["short"] == "d" * 8
    )
    assert (
        protocol.invokes[-1]["team"] == "team"
        and protocol.invokes[-1]["folder"] == "folder"
    )
    with pytest.raises(HardwareCIError):
        b.request({"action": "import", "entry": listing["rows"][0]["entry"]}, tmp_path)


@pytest.mark.parametrize(
    "change", ["window", "render", "project", "account", "after", "expired"]
)
def test_no_fallback_to_another_window_or_project(protocol, tmp_path, change):
    b = eda.ProjectBrowser()
    dest = tmp_path / "in"
    selection = select(b, dest)
    if change == "window":
        protocol.windows[0]["origin"] = "cli"
    elif change == "render":
        protocol.windows[0]["renderId"] += 1
    elif change == "project":
        protocol.scope["current"] = UID
    elif change == "account":
        protocol.scope["account"] = "1" * 64
    elif change == "after":
        protocol.change_window = True
    else:
        selection["entry"] = "0" * 32
    with pytest.raises(HardwareCIError):
        b.request(selection, dest)
    assert not list(tmp_path.rglob("*.epro2"))


@pytest.mark.parametrize(
    "bad",
    [
        {"sha256": "0" * 64},
        {"size": True},
        {"size": 9999},
        {"data": "!"},
        {"error": "download"},
        {"error": "write"},
        {"project": {**ITEM, "title": "wrong"}},
        {"method": "getProjectFile"},
    ],
)
def test_bad_result_is_never_registered(protocol, tmp_path, bad):
    b = eda.ProjectBrowser()
    dest = tmp_path / "in"
    selection = select(b, dest)
    protocol.overrides = bad
    with pytest.raises(HardwareCIError):
        b.request(selection, dest)
    assert (
        not list(dest.rglob("*.epro2")) and not (dest / "source-evidence.json").exists()
    )


@pytest.mark.parametrize("defect", ["title", "crc", "invalid"])
def test_corrupt_or_wrong_archive_rejected_even_with_matching_digest(
    protocol, tmp_path, defect
):
    b = eda.ProjectBrowser()
    dest = tmp_path / "in"
    selection = select(b, dest)
    protocol.content = {
        "title": package("Other"),
        "crc": package().replace(b"pcb-1", b"pcb-X"),
        "invalid": b"not-a-package",
    }[defect]
    with pytest.raises(HardwareCIError):
        b.request(selection, dest)
    assert not list(dest.rglob("*.epro2"))


def test_connection_failures_do_not_disclose_cli_arguments(protocol, tmp_path):
    b = eda.ProjectBrowser()
    protocol.mode = "OFFLINE"
    with pytest.raises(HardwareCIError, match="联网模式"):
        b.request({"action": "list"}, tmp_path)

    def failed():
        raise CliError("sensitive information")

    protocol.probe = failed
    with pytest.raises(HardwareCIError) as err:
        b.request({"action": "list"}, tmp_path)
    assert "sensitive" not in str(err.value)


@pytest.mark.parametrize("mode", ["ONLINE", "HALF_OFFLINE"])
def test_snapshot_and_upload_have_the_same_isolated_design_without_native_import(
    protocol, tmp_path, monkeypatch, mode
):
    protocol.mode = mode
    app = ui.Workshop(tmp_path, [], [], root=tmp_path)
    monkeypatch.setattr(
        inputs, "EasyEDAAdapter", lambda *a, **kw: pytest.fail("indexing opened EDA")
    )
    monkeypatch.setattr(
        ui.pcb, "audit", lambda *a, **kw: pytest.fail("unrequested DRC")
    )
    app._run_eda({"action": "list"}, "first")
    entry = app.job["rows"][0]["entry"]
    app._run_eda({"action": "import", "entry": entry}, "second")
    assert app.job["state"] == "ready" and len(protocol.invokes) == 2
    direct = [app.targets[i] for i in app.job["options"]]
    assert [t.kind for t in direct] == ["pcb", "pcb", "batch"]
    assert all(t.source.mode == mode for t in direct)
    assert app.download[1].archive.read_bytes() == protocol.content
    assert UID.encode() not in app.page() and b"user-session" not in app.page()
    packet = (
        json.dumps([["HardwareCI.epro2", len(protocol.content)]]).encode()
        + b"\n"
        + protocol.content
    )
    folder = tmp_path / "upload"
    archive = inputs.receive(io.BytesIO(packet), len(packet), folder / "source")
    app._run(ui.Target("index", archive.name, archive), "third", folder)
    assert app.job["state"] == "ready" and app.recent["pages"] == 1
    local = [app.targets[i] for i in app.job["options"]]
    assert all(t.source is None for t in local)
    assert local[0].project != direct[0].project
    assert [(t.sha, t.uuid) for t in local] == [(t.sha, t.uuid) for t in direct]
    assert archive.read_bytes() == protocol.content


def test_unreadable_design_keeps_download_but_never_offers_a_check(protocol, tmp_path):
    protocol.mode = "ONLINE"
    app = ui.Workshop(tmp_path, [], [], root=tmp_path)
    initial = app.choices()
    # A valid package with a PCB catalog but a missing schematic parent.
    with ZipFile(io.BytesIO(protocol.content)) as z:
        raw = z.read("project.epru")
    content = io.BytesIO()
    with ZipFile(content, "w") as z:
        z.writestr("project2.json", json.dumps({"title": TITLE}))
        z.writestr(
            "project.epru",
            raw.replace(b'"schematic":"schematic"', b'"schematic":"gone"'),
        )
    protocol.content = content.getvalue()
    app._run_eda({"action": "list"}, "first")
    entry = app.job["rows"][0]["entry"]
    app._run_eda({"action": "import", "entry": entry}, "second")
    assert app.job["state"] == "downloaded" and "所属原理图" in app.job["reason"]
    assert app.job["layouts"] == ["A", "B"] and app.choices() == initial
    assert app.download[1].archive.is_file() and app.recent is None
    assert TITLE.encode() not in app.page()


def test_local_package_stays_ready_if_native_client_is_unavailable(
    tmp_path, monkeypatch
):
    def disconnected(*args, **kwargs):
        raise CliError("not connected: private invocation arguments")

    monkeypatch.setattr(inputs, "EasyEDAAdapter", disconnected)
    monkeypatch.setattr(ui, "EasyEDAAdapter", disconnected)
    archive = tmp_path / "in" / "board.epro2"
    archive.parent.mkdir()
    archive.write_bytes(package())
    app = ui.Workshop(tmp_path / "runs", [], [archive], root=tmp_path)
    app._run(app.targets[0], "read")
    assert app.job["state"] == "ready"
    target = app.targets[app.job["options"][0]]
    app._run(target, "check")
    assert app.job["state"] == "error" and "桌面客户端" in app.job["error"]
    assert "private" not in app.job["error"]
    assert app.recent["file"] == archive.name and target.project.is_file()


def test_loopback_only_allows_explicit_selections(protocol, tmp_path):
    protocol.mode = "ONLINE"
    app = ui.Workshop(tmp_path, [], [], root=tmp_path)
    with ui.ReviewServer(app, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:

            def call(path, payload=None, **headers):
                client = HTTPConnection(server.host, timeout=3)
                client.request(
                    "GET" if payload is None else "POST",
                    path,
                    None if payload is None else json.dumps(payload),
                    {
                        "Content-Type": "application/json",
                        "Origin": "http://" + server.host,
                        "X-HardwareCI": app.token,
                        **headers,
                    },
                )
                response = client.getresponse()
                content = response.read()
                client.close()
                return response.status, content

            def job(payload):
                status, response = call("/api/eda", payload)
                assert status == 202
                uid = json.loads(response)["id"]
                for _ in range(100):
                    _, raw = call("/api/job", **{"X-HardwareCI-Job": uid})
                    current = json.loads(raw)
                    if current["state"] != "running":
                        return current
                    threading.Event().wait(0.01)
                pytest.fail("request did not finish")

            assert (
                call("/api/eda", {"action": "list"}, Origin="https://invalid.local")[0]
                == 403
            )
            assert (
                call("/api/eda", {"action": "list"}, **{"X-HardwareCI": "x"})[0] == 403
            )
            for body in (
                [],
                {"action": "raw"},
                {"action": "list", "session": "x"},
                {"action": "import", "entry": UID, "path": "x"},
                {"action": "lookup", "entry": UID, "link": "/foo"},
                {"action": "browse", "entry": False},
                {"action": "list", "code": "x" * 2048},
            ):
                assert call("/api/eda", body)[0] == 400
            assert not protocol.invokes
            assert app._reserve("test", "test")
            assert call("/api/eda", {"action": "list"})[0] == 409
            app._finish(state="idle")
            listing = job({"action": "list"})
            assert listing["state"] == "sources" and "rows" not in json.loads(
                call("/api/job")[1]
            )
            result = job({"action": "import", "entry": listing["rows"][0]["entry"]})
            archive = "/api/eda/archive/" + result["id"]
            assert call(archive, **{"X-HardwareCI": "bad"})[0] == 403
            assert call(archive + "/extra")[0] == 404
            assert call(archive) == (200, protocol.content)
            app.download[1].archive.write_bytes(package("Other"))
            assert call(archive)[0] == 409
        finally:
            server.shutdown()
            thread.join(timeout=3)


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
def test_editor_read_boundary_contract():
    subprocess.run(
        ["node", str(Path(__file__).with_name("eda_import_contract.cjs"))],
        check=True,
        timeout=15,
    )


@pytest.mark.skipif(not os.getenv("HARDWARECI_UI_RUNS"), reason="optional browser test")
def test_browser_online_import_and_reload_from_disk(protocol, tmp_path):
    """An ONLINE protocol fixture exercises selection and staging, never a native DRC."""
    playwright = pytest.importorskip("playwright.sync_api")
    protocol.mode = "ONLINE"
    protocol.directory["rows"].append(
        {**ITEM, "id": "c" * 32, "title": "<aside>" + "x" * 100}
    )
    app = ui.Workshop(tmp_path, [], [], root=tmp_path)
    errors = []
    with ui.ReviewServer(app, 0) as server, playwright.sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(
                channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True
            )
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto("http://" + server.host + "/#import")
            assert app.job["state"] == "idle" and not protocol.invokes
            page.locator("#dialog [data-action=eda]").click()
            page.locator("#edaSearch").wait_for()
            assert not page.locator(".eda-row aside").count()
            assert page.locator("#edaImport").is_disabled()
            for width, height in [(320, 668), (844, 390), (1440, 900)]:
                page.set_viewport_size({"width": width, "height": height})
                assert page.locator(".modal-body, .eda-list").evaluate_all(
                    "nodes => nodes.every(n => n.clientWidth >= n.scrollWidth - 1)"
                )
            page.locator(".eda-row").first.click()
            assert page.locator("#edaImport").is_enabled()
            page.fill("#edaSearch", "no-match")
            assert (
                page.locator("#edaImport").is_disabled()
                and page.locator("#edaEmpty").is_visible()
            )
            page.fill("#edaSearch", LINK)
            page.locator("#edaSearch").press("Enter")
            page.locator("#edaImport:enabled").wait_for()
            assert page.locator(".eda-row").count() == 1
            assert "project" not in protocol.invokes[-1]
            assert page.locator("#edaImport").inner_text().strip() == "导入工程"
            page.locator("#edaImport").click()
            page.locator("#start:enabled").wait_for()
            assert "1 页原理图 · 2 个 PCB 文档" in page.locator("#scope").inner_text()
            assert page.locator("#target option").count() == 3
            with page.expect_download() as download:
                page.locator("[data-action=eda-save]").click()
            assert download.value.path().read_bytes() == protocol.content
            page.locator("#dialog .modal-actions [data-action=close]").click()
            page.locator("#projectFile").set_input_files(
                {
                    "name": "HardwareCI.epro2",
                    "mimeType": "application/octet-stream",
                    "buffer": download.value.path().read_bytes(),
                }
            )
            page.locator("#start:enabled").wait_for()
            assert "已导入 · HardwareCI.epro2" in page.locator("#scope").inner_text()
            assert not page.locator("[data-action=eda-save]").count()
            page.reload()
            page.locator("[data-action=eda-resume]").click()
            page.locator("#start:enabled").wait_for()
            assert page.locator("#target option").count() == 3
            assert "已导入 · HardwareCI.epro2" in page.locator("#scope").inner_text()
            assert not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)


@pytest.mark.skipif(
    not os.getenv("HARDWARECI_EDA_LINK"), reason="explicit saved test project only"
)
def test_native_user_selected_project_snapshot(tmp_path):
    link = os.environ["HARDWARECI_EDA_LINK"]
    uid = eda.project_id(link)
    browser = eda.ProjectBrowser()
    dest = tmp_path / "native"
    listing = browser.request({"action": "list"}, dest)
    assert "windows" not in listing, (
        "This opt-in test requires one logged-in editor window"
    )
    preview = browser.request(
        {"action": "lookup", "entry": listing["lookup"], "link": link}, dest
    )
    assert preview["rows"][0]["short"] == uid[:8]
    snapshot = browser.request(
        {"action": "import", "entry": preview["rows"][0]["entry"]}, dest
    )
    proof = json.loads((dest / "source-evidence.json").read_text("utf8"))
    assert (
        proof["project"]["id"] == uid
        and proof["session_lifecycle"] == "USER_SESSION_PRESERVED"
    )
    assert inputs.input_hash(snapshot.archive) == snapshot.sha256
    assert snapshot.mode in {"ONLINE", "HALF_OFFLINE"}
    project, boards = inputs.inspect(snapshot.archive, dest, None)
    snapshot.check_index(project)
    assert boards and {b["uuid"] for b in boards} <= snapshot.documents["PCB"].keys()
    receipt = json.loads((dest / "import.json").read_text("utf8"))
    assert receipt["operation"] == "EPRU_TO_EPRJ3"
    assert receipt["archive_sha256"] == snapshot.sha256
    assert receipt["project_sha256"] == inputs.input_hash(project)
