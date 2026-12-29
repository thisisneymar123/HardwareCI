"""The portable entrypoint must coexist with other programs and user settings."""

import json
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

from hardwareci import desktop, ui
from hardwareci.adapters import easyeda
from hardwareci.agent import bridge
from hardwareci.errors import HardwareCIError

ROOT = Path(__file__).resolve().parents[1]


def test_portable_config_is_moveable_and_local(tmp_path, monkeypatch, capsys):
    home = tmp_path / "another 用户"
    monkeypatch.setenv("LOCALAPPDATA", str(home))
    assert desktop.main(["--portable", "--root", str(ROOT), "--config"]) == 0
    config = json.loads(capsys.readouterr().out)["mcpServers"]["hardwareci"]
    assert config["command"] == sys.executable
    assert config["args"][:6] == ["-I", "-X", "utf8", "-m", "hardwareci", "mcp"]
    runs = home / "HardwareCI" / "runs"
    assert config["args"][6:] == [
        "--root",
        str(ROOT),
        "--runs",
        str(runs),
        "--start-ui",
    ]
    assert not home.exists()
    assert desktop.data_path(ROOT, False) == ROOT / "runs"


def test_duplicate_launch_opens_same_workspace_and_only_loopback(tmp_path, monkeypatch):
    app = ui.Workshop(tmp_path, [], [], root=ROOT)
    opened = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    with desktop.listen(app, 0) as server, bridge.advertise(server) as ep:
        assert server.server_address[0] == "127.0.0.1"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            desktop.start(ROOT, tmp_path, 8765, True)
            assert opened == [ep.url]
            assert len(list((tmp_path / ".mcp").glob("*.json"))) == 1
        finally:
            server.shutdown()
            thread.join(3)


@pytest.mark.parametrize("exclusive", [False, True] if os.name == "nt" else [False])
def test_an_occupied_port_is_not_a_workbench(exclusive):
    with socket.socket() as busy:
        if exclusive:
            busy.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        with desktop.listen(None, port) as free:
            assert free.server_address[0] == "127.0.0.1"
            assert free.server_port != port


def test_explicit_eda_path_cannot_fall_back_to_another_app(tmp_path, monkeypatch):
    exe = tmp_path / "EDA 专业版" / "lceda-pro.exe"
    exe.parent.mkdir()
    exe.touch()
    monkeypatch.setenv("HARDWARECI_EDA_CLI", str(exe))
    assert easyeda._find_executable() == str(exe.resolve())
    assert easyeda._find_executable(str(tmp_path / "not-installed.exe")) is None


def test_registration_never_silently_replaces_other_clients(tmp_path, monkeypatch):
    config = desktop.mcp_config(ROOT, tmp_path)
    installed = []
    writes = []

    def invoke(cli, command, *args):
        assert cli == "codex.exe"
        if command == "list":
            return json.dumps(installed)
        assert command == "add" and args == (
            "hardwareci",
            "--",
            config["command"],
            *config["args"],
        )
        installed.append({"name": "hardwareci", "enabled": True, "transport": config})
        writes.append(args)
        return ""

    monkeypatch.setattr(desktop.codex_cli, "executable", lambda: "codex.exe")
    monkeypatch.setattr(desktop, "_codex", invoke)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    desktop.register(config)
    assert not writes
    monkeypatch.setattr("builtins.input", lambda _: "Y")
    desktop.register(config)
    desktop.register(config)
    with pytest.raises(HardwareCIError, match="避免覆盖"):
        desktop.register(desktop.mcp_config(ROOT, tmp_path / "other"))
    assert len(writes) == 1
    installed[0]["enabled"] = False
    with pytest.raises(HardwareCIError, match="避免覆盖"):
        desktop.register(config)
    assert len(writes) == 1
