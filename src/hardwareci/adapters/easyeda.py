"""Official EasyEDA Pro CLI adapter. Sessions are owned and closed per invocation."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from ..errors import CliError
from ..ir.normalize import copy_design, covered, project_sha256, snapshot_from_payload


def _windows_installs() -> Iterator[Path]:
    import winreg

    for app in ("lceda-pro", "easyeda-pro"):
        name = app + ".exe"
        key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, key) as entry:
                    value, kind = winreg.QueryValueEx(entry, None)
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                    path = Path(os.path.expandvars(value.strip('"')))
                    if path.is_absolute() and path.name.lower() == name:
                        yield path
            except OSError:
                continue
        for var in ("ProgramFiles", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base and Path(base).is_absolute():
                yield Path(base) / ("Programs" if var == "LOCALAPPDATA" else "") / app / name


def _find_executable(explicit: str | None = None) -> str | None:
    configured = explicit or os.environ.get("HARDWARECI_EDA_CLI")
    candidates = [configured] if configured else ["lceda-pro", "easyeda-pro"]
    for candidate in candidates:
        if not candidate:
            continue
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found and (os.name != "nt" or Path(found).suffix.lower() == ".exe"):
            return str(Path(found).resolve()) if Path(found).exists() else found
    if os.name == "nt" and not configured:
        return next((str(p.resolve()) for p in _windows_installs() if p.is_file()), None)
    return None


def _decode_json(text: str) -> dict[str, Any]:
    # Do not accept a nested ok=true inside an invalid/error envelope.
    try:
        value = json.loads(text.lstrip("\ufeff").strip())
    except json.JSONDecodeError as exc:
        raise CliError("EDA CLI returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise CliError("missing EDA CLI envelope")
    return value


class EasyEDAAdapter:
    def __init__(self, executable: str | None = None, timeout: int = 120_000):
        self.executable = _find_executable(executable)
        self.timeout = timeout
        if not self.executable:
            raise CliError("lceda-pro/easyeda-pro was not found on PATH; install it or pass --executable")

    def _run(self, args: Sequence[str], timeout: int | None = None) -> subprocess.CompletedProcess[str]:
        if os.name == "nt" and Path(self.executable).suffix.lower() != ".exe":
            raise CliError("select the native EDA .exe, not a shell launcher")
        run_argv = [self.executable, *args]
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
        output = completed.stdout or ""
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
            "status": "VERIFIED"
            if version_match
            and all(
                doctor.get("value", {}).get(k) is True for k in ("connected", "versionMatch", "resultChannel")
            )
            else "BLOCKED",
            "executable": self.executable,
            "version": version_match.group(1) if version_match else None,
            "help_exit_code": completed.returncode,
            "doctor": doctor,
        }

    def _invoke(self, project: Path | None, code: str, *, verify_session: bool = False) -> tuple[dict, dict]:
        probe = self.probe()
        if probe["status"] != "VERIFIED":
            raise CliError("EDA doctor failed: check the bridge version and connection")
        path_args = ["--path", str(project)] if project is not None else []
        opened = self._json(["open", *path_args, "--headless", "true"])["value"]
        session = opened.get("sessionId")
        if not session:
            raise CliError("headless open returned no session")
        owned_session = not verify_session
        try:
            if verify_session:
                sessions = self._json(["session", "list"])["value"]
                owned = [s for s in sessions if s.get("sessionId") == session and s.get("origin") == "cli"
                         and s.get("headless") is True and s.get("status") == "alive"]
                if len(owned) != 1:
                    raise CliError("refusing an unverified editor session")
                owned_session = True
                actual = Path(owned[0]["path"]).resolve() if owned[0].get("path") else None
                if actual != (project.resolve() if project else None):
                    raise CliError("headless session opened an unexpected project")
            with tempfile.TemporaryDirectory(prefix="hardwareci-") as temp:
                path = Path(temp) / "operation.js"
                path.write_text(code, encoding="utf-8", newline="\n")
                result = self._json(
                    ["invoke", "--session", session, "--code-file", str(path), "--timeout", str(self.timeout)],
                    timeout=self.timeout + 10_000,
                ).get("value")
                if not isinstance(result, dict):
                    raise CliError("EDA invoke returned no object payload")
        finally:
            if owned_session:
                close = self._json(["session", "close", "--session", session, "--destroy"], timeout=30_000)
                closed = close.get("value") or {}
                if closed.get("sessionId") != session or closed.get("status") != "closed":
                    raise CliError("EDA session did not close: " + session)
        return result, {
            "cli": {
                "version": probe["version"],
                "session_id": session,
                "commands": ["doctor", "open --path <copy> --headless true" if project else "open --headless true",
                             *(["session list"] if verify_session else []),
                             "invoke --code-file", "session close --destroy"],
            },
            "session_close": {"ok": True, "value": closed},
        }

    def extract(self, project: Path, *, preview: Path | None = None) -> dict[str, Any]:
        project = project.expanduser().absolute()
        if not project.is_file() or project.suffix.lower() != ".eprj3":
            raise CliError(f"expected an .eprj3 project: {project}")
        before = project_sha256(project)
        index = json.loads(project.read_text(encoding="utf-8-sig"))
        sheets = index.get("profile", {}).get("sheets", {})
        expected = set(sheets)
        if not sheets or len({p["schematic_uuid"] for p in sheets.values()}) != 1:
            raise CliError("BLOCKED: select a single schematic; cross-design net names are ambiguous")
        if len(sheets) > 1 and preview:
            raise CliError("PNG export requires a single page")
        pcb_sources = list((project.parent / "pcb").glob("*.epcb2"))
        # Empty starter boards have a known EasyEDA headless quirk: opening
        # them can wait forever. Only enter the PCB API path when the source
        # actually contains native routed geometry.
        include_pcb = any('"type":"LINE"' in source.read_text(encoding="utf-8") for source in pcb_sources)
        # Even opening a project may rewrite its index. Only ever open a disposable copy.
        with tempfile.TemporaryDirectory(prefix="hardwareci-read-") as temp:
            copy = copy_design(project, Path(temp) / "design" / project.name)
            if project_sha256(copy) != before:
                raise CliError("project changed during copy")
            payload, evidence = self._invoke(
                copy,
                _EXTRACT_JS.replace("__PNG__", json.dumps(preview is not None)).replace("__PCB__", json.dumps(include_pcb)),
                verify_session=True,
            )
            sidecar = copy.parent / "hardwareci-constraints.json"
            constraints = None
            if sidecar.exists():
                try:
                    constraints = json.loads(sidecar.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise CliError(f"invalid hardwareci-constraints.json: {exc}") from exc
        if expected != {p["uuid"] for p in payload["pages"]}:
            raise CliError("project index and loaded schematic pages disagree")
        snapshot = snapshot_from_payload(payload, project, evidence["cli"]["version"])
        if constraints is not None:
            snapshot["evidence"]["pcb_constraints"] = constraints
            declared = constraints.get("impedance_ohm") if isinstance(constraints, dict) else None
            if isinstance(declared, dict):
                for net in snapshot.get("nets", []):
                    name = net.get("name")
                    if name in declared and isinstance(declared[name], (int, float)):
                        net["impedance_ohm"] = float(declared[name])
                        net["impedance_source"] = "design_constraint"
        if before != snapshot["source"]["project_sha256"]:
            raise CliError("project changed while extracting")
        if not covered(snapshot):
            raise CliError("ambiguous identities or incomplete schematic coverage")
        snapshot["evidence"].update(evidence)
        if preview:
            data = base64.b64decode(payload.get("png", ""), validate=True)
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise CliError("EDA did not return a single PNG")
            preview.parent.mkdir(parents=True, exist_ok=True)
            with preview.open("xb") as stream:
                stream.write(data)
        return snapshot

    def apply_operation(self, project: Path, operation: dict[str, Any]) -> dict[str, Any]:
        """Internal write for the prevalidated, freshly isolated project only."""
        if not project.is_file() or project.suffix.lower() != ".eprj3":
            raise CliError("invalid repair target")
        if operation.get("op") != "set_component_value":
            raise CliError("unsupported repair operation")
        arguments = {
            "refdes": operation["target"]["refdes"],
            "new_value_raw": operation["new_value"]["raw"],
            "precondition": operation["precondition"],
        }
        mutation, evidence = self._invoke(
            project, _REPAIR_JS.replace("__ARGS__", json.dumps(arguments)), verify_session=True
        )
        if (
            mutation.get("saved") is not True
            or mutation.get("after", {}).get("value") != arguments["new_value_raw"]
        ):
            raise CliError("missing repair confirmation")
        return {**mutation, **evidence}

    def native_checks(self, project: Path) -> list[dict[str, Any]]:
        return self.extract(project)["evidence"]["native_drc"]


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
// Find page ownership independently; the JLCEDA netlist spans the entire schematic.
const owners = new Map();
const nativeDrc = [];
for (const page of loadedPages) {
  if (!await eda.dmt_EditorControl.activateDocument(page.tabId)) throw Error('page activation failed');
  const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
  if (!consistent?.ok || consistent.timeout) throw new Error('document consistency timeout on page ' + page.uuid);
  const parts = await eda.sch_PrimitiveComponent.getAll('part', false);
  for (const part of parts) {
    const id = part.getState_UniqueId();
    if (!id || owners.has(id)) throw Error('missing or ambiguous primitive identity');
    owners.set(id, { page: page.uuid, refdes: part.getState_Designator() });
  }
  try {
    const violations = await eda.sch_Drc.check(true, false, true);
    if (!Array.isArray(violations)) throw Error("DRC did not return violations");
    nativeDrc.push({ page_id: page.uuid, page_name: page.name, violations });
  } catch (error) {
    nativeDrc.push({ page_id: page.uuid, page_name: page.name, status: 'ERROR', error: String(error?.message || error) });
  }
}
{
  const rawNetlist = await eda.sch_Netlist.getNetlist('JLCEDA');
  if (!rawNetlist) throw new Error('empty JLCEDA netlist');
  const netlist = JSON.parse(rawNetlist);
  if (!netlist?.components || !Object.keys(netlist.components).length) throw Error("missing netlist components");
  for (const item of Object.values(netlist.components)) {
    const props = item?.props || {};
    const refdes = String(props.Designator || '').trim();
    const uniqueId = String(props['Unique ID'] || '');
    const owner = owners.get(uniqueId);
    if (!refdes || !owner || owner.refdes !== refdes) throw Error('unresolved netlist identity: ' + refdes);
    owners.delete(uniqueId);
    const key = owner.page + ':' + uniqueId;
    const pins = Object.values(item?.pinInfoMap || {}).map(pin => ({
      number: String(pin?.number ?? ''),
      name: pin?.name ?? null,
      net_name: pin?.net ? String(pin.net) : null,
    }));
    if (!pins.length || pins.some(p=>!p.number) || new Set(pins.map(p=>p.number)).size !== pins.length)
      throw Error("missing or duplicate pins: " + refdes);
    components.push({
      unique_id: uniqueId,
      kind: props['HardwareCI Kind'] || null,
      value_policy: props['HardwareCI Value Policy'] || null,
      fixed_part: Boolean(props["Supplier Part"] || props["Manufacturer Part"] || props["Part Number"] || props["LCSC Part Name"]),
      device_name: props.DeviceName || null,
      key,
      page_id: owner.page,
      refdes,
      device_id: props['Device'] || null,
      name: props['Name'] || props['DeviceName'] || null,
      kind_hint: props['DeviceName'] || props['Name'] || null,
      value_raw: props['Value'] ?? null,
      footprint: props['FootprintName'] || props['Footprint'] || null,
      pins,
    });
  }
  if (owners.size) throw Error("parts missing from netlist: " + owners.size);
}
let png;
if (__PNG__) {
  // Manufacture PNG must run while a schematic page is active. PCB readback
  // below intentionally changes the active document.
  if (loadedPages.length && !await eda.dmt_EditorControl.activateDocument(loadedPages[0].tabId)) throw Error('schematic activation failed for PNG');
  const file = await eda.sch_ManufactureData.getPngFile('sheet.png', {width: 2000});
  const bytes = new Uint8Array(await file.arrayBuffer());
  let s = '';
  for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.slice(i,i+8192));
  png = btoa(s);
}
const pcbs = __PCB__ ? await eda.dmt_Pcb.getAllPcbsInfo() : [];
const pcbData = [];
for (const pcb of pcbs || []) {
  const pcbTab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
  if (!pcbTab || !(await eda.dmt_EditorControl.waitForDocumentReady(pcbTab, 120000))) throw new Error('PCB page not ready ' + pcb.uuid);
  if (!await eda.dmt_EditorControl.activateDocument(pcbTab)) throw new Error('PCB page activation failed ' + pcb.uuid);
  const pcbNets = await eda.pcb_Net.getAllNets();
  // Net lengths are the stable typed readback used by the rules. Avoid the
  // beta primitive enumeration here; on some 4.1.x hosts it can block after
  // a routed board has been reopened. The native source still retains the
  // line geometry and is archived with the project.
  const pcbLines = [];
  // PCB DRC is deliberately a separate, opt-in operation. Running the full
  // detailed checker inside every schematic snapshot can block the headless
  // host for minutes on a routed demonstration board; the geometry and net
  // length are still read back here, while DRC status is disclosed as not run.
  const pcbDrc = {status:'NOT_RUN', reason:'separate opt-in PCB DRC operation'};
  pcbData.push({
    uuid: pcb.uuid,
    name: pcb.name,
    nets: (pcbNets || []).map(net => ({net: net.net, length: net.length})),
    lines: (pcbLines || []).map(line => ({
      id: line.getState_PrimitiveId(), net: line.getState_Net(), layer: line.getState_Layer(),
      startX: line.getState_StartX(), startY: line.getState_StartY(),
      endX: line.getState_EndX(), endY: line.getState_EndY(), width: line.getState_LineWidth(),
    })),
    drc: pcbDrc,
  });
}
return {
  png,
  project,
  boards,
  pages,
  loaded_pages: loadedPages,
  components,
  coverage: {
    complete: loadedPages.length === pages.length,
    pages_expected: pages.length,
    pages_loaded: loadedPages.length,
    unresolved: [],
  },
  native_drc: nativeDrc,
  pcbs: pcbData,
  netlist_meta: { type: 'JLCEDA', component_count: components.length },
};
"""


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
const props = before.properties;
if (pages.length !== 1 || hit.page.pageUuid !== expected.page_id || props['Unique ID'] !== expected.unique_id ||
    props.Device !== expected.device_id || props['HardwareCI Kind'] !== 'resistor' ||
    props['HardwareCI Value Policy'] !== 'generic-ohm-v1' || props.Name !== '={Value}' ||
    props['Supplier Part'] || props['Manufacturer Part'] || props['Part Number'] || props['LCSC Part Name'])
  throw Error('refusing unverified or fixed-part target');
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
if (!persisted?.ok || persisted.timeout || persisted.pendingDocs?.length || persisted.value?.pendingDocs?.length) throw new Error('source persist returned failure');
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
if (!consistent?.ok || consistent.timeout) throw new Error('document consistency timeout after repair');
const after = await eda.sch_SourcePrimitiveComponent.get({ projectId: info.uuid, schematicName: hit.page.schematicName, pageName: hit.page.pageName, designator: args.refdes });
if (!after?.ok || String(after.value.properties?.Value ?? '') !== String(args.new_value_raw)) throw new Error('updated value could not be read back');
return { projectId: info.uuid, page: hit.page, before: { primitiveId: before.primitiveId, value: before.properties?.Value }, updated, saved, persisted, consistent, after: { primitiveId: after.value.primitiveId, value: after.value.properties?.Value } };
"""
