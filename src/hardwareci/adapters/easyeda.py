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
        # Python can capture the installed Windows executable directly.  Going
        # through ``cmd /c`` loses quotes around paths with spaces because the
        # Windows command parser receives a second layer of quoting.  Keep the
        # cmd fallback for a PATH launcher such as a ``.cmd`` shim.
        command = " ".join(_cmd_quote(str(arg)) for arg in (self.executable, *args))
        executable_path = Path(self.executable)
        argv = [self.executable, *(str(arg) for arg in args)]
        if os.name == "nt" and executable_path.suffix.lower() == ".exe":
            run_argv = argv
        else:
            run_argv = ["cmd.exe", "/d", "/s", "/c", command]
        try:
            return subprocess.run(
                run_argv,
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

    def apply_operation(self, project: Path, operation: dict[str, Any]) -> dict[str, Any]:
        """Apply one allow-listed operation to an already isolated project.

        The adapter never clones or chooses the source project.  The caller is
        responsible for creating an isolated copy and for checking the plan
        hash before this method is called.
        """
        project = project.expanduser().resolve()
        if not project.exists() or project.suffix.lower() != ".eprj3":
            raise CliError(f"repair target is not an .eprj3 project: {project}")
        if operation.get("op") != "set_component_value":
            raise CliError(f"unsupported repair operation: {operation.get('op')!r}")
        target = operation.get("target") or {}
        refdes = str(target.get("refdes") or "").strip()
        if not refdes:
            raise CliError("set_component_value requires target.refdes")
        new_value = operation.get("new_value") or {}
        new_value_raw = str(new_value.get("raw") or _format_value(new_value.get("value_si"), new_value.get("unit")))
        if not new_value_raw:
            raise CliError("set_component_value requires a numeric new_value")

        probe = self.probe()
        opened = self._json(["open", "--path", str(project), "--headless", "true"], timeout=self.timeout)
        session = opened.get("value", {}).get("sessionId")
        if not session:
            raise CliError(f"EDA open returned no session id: {opened}")
        mutation: dict[str, Any] | None = None
        close_error: str | None = None
        try:
            code = _REPAIR_JS.replace("__ARGS__", json.dumps({
                "refdes": refdes,
                "new_value_raw": new_value_raw,
                "precondition": operation.get("precondition") or {},
            }, ensure_ascii=False))
            with tempfile.TemporaryDirectory(prefix="hardwareci-repair-") as temp_dir:
                code_path = Path(temp_dir) / "repair.js"
                code_path.write_text(code, encoding="utf-8", newline="\n")
                envelope = self._json(
                    ["invoke", "--session", str(session), "--code-file", str(code_path), "--timeout", str(self.timeout)],
                    timeout=self.timeout + 10_000,
                )
                payload = envelope.get("value")
                if not isinstance(payload, dict):
                    raise CliError(f"EDA repair invoke returned no object payload: {envelope}")
                mutation = payload
        finally:
            try:
                self._json(["session", "close", "--session", str(session), "--destroy"], timeout=30_000)
            except CliError as exc:
                close_error = str(exc)
        if mutation is None:
            raise CliError("EDA repair returned no mutation result")
        mutation["session_close"] = {"ok": close_error is None, "error": close_error}
        mutation["cli"] = {"executable": self.executable, "version": probe.get("version"), "doctor": probe.get("doctor")}
        return mutation

    def native_checks(self, project: Path) -> dict[str, Any]:
        """Return the native DRC evidence embedded in a fresh snapshot."""
        snapshot = self.extract(project)
        return snapshot.get("evidence", {}).get("native_drc", [])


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
const components = [];
const usedKeys = new Set();
const nativeDrc = [];
for (const page of loadedPages) {
  await eda.dmt_EditorControl.activateDocument(page.tabId);
  const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
  if (!consistent?.ok || consistent.timeout) throw new Error('document consistency timeout on page ' + page.uuid);
  const rawNetlist = await eda.sch_Netlist.getNetlist('JLCEDA');
  if (!rawNetlist) throw new Error('empty JLCEDA netlist on page ' + page.uuid);
  const netlist = JSON.parse(rawNetlist);
  for (const [entryId, item] of Object.entries(netlist.components || {})) {
    const props = item?.props || {};
    const refdes = String(props['Designator'] || '');
    const uniqueId = String(props['Unique ID'] || entryId);
    let key = String(project?.uuid || 'project') + ':' + uniqueId;
    if (usedKeys.has(key)) key = key + ':' + page.uuid + ':' + entryId;
    usedKeys.add(key);
    const pins = Object.values(item?.pinInfoMap || {}).map(pin => ({
      number: String(pin?.number ?? ''),
      name: pin?.name ?? null,
      net_name: pin?.net ? String(pin.net) : null,
    }));
    components.push({
      key,
      page_id: page.uuid,
      refdes,
      device_id: props['Device'] || null,
      name: props['Name'] || props['DeviceName'] || null,
      kind_hint: props['DeviceName'] || props['Name'] || null,
      value_raw: props['Value'] ?? null,
      footprint: props['FootprintName'] || props['Footprint'] || null,
      pins,
    });
  }
  try {
    const violations = await eda.sch_Drc.check(true, false, true);
    nativeDrc.push({ page_id: page.uuid, page_name: page.name, violations: Array.isArray(violations) ? violations : [] });
  } catch (error) {
    nativeDrc.push({ page_id: page.uuid, page_name: page.name, status: 'ERROR', error: String(error?.message || error) });
  }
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
  native_drc: nativeDrc,
  netlist_meta: { type: 'JLCEDA', component_count: components.length },
};
"""


def _format_value(value: Any, unit: Any) -> str:
    if value is None:
        return ""
    number = float(value)
    if str(unit or "").lower() == "ohm":
        for divisor, suffix in ((1_000_000, "M"), (1_000, "k")):
            if abs(number) >= divisor and abs(number / divisor - round(number / divisor, 10)) < 1e-9:
                return f"{number / divisor:g}{suffix}"
        return f"{number:g}"
    if str(unit or "").lower() == "farad":
        for divisor, suffix in ((1e-3, "mF"), (1e-6, "uF"), (1e-9, "nF"), (1e-12, "pF")):
            if abs(number) >= divisor:
                return f"{number / divisor:g}{suffix}"
    return f"{number:g}{unit or ''}"


_REPAIR_JS = r"""
const args = __ARGS__;
const sleep = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('hardwareci-repair-' + Date.now(), ms, resolve));
let readyState = 'notLoaded';
for (let attempt = 0; attempt < 60; attempt++) {
  readyState = await eda.dmt_Project.getReadyState();
  if (readyState === 'ready' || readyState === 'failed') break;
  await sleep(1000);
}
const projectReady = readyState === 'ready' && await eda.dmt_Project.waitForReady(undefined, 120000);
if (!projectReady) throw new Error('project tree did not become ready');
const info = await eda.dmt_Project.getCurrentProjectInfo();
if (!info?.uuid) throw new Error('current project has no UUID');
const pages = [];
for (const item of info.data || []) {
  if (item?.schematic?.name && Array.isArray(item.schematic.page)) {
    for (const page of item.schematic.page) pages.push({ schematicName: item.schematic.name, pageName: page.name, pageUuid: page.uuid });
  } else if (item?.itemType === 'Schematic' && item?.name && Array.isArray(item.page)) {
    for (const page of item.page) pages.push({ schematicName: item.name, pageName: page.name, pageUuid: page.uuid });
  }
}
const hits = [];
for (const page of pages) {
  const found = await eda.sch_SourcePrimitiveComponent.get({ projectId: info.uuid, schematicName: page.schematicName, pageName: page.pageName, designator: args.refdes });
  if (found?.ok) hits.push({ page, component: found.value });
}
if (hits.length !== 1) throw new Error('target designator is not unique: ' + args.refdes + ' (' + hits.length + ' matches)');
const hit = hits[0];
const before = hit.component;
const expected = args.precondition || {};
if (expected.value_raw !== undefined && expected.value_raw !== null && String(before.properties?.Value ?? '') !== String(expected.value_raw)) {
  throw new Error('precondition value mismatch for ' + args.refdes + ': expected ' + expected.value_raw + ', observed ' + (before.properties?.Value ?? ''));
}
const reserved = new Set(['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices', 'Footprint', 'FootprintName', 'Footprints', 'Unique ID']);
const properties = Object.fromEntries(Object.entries(before.properties || {}).filter(([key]) => !reserved.has(key)));
properties.Value = args.new_value_raw;
const updated = await eda.sch_SourcePrimitiveComponent.update({
  projectId: info.uuid, schematicName: hit.page.schematicName, pageName: hit.page.pageName,
  primitiveId: before.primitiveId, properties,
});
if (!updated?.ok) throw new Error('component update failed: ' + JSON.stringify(updated));
const tabId = await eda.dmt_EditorControl.openDocument(hit.page.pageUuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 120000))) throw new Error('target page did not reopen');
const saved = await eda.sch_Document.save();
if (!saved) throw new Error('document save returned false');
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: info.uuid });
if (!persisted?.ok) throw new Error('source persist returned failure');
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
if (!consistent?.ok || consistent.timeout) throw new Error('document consistency timeout after repair');
const after = await eda.sch_SourcePrimitiveComponent.get({ projectId: info.uuid, schematicName: hit.page.schematicName, pageName: hit.page.pageName, designator: args.refdes });
if (!after?.ok || String(after.value.properties?.Value ?? '') !== String(args.new_value_raw)) throw new Error('updated value could not be read back');
return { projectId: info.uuid, page: hit.page, before: { primitiveId: before.primitiveId, value: before.properties?.Value }, updated, saved, persisted, consistent, after: { primitiveId: after.value.primitiveId, value: after.value.properties?.Value } };
"""
