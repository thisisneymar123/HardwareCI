"""Local discovery for stdio clients. Only the review API accepts the bridge credential."""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ..errors import HardwareCIError

ROUTE = "/api/mcp/agent"
BROWSER_ROUTE = "/api/mcp/reviews"
MAX_BODY = 131072


def _directory(runs: Path):
    path = runs.resolve() / ".mcp"
    if path.resolve() != path or path.is_symlink():
        raise HardwareCIError("MCP 连接目录不允许链接。")
    return path


@dataclass(frozen=True, repr=False)
class Endpoint:
    port: int
    instance: str
    key: str

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/"

    def connect(self):
        # A stale descriptor must not send prompts or credentials to a reused port.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.5)
        try:
            conn.request("GET", ROUTE)
            res = conn.getresponse()
            if (
                res.status != 200
                or res.read(128) != self.instance.encode()
                or res.will_close
            ):
                raise ConnectionError("MCP 连接已失效。")
            return conn
        except BaseException:
            conn.close()
            raise

    def send(self, owner: str, body: dict):
        payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        if len(payload) > MAX_BODY:
            raise HardwareCIError("请求过大，请拆分规则。")
        conn = self.connect()
        try:
            conn.sock.settimeout(35)
            conn.request(
                "POST",
                ROUTE,
                body=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-HardwareCI-Bridge": self.key,
                    "X-HardwareCI-Caller": owner,
                },
            )
            response = conn.getresponse()
            if response.status not in (200, 422):
                raise ConnectionError("未能核实工作台连接，请重新打开工作台。")
            result = json.loads(response.read(MAX_BODY + 1))
            if response.status != 200:
                raise HardwareCIError(result["error"])
            result["workbench_url"] = self.url
            if "request_id" in result:
                result["review_url"] = self.url + "#mcp=" + result["request_id"]
            return result
        finally:
            conn.close()


@contextmanager
def advertise(server):
    from .inbox import ReviewInbox

    directory = _directory(server.app.runs)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    endpoint = Endpoint(
        server.server_port, secrets.token_hex(16), secrets.token_hex(32)
    )
    file = directory / (endpoint.instance + ".json")
    fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    server.inbox = ReviewInbox(server.app)
    server.endpoint = endpoint
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"port": endpoint.port, "key": endpoint.key}, stream)
        yield endpoint
    finally:
        server.endpoint = server.inbox = None
        file.unlink(missing_ok=True)


def discover(runs: Path, port: int | None):
    """Never guess which of multiple live workbenches owns the user's request."""
    active = []
    for file in _directory(runs).glob("*.json"):
        if not re.fullmatch("[0-9a-f]{32}", file.stem):
            continue
        try:
            if (
                file.resolve() != file
                or not file.is_file()
                or file.stat().st_size > 256
            ):
                continue
            info = json.loads(file.read_text("utf-8"))
            candidate, key = info["port"], info["key"]
            if (
                type(candidate) is not int
                or not 0 < candidate <= 65535
                or port is not None
                and candidate != port
                or not re.fullmatch("[0-9a-f]{64}", key)
            ):
                continue
            ep = Endpoint(candidate, file.stem, key)
            ep.connect().close()
            active.append(ep)
        except (
            HardwareCIError,
            OSError,
            TypeError,
            ValueError,
            KeyError,
            http.client.HTTPException,
        ):
            continue
    if len(active) > 1:
        raise HardwareCIError("发现多个工作台，请用 --port 明确选择一个。")
    return active[0] if active else None
