"""Official EasyEDA Pro CLI adapter.

The installed client explicitly says PowerShell does not capture stdout, so
Windows commands are run through ``cmd.exe`` and every JSON envelope is parsed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Sequence

from ..errors import CliError
from ..ir.normalize import snapshot_from_payload


def _find_executable(explicit: str | None = None) -> str | None:
    candidates = [explicit, os.environ.get("HARDWARECI_EDA_CLI"), "lceda-pro", "easyeda-pro"]
    for candidate in candidates:
        if not candidate:
            continue
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found:
            return str(Path(found).resolve()) if Path(found).exists() else found
    return None


def _cmd_quote(value: str) -> str:
    if not value or re.search(r'[\s"&|<>^]', value):
        return '"' + value.replace('"', '""') + '"'
    return value


def _decode_json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text.strip())
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    candidates: list[dict[str, Any]] = []
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            candidates.append(value)
    envelope_candidates = [candidate for candidate in candidates if "ok" in candidate]
    if envelope_candidates:
        return envelope_candidates[0]
    if not candidates:
        raise CliError(f"EDA CLI did not return JSON: {text[-1000:]}")
    return candidates[0]


class EasyEDAAdapter:
    def __init__(self, executable: str | None = None, timeout: int = 120_000):
        self.executable = _find_executable(executable)
        self.timeout = timeout
        if not self.executable:
            raise CliError("lceda-pro/easyeda-pro was not found on PATH; install it or pass --executable")

    def _run(self, args: Sequence[str], timeout: int | None = None) -> subprocess.CompletedProcess[str]:
        command = " ".join(_cmd_quote(str(arg)) for arg in (self.executable, *args))
        try:
            return subprocess.run(
                ["cmd.exe", "/d", "/s", "/c", command],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=(timeout or self.timeout) / 1000,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CliError(f"EDA CLI timeout after {timeout or self.timeout} ms: {' '.join(args)}") from exc
        except OSError as exc:
            raise CliError(f"failed to start EDA CLI: {exc}") from exc

    def _json(self, args: Sequence[str], timeout: int | None = None) -> dict[str, Any]:
        completed = self._run(args, timeout)
        output = (completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else "")
        try:
            envelope = _decode_json(output)
        except CliError as exc:
            raise CliError(f"EDA CLI exit={completed.returncode}: {exc}") from exc
        if completed.returncode != 0:
            raise CliError(f"EDA CLI exit={completed.returncode}: {envelope}")
        if envelope.get("ok") is not True:
            raise CliError(f"EDA CLI returned ok=false: {envelope.get('error', envelope)}")
        return envelope

    def probe(self) -> dict[str, Any]:
        completed = self._run(["--help"], timeout=30_000)
        help_text = (completed.stdout or "") + (completed.stderr or "")
        version_match = re.search(r"(?:JLCEDA|EasyEDA)\s+Pro\s+([^\s]+)", help_text)
        doctor = self._json(["doctor"], timeout=30_000)
        return {
            "status": "VERIFIED" if doctor.get("value", {}).get("connected") else "BLOCKED",
            "executable": self.executable,
            "version": version_match.group(1) if version_match else None,
            "help_exit_code": completed.returncode,
            "doctor": doctor,
        }

    def extract(self, project: Path) -> dict[str, Any]:
        project = project.expanduser().resolve()
        if not project.exists():
            raise CliError(f"project does not exist: {project}")
        if project.suffix.lower() != ".eprj3":
            raise CliError(f"snapshot currently requires an .eprj3 project file: {project}")
        probe = self.probe()
        opened = self._json(["open", "--path", str(project), "--headless", "true"], timeout=self.timeout)
        session = opened.get("value", {}).get("sessionId")
        if not session:
            raise CliError(f"EDA open returned no session id: {opened}")
        snapshot_result: dict[str, Any] | None = None
        close_result: dict[str, Any] | None = None
        close_error: str | None = None
        try:
            with tempfile.TemporaryDirectory(prefix="hardwareci-") as temp_dir:
                code_path = Path(temp_dir) / "extract.js"
                code_path.write_text(_EXTRACT_JS, encoding="utf-8", newline="\n")
                envelope = self._json(
                    ["invoke", "--session", str(session), "--code-file", str(code_path), "--timeout", str(self.timeout)],
                    timeout=self.timeout + 10_000,
                )
                payload = envelope.get("value")
                if not isinstance(payload, dict):
                    raise CliError(f"EDA invoke returned no object payload: {envelope}")
                snapshot_result = snapshot_from_payload(payload, project, probe.get("version"))
                snapshot_result["evidence"]["cli"] = {
                    "executable": self.executable,
                    "version": probe.get("version"),
                    "doctor": probe.get("doctor"),
                    "session_id": session,
                    "commands": ["doctor", "open --headless", "invoke --code-file", "session close --destroy"],
                }
        finally:
            try:
                close_result = self._json(["session", "close", "--session", str(session), "--destroy"], timeout=30_000)
            except CliError as exc:
                close_error = str(exc)
            if snapshot_result is not None:
                snapshot_result["evidence"]["session_close"] = close_result or {"ok": False, "error": close_error}
        if snapshot_result is None:
            raise CliError("EDA extraction returned no snapshot")
        return snapshot_result


_EXTRACT_JS = r"""
const sleep = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('hardwareci-extract-' + Date.now(), ms, resolve));
let readyState = 'notLoaded';
for (let attempt = 0; attempt < 60; attempt++) {
  readyState = await eda.dmt_Project.getReadyState();
  if (readyState === 'ready') break;
  if (readyState === 'failed') throw new Error('project data failed to load');
  await sleep(1000);
}
const projectReady = readyState === 'ready' && await eda.dmt_Project.waitForReady(undefined, 120000);
if (!projectReady) throw new Error('project tree not ready (' + readyState + ')');
const project = await eda.dmt_Project.getCurrentProjectInfo();
const boards = await eda.dmt_Board.getAllBoardsInfo();
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (!pages || pages.length === 0) throw new Error('no schematic pages');
const loadedPages = [];
for (const page of pages) {
  const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
  if (!tabId) throw new Error('failed to open schematic page ' + page.uuid);
  const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 120000);
  if (!ready) throw new Error('schematic page not ready ' + page.uuid);
  loadedPages.push({ uuid: page.uuid, name: page.name, tabId });
}
const rawNetlist = await eda.sch_Netlist.getNetlist('JLCEDA');
if (!rawNetlist) throw new Error('empty JLCEDA netlist');
const netlist = JSON.parse(rawNetlist);
const components = [];
const usedKeys = new Set();
for (const [entryId, item] of Object.entries(netlist.components || {})) {
  const props = item?.props || {};
  const refdes = String(props['Designator'] || '');
  const uniqueId = String(props['Unique ID'] || entryId);
  let key = String(project?.uuid || 'project') + ':' + uniqueId;
  if (usedKeys.has(key)) key = key + ':' + entryId;
  usedKeys.add(key);
  const pins = Object.values(item?.pinInfoMap || {}).map(pin => ({
    number: String(pin?.number ?? ''),
    name: pin?.name ?? null,
    net_name: pin?.net ? String(pin.net) : null,
  }));
  components.push({
    key,
    refdes,
    device_id: props['Device'] || null,
    name: props['Name'] || props['DeviceName'] || null,
    kind_hint: props['DeviceName'] || props['Name'] || null,
    value_raw: props['Value'] ?? null,
    footprint: props['FootprintName'] || props['Footprint'] || null,
    pins,
  });
}
const netMap = new Map();
for (const component of components) {
  for (const pin of component.pins) {
    if (!pin.net_name) continue;
    if (!netMap.has(pin.net_name)) netMap.set(pin.net_name, { id: 'name:' + pin.net_name, name: pin.net_name, endpoints: [] });
    netMap.get(pin.net_name).endpoints.push({ component: component.key, pin: pin.number });
  }
}
return {
  project,
  boards,
  pages,
  loaded_pages: loadedPages,
  components,
  nets: Array.from(netMap.values()),
  coverage: {
    complete: loadedPages.length === pages.length,
    pages_expected: pages.length,
    pages_loaded: loadedPages.length,
    unresolved: [],
  },
  netlist_meta: { type: 'JLCEDA', component_count: components.length },
};
"""
