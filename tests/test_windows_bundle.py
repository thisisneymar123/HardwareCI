"""Optional Windows release test: never uses the host's EDA, Codex profile or Python PATH."""

import asyncio
import hashlib
import json
import os
import runpy
import socket
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_release_input_is_limited_to_public_examples_and_application():
    builder = runpy.run_path(str(ROOT / "scripts/build_portable.py"))
    payload = dict(builder["application"](ROOT))
    assert "HardwareCI.cmd" in payload and "Connect-Codex.cmd" in payload
    assert "src/hardwareci/web/guide.js" in payload
    assert {
        "src/hardwareci/web/chat.js",
        "src/hardwareci/agent/chat.py",
        "src/hardwareci/agent/codex_cli.py",
    } <= payload.keys()
    assert len([p for p in payload if p.endswith(".eprj3")]) == 20
    assert len([p for p in payload if p.endswith(".png")]) == 20
    assert not any(
        set(p.split("/")) & {"work", "runs", ".env", ".mcp", "__pycache__"}
        for p in payload
    )
    assert not any(p.endswith((".epro2", ".eprj2", ".pyc")) for p in payload)


@pytest.mark.skipif(
    os.name != "nt" or not os.getenv("HARDWARECI_WINDOWS_ZIP"),
    reason="requires a Windows x64 release ZIP",
)
def test_standalone_release(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from playwright.sync_api import sync_playwright

    archive = Path(os.environ["HARDWARECI_WINDOWS_ZIP"])
    checksum = Path(str(archive) + ".sha256").read_text("ascii").split()[0]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == checksum
    folder = tmp_path / "新电脑 test"
    with zipfile.ZipFile(archive) as package:
        assert all(
            p.startswith("HardwareCI/") and ".." not in p for p in package.namelist()
        )
        package.extractall(folder)
    home = folder / "HardwareCI"
    data = tmp_path / "用户 资料"
    env = {
        k: os.environ[k]
        for k in (
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "SYSTEMDRIVE",
            "TEMP",
            "TMP",
            "PATHEXT",
        )
        if k in os.environ
    }
    # Keep the packaged desktop app on the host out of the discovery path.
    cli = tmp_path / "codex.exe"
    env.update(
        PATH=str(Path(env["SYSTEMROOT"]) / "System32"),
        LOCALAPPDATA=str(data),
        USERPROFILE=str(tmp_path),
        HARDWARECI_CODEX_CLI=str(cli),
    )

    def command(flag):
        return subprocess.run(
            [home / "HardwareCI.cmd", flag],
            cwd=tmp_path,
            env=env,
            check=True,
            capture_output=True,
            timeout=35,
            input=b"",
        ).stdout.decode("utf-8")

    status = command("--check")
    assert "10 组" in status and "未找到 Codex CLI" in status
    cli.touch()  # Discovery and local preview only. No executable or login is required.
    assert "已找到 Codex CLI" in command("--check")
    config = json.loads(command("--config"))["mcpServers"]["hardwareci"]
    assert Path(config["command"]) == home / "runtime/python.exe"
    assert str(data / "HardwareCI/runs") in config["args"]

    async def mcp_probe(url):
        params = StdioServerParameters(**config, cwd=tmp_path, env=env)
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert len((await session.list_tools()).tools) == 5
            result = await session.call_tool("hardwareci_status", {})
            status = result.structuredContent or json.loads(result.content[0].text)
            assert status["state"] == "connected" and status["workbench_url"] == url
            assert len(status["public_cases"]) == 10 and not status["requests"]

    with socket.socket() as busy:
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        args = [
            config["command"],
            "-I",
            "-B",
            "-X",
            "utf8",
            "-m",
            "hardwareci.desktop",
            "--root",
            home,
            "--portable",
            "--no-browser",
            "--port",
            str(port),
        ]
        proc = subprocess.Popen(
            args,
            cwd=tmp_path,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        try:
            loopback = "http://127.0.0.1:"
            for line in proc.stdout:
                if line.startswith("HardwareCI: "):
                    break
            else:
                pytest.fail("No workbench endpoint")
            url = line.strip().split(" ", 1)[1]
            assert url.startswith(loopback) and url != f"{loopback}{port}/"
            assert url in command("--no-browser")
            asyncio.run(mcp_probe(url))
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True
                )
                page = browser.new_page()
                page.goto(url)
                page.locator('[data-action="lab-mode"][data-key="agent"]').click()
                assert page.locator("#labChannel").input_value() == "chat:codex"
                page.locator('[data-action="guide-fill"]').click()
                page.locator("#chatSend:enabled").wait_for()
                assert "I2C_SDA" in page.locator("#chatPreview").inner_text()
                assert "47000" not in page.locator("#chatPreview pre").text_content()
                assert not page.locator("#chatLog").count()
                page.locator('[data-action="lab-mode"][data-key="reference"]').click()
                page.locator('[data-action="lab-reference"]').click()
                assert not (data / "HardwareCI/runs/design").exists()
                page.locator('[data-action="lab-approve"]').click()
                page.locator(".lab-counts").first.wait_for()
                assert "失败 2" in page.locator(".lab-counts").last.inner_text()
                assert not (home / "runs").exists()
                assert not list(data.rglob("repair"))
                browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
