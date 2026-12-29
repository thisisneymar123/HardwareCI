"""Build a redistributable Windows x64 ZIP. No private runs, settings or host Python."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "3.14.11"
EMBED = f"python-{PYTHON}-embed-amd64.zip"
EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON}/{EMBED}"
EMBED_SHA = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
LOCK = ROOT / "scripts/windows-x64.lock"
# Pin the complete set of publishable example designs, snapshots, reports and images.
PUBLIC_SHA = "70d8e64e53b7127a2bda8d87aeabbac5cbb0600fb2f6a27e513353423587ecd9"
PTH = b"python314.zip\n.\nLib\nLib/win32\nLib/win32/lib\n../src\n"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"][
    "version"
]
NAME = f"HardwareCI-v{VERSION}-windows-x64"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dependencies(cache: Path, offline: bool) -> list[Path]:
    archive = cache / EMBED
    wheels = cache / "wheels"
    if not offline:
        wheels.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            with urllib.request.urlopen(EMBED_URL, timeout=90) as response:
                data = response.read(32 * 1024 * 1024)
            if hashlib.sha256(data).hexdigest() != EMBED_SHA:
                raise ValueError("Python download did not match the release digest")
            archive.write_bytes(data)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--require-hashes",
                "--only-binary=:all:",
                "--no-deps",
                "--dest",
                str(wheels),
                "--platform",
                "win_amd64",
                "--python-version",
                "3.14",
                "--implementation",
                "cp",
                "--abi",
                "cp314",
                "-r",
                str(LOCK),
            ],
            check=True,
        )
    if digest(archive) != EMBED_SHA:
        raise ValueError("Unexpected CPython archive")
    pinned = {}
    for line in LOCK.read_text("utf-8").splitlines():
        if line and not line.startswith("#"):
            requirement, sha = line.split(" --hash=sha256:")
            if not re.fullmatch("[0-9a-f]{64}", sha) or sha in pinned:
                raise ValueError(f"Invalid wheel pin: {requirement}")
            pinned[sha] = requirement
    files = {digest(path): path for path in wheels.glob("*.whl")}
    missing = [name for sha, name in pinned.items() if sha not in files]
    if missing or not pinned:
        raise ValueError(f"Missing or modified wheels: {missing}")
    return [archive, *(files[key] for key in pinned)]


def public_assets(root: Path):
    fingerprint = hashlib.sha256()
    assets = {}
    for folder in ("examples", "docs/evidence/online-six-20261221"):
        for path in sorted((root / folder).rglob("*"), key=lambda f: f.as_posix()):
            if not path.is_file() or path.suffix in {".html", ".md"}:
                continue
            if path.resolve() != path:
                raise ValueError("Linked example or report")
            name = path.relative_to(root).as_posix()
            data = path.read_bytes()
            if path.suffix in {".json", ".yaml"}:
                data = data.replace(b"\r\n", b"\n")
            fingerprint.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
            assets[name] = data
    if fingerprint.hexdigest() != PUBLIC_SHA:
        raise ValueError(
            "Public examples differ. Build from a reviewed clean source archive."
        )
    return assets


def application(root: Path):
    yield from public_assets(root).items()
    src = root / "src/hardwareci"
    for folder, types in {
        "": {".py", ".html"},
        "adapters": {".py", ".js"},
        "agent": {".py"},
        "diff": {".py"},
        "ir": {".py"},
        "repair": {".py"},
        "rules": {".py", ".json"},
        "web": {".js", ".css", ".svg", ".html"},
    }.items():
        for path in sorted((src / folder).iterdir(), key=lambda f: f.name):
            if path.suffix not in types or path.name.startswith("."):
                continue
            if path.resolve() != path or not path.is_file():
                raise ValueError("Unexpected application path")
            yield (
                path.relative_to(root).as_posix(),
                path.read_bytes().replace(b"\r\n", b"\n"),
            )
    for filename in ("HardwareCI.cmd", "Connect-Codex.cmd"):
        yield (
            filename,
            (root / filename).read_text("ascii").replace("\n", "\r\n").encode(),
        )
    yield "LICENSE", (root / "LICENSE").read_text("utf-8").encode()
    yield (
        "README.txt",
        (root / "scripts/portable-readme.txt").read_text("utf-8").encode("utf-8-sig"),
    )
    yield "windows-x64.lock", LOCK.read_text("utf-8").encode()


def runtime(packages: list[Path]):
    for path in packages:
        with ZipFile(path) as source:
            for name in sorted(source.namelist()):
                if name.endswith("/"):
                    continue
                if path.suffix == ".zip":
                    if name == "python314._pth":
                        yield "runtime/" + name, PTH
                    else:
                        yield "runtime/" + name, source.read(name)
                    continue
                # Include package resources and original license metadata, not
                # wheel installers, system services, shortcuts or post-install hooks.
                if (
                    ".data/" in name
                    or name.lower().endswith(
                        (".exe", ".pth", ".chm", ".vbs", ".cmd", ".bat", ".ps1")
                    )
                    or set(name.lower().split("/")[:-1])
                    & {"tests", "test", "demos", "samples"}
                ):
                    continue
                target = "runtime/Lib/" + name
                if name.startswith("pywin32_system32/"):
                    target = "runtime/" + PurePosixPath(name).name
                yield target, source.read(name)


def build(out: Path, packages: list[Path]) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    destination = out / (NAME + ".zip")
    checksum = out / (NAME + ".zip.sha256")
    if destination.exists() or checksum.exists():
        raise FileExistsError(
            "Use a new output directory to preserve the previous build."
        )
    seen = set()
    with tempfile.TemporaryDirectory(dir=out) as temp:
        path = Path(temp) / destination.name
        with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=6) as zipfile:
            for items in (application(ROOT), runtime(packages)):
                for name, data in items:
                    if (
                        "\\" in name
                        or ":" in name
                        or name.startswith("/")
                        or ".." in name.split("/")
                        or name.casefold() in seen
                    ):
                        raise ValueError(f"Invalid or duplicate archive entry: {name}")
                    seen.add(name.casefold())
                    info = ZipInfo(
                        "HardwareCI/" + name, date_time=(2026, 12, 21, 0, 0, 0)
                    )
                    info.create_system = 0
                    zipfile.writestr(info, data, compress_type=ZIP_DEFLATED)
        with ZipFile(path) as package:
            if package.testzip() is not None:
                raise ValueError("ZIP validation failed")
        sha = digest(path)
        path.rename(destination)
        checksum.write_text(
            f"{sha}  {destination.name}\n", encoding="ascii", newline="\n"
        )
    print(f"{destination} ({len(seen)} files)\nSHA-256 {sha}")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/windows-cache")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only previously downloaded pinned files",
    )
    args = parser.parse_args()
    build(args.out, dependencies(args.cache, args.offline))
