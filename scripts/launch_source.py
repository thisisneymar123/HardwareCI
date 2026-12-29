"""Bootstrap a checkout without installing anything into the user's global Python."""

import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "Scripts/python.exe" if os.name == "nt" else "bin/python"
FLAGS = ["-I", "-X", "utf8"]


def ready(exe):
    probe = (
        "import sys,hardwareci.desktop,mcp.server.fastmcp;"
        "from pathlib import Path;"
        "sys.exit(Path(hardwareci.desktop.__file__).resolve() != "
        "Path('src/hardwareci/desktop.py').resolve())"
    )
    return (
        exe.is_file()
        and subprocess.run(
            [exe, *FLAGS, "-c", probe], check=False, cwd=ROOT, stderr=subprocess.DEVNULL
        ).returncode
        == 0
    )


def main():
    for name in (".venv-hardwareci", ".venv"):
        python = ROOT / name / PYTHON
        if ready(python):
            break
    else:
        env = ROOT / ".venv-hardwareci"
        python = env / PYTHON
        if (
            env.is_symlink()
            or env.resolve() != env
            or (env.exists() and not (env / "pyvenv.cfg").is_file())
        ):
            sys.exit("无法确认 .venv-hardwareci 目录，请使用新的源码目录。")
        print(
            "首次启动需联网安装依赖，仅使用本目录的 .venv-hardwareci 环境。",
            file=sys.stderr,
            flush=True,
        )
        if not env.exists():
            venv.create(env, with_pip=True)
        subprocess.run(
            [python, *FLAGS, "-m", "pip", "install", "-e", ".[mcp]"],
            stdout=sys.stderr,
            check=True,
            cwd=ROOT,
        )
        if not ready(python):
            sys.exit("环境检查失败，请使用 Windows 免安装包或重新解压源码。")
    return subprocess.call(
        [python, *FLAGS, "-m", "hardwareci.desktop", *sys.argv[1:]], cwd=ROOT
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"安装未完成：{exc}。也可直接使用 Releases 中的 Windows 免安装包。")
