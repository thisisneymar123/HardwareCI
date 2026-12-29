"""Interactive, loopback-only workbench launcher for source and portable installs."""

from __future__ import annotations

import argparse
import errno
import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import __version__, ui
from .adapters.easyeda import _find_executable
from .agent import bridge, codex_cli
from .errors import HardwareCIError


def data_path(root: Path, portable: bool) -> Path:
    if not portable:
        return root / "runs"
    base = os.environ.get("LOCALAPPDATA")
    if base and Path(base).is_absolute():
        return Path(base) / "HardwareCI" / "runs"
    return Path.home() / ".hardwareci" / "runs"


def mcp_config(root: Path, runs: Path) -> dict:
    return {
        "command": sys.executable,
        "args": [
            "-I",
            "-X",
            "utf8",
            "-m",
            "hardwareci",
            "mcp",
            "--root",
            str(root),
            "--runs",
            str(runs),
            "--start-ui",
        ],
    }


def _codex(executable: str, *args: str) -> str:
    result = subprocess.run(
        [executable, "mcp", *args],
        check=False,
        timeout=25,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        # CLI output may contain configuration or secrets. Do not echo it.
        raise HardwareCIError("Codex 命令失败，请检查 codex mcp 是否可用。")
    return result.stdout


def register(config: dict) -> None:
    cli = codex_cli.executable()
    if not cli:
        print("未找到 Codex CLI。也可以在支持 MCP 的客户端里使用以下配置：")
        print(
            json.dumps(
                {"mcpServers": {"hardwareci": config}}, ensure_ascii=False, indent=2
            )
        )
        raise HardwareCIError("未修改任何客户端配置。")

    def installed():
        entries = json.loads(_codex(cli, "list", "--json"))
        if not isinstance(entries, list) or any(
            not isinstance(e, dict) or "name" not in e for e in entries
        ):
            raise HardwareCIError("无法确认 Codex 的服务列表，不会修改配置。")
        entry = next((e for e in entries if e["name"] == "hardwareci"), None)
        if entry is None:
            return False
        transport = entry.get("transport")
        if (
            not entry.get("enabled")
            or not isinstance(transport, dict)
            or any(transport.get(k) != v for k, v in config.items())
        ):
            raise HardwareCIError(
                "已有其他 hardwareci 配置或该服务已禁用。为避免覆盖，请先在 Codex 中核对。"
            )
        return True

    if installed():
        print("已经接入，无需重复设置。")
        return
    print("仅新增名为 hardwareci 的本机 MCP 服务，不会发送工程或调用模型。")
    print("程序位置：" + config["command"])
    if input("确认接入 Codex？输入 Y 继续，其他输入取消：").strip().lower() != "y":
        print("已取消。")
        return
    _codex(cli, "add", "hardwareci", "--", config["command"], *config["args"])
    if not installed():
        raise HardwareCIError("未能核验 Codex 设置，请检查 codex mcp list。")
    print("已接入。打开新的 Codex 会话，询问：请调用 hardwareci_status 检查连接。")


def listen(app, port: int):
    try:
        return ui.ReviewServer(app, port)
    except OSError as exc:
        # Windows reports WSAEACCES for an exclusively held or reserved port.
        busy = exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in (
            10013,
            10048,
        )
        if not port or not busy:
            raise
        print(f"端口 {port} 不可用，使用其他本机端口。")
        return ui.ReviewServer(app, 0)


def show(url: str, launch_browser: bool) -> None:
    print("HardwareCI: " + url, flush=True)
    if launch_browser:
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        print("请在浏览器中打开上面的地址。", flush=True)


def start(root: Path, runs: Path, port: int, launch_browser: bool) -> None:
    existing = bridge.discover(runs, None)
    if existing:
        print("正在复用同一记录目录下已启动的工作台。")
        show(existing.url, launch_browser)
        return

    print("正在加载本机检查记录…", flush=True)
    app = ui.Workshop(runs, [], [], root=root)
    with listen(app, port) as server, bridge.advertise(server) as endpoint:
        count = len(app.snapshot[1]["publicCases"])
        print(f"已核验 {count} 组公开案例。请保留此窗口，按 Ctrl+C 退出。")
        show(endpoint.url, launch_browser)
        server.serve_forever()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--portable",
        action="store_true",
        help="store records outside the application folder",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--register",
        action="store_true",
        help="confirm before adding a local Codex server",
    )
    action.add_argument(
        "--config",
        action="store_true",
        help="print the stdio client configuration only",
    )
    action.add_argument(
        "--check",
        action="store_true",
        help="verify the installation without starting EDA",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        root = args.root.resolve(strict=True)
        runs = data_path(root, args.portable)
        config = mcp_config(root, runs)
        if args.config:
            print(
                json.dumps(
                    {"mcpServers": {"hardwareci": config}}, ensure_ascii=False, indent=2
                )
            )
            return 0
        print(f"HardwareCI {__version__}  |  Python {sys.version.split()[0]}")
        print("记录目录：" + str(runs))
        if args.register:
            register(config)
            return 0
        if _find_executable():
            print("已找到 EDA 命令行，尚未测试连接。")
        else:
            print(
                "没有找到 EDA 命令行。可先使用内置案例；检查新工程需要嘉立创 EDA 专业版桌面端。"
            )
        if args.check:
            from mcp.server.fastmcp import FastMCP  # noqa: F401

            print("已找到 Codex CLI，尚未验证登录。" if codex_cli.executable()
                  else "未找到 Codex CLI。内置规则和手动转交仍可使用。")
            cases = ui.Workshop(runs, [], [], root=root).snapshot[1]["publicCases"]
            print(f"MCP 可导入；可用公开案例：{len(cases)} 组。")
            return 0 if len(cases) == 10 else 1
        start(root, runs, args.port, not args.no_browser)
    except KeyboardInterrupt:
        print("工作台已停止。")
    except (
        HardwareCIError,
        OSError,
        ValueError,
        subprocess.TimeoutExpired,
        ImportError,
        EOFError,
    ) as exc:
        print(f"HardwareCI 未完成：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
