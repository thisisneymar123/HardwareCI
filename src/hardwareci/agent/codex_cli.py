"""Use an explicitly selected ChatGPT login via the official CLI, never its credentials."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from .provider import AIProviderError

REPLY_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "rules_json": {"type": "string"}},
    "required": ["answer", "rules_json"],
    "additionalProperties": False,
}
DISABLED = (
    "shell_tool",
    "unified_exec",
    "shell_snapshot",
    "apps",
    "plugins",
    "hooks",
    "image_generation",
    "view_image",
    "skill_mcp_dependency_install",
)


@lru_cache(maxsize=1)
def _windows_app() -> str | None:
    """Explorer launches need not inherit the packaged Codex application's PATH."""
    root = Path(os.environ.get("SystemRoot", ""))
    shell = root / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not root.is_absolute() or not shell.is_file():
        return None
    try:
        result = subprocess.run(
            [
                str(shell),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                    "(Get-AppxPackage -Name OpenAI.Codex | Where-Object PackageFamilyName "
                    "-eq 'OpenAI.Codex_2p2nqsd0c76g0' | Select-Object -First 1).InstallLocation"
                ),
            ],
            capture_output=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        path = Path(result.stdout.decode("utf-8-sig").strip()) / "app/resources/codex.exe"
        if result.returncode == 0 and path.is_absolute() and path.is_file():
            return str(path)
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        pass
    return None


def executable() -> str | None:
    name = "codex.exe" if os.name == "nt" else "codex"
    explicit = os.getenv("HARDWARECI_CODEX_CLI")
    if explicit:
        path = Path(explicit)
        return (
            str(path)
            if path.is_absolute() and path.name.lower() == name and path.is_file()
            else None
        )
    # Never accept a .cmd wrapper or an executable planted in the selected project.
    search = os.pathsep.join(
        p for p in os.get_exec_path() if os.path.isabs(p) and Path(p) != Path.cwd()
    )
    found = shutil.which(name, path=search)
    if found and Path(found).is_absolute() and Path(found).parent != Path.cwd():
        return found
    return _windows_app() if os.name == "nt" else None


def _run(args, folder, prompt=None):
    keep = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "HOME",
        "USERNAME",
        "USER",
        "LANG",
        "LC_ALL",
        "CODEX_HOME",
        "XDG_CONFIG_HOME",
        "XDG_RUNTIME_DIR",
    }
    try:
        return subprocess.run(
            args,
            cwd=folder,
            env={k: v for k, v in os.environ.items() if k.upper() in keep},
            input=(prompt or "").encode("utf-8"),
            capture_output=True,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=120 if prompt is not None else 8,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise AIProviderError("Codex 响应超时，未执行检查。请稍后重试。") from None
    except OSError:
        raise AIProviderError("无法启动 Codex，请检查本机 CLI 的安装路径。") from None


def _metadata(output: bytes) -> tuple[str | None, dict]:
    usage, model = {}, None
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") in {
            "command_execution",
            "mcp_tool_call",
            "file_change",
            "web_search",
            "collab_tool_call",
        }:
            raise AIProviderError("对话出现非预期的工具调用，未接收候选。")
        if event.get("type") in {"thread.started", "turn.started", "turn.completed"}:
            if isinstance(event.get("model"), str):
                model = event["model"][:100]
            stats = event.get("usage")
            if isinstance(stats, dict):
                usage = {
                    k: v
                    for k, v in stats.items()
                    if type(v) is int
                    and k
                    in {
                        "input_tokens",
                        "output_tokens",
                        "cached_input_tokens",
                        "reasoning_output_tokens",
                    }
                }
    return model, usage


def complete(prompt: str, expected_cli: str) -> dict:
    cli = executable()
    if not cli or cli != expected_cli:
        raise AIProviderError("Codex 路径已变化，请刷新工作台后重试。")
    with tempfile.TemporaryDirectory(prefix="hardwareci-chat-") as temp:
        folder = Path(temp)
        # A user may have logged into the CLI with a billable key. Do not fall
        # back to that key when the UI explicitly offered the ChatGPT channel.
        status = _run([cli, "login", "status"], folder)
        lines = (status.stdout + b"\n" + status.stderr).lower().splitlines()
        if status.returncode or not any(
            line.strip() == b"logged in using chatgpt" for line in lines
        ):
            raise AIProviderError(
                "未检测到 ChatGPT 登录。请在本机执行 codex login，选择 ChatGPT 后重试。"
            )
        schema, reply = folder / "schema.json", folder / "reply.json"
        schema.write_text(json.dumps(REPLY_SCHEMA), "utf-8")
        args = [
            cli,
            "-a",
            "never",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--web-search",
            "disabled",
            "--no-read-memories",
            "--no-subagents",
            "--effort",
            "low",
            *(flag for name in DISABLED for flag in ("--disable", name)),
            "--output-schema",
            str(schema),
            "--output-last-message",
            str(reply),
            "--json",
            "-",
        ]
        start = time.perf_counter()
        run = _run(args, folder, prompt)
        latency = round((time.perf_counter() - start) * 1000, 1)
        if (
            run.returncode
            or not reply.is_file()
            or reply.is_symlink()
            or not 0 < reply.stat().st_size <= 65536
        ):
            reason = run.stderr.lower()
            if b"usage limit" in reason or b"rate limit" in reason:
                raise AIProviderError("Codex 额度不足或请求过于频繁，请稍后重试。")
            if b"unexpected argument" in reason or b"unknown feature" in reason:
                raise AIProviderError("Codex CLI 不支持安全对话参数，请升级后重试。")
            raise AIProviderError("Codex 未返回有效回复，请检查登录、额度及网络后重试。")
        model, usage = _metadata(run.stdout)
        raw = reply.read_bytes()
        return {
            "provider": "codex",
            "model": model,
            "usage": usage,
            "latency_ms": latency,
            "parameters": {"effort": "low", "sandbox": "read-only", "ephemeral": True},
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "response_sha256": hashlib.sha256(raw).hexdigest(),
            "text": raw.decode("utf-8"),
        }
