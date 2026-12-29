// No geometry, net names or board identifiers are needed for progress.
let observed;
const progress = async (phase, done = 0, total = 0) => {
  if (!options.progressPath) return;
  try {
    const data = new Blob([JSON.stringify({phase, done, total, observed})], {type: 'application/json'});
    await eda.sys_FileSystem.saveFileToFileSystem(options.progressPath, data);
  } catch { /* Telemetry is optional. Never substitute progress for evidence. */ }
};
let schematic = null, schError = null;
async function readSchematic() {
  const boards = (await eda.dmt_Board.getAllBoardsInfo()).filter(b => b.pcb?.uuid === pcb.uuid);
  // Multi-unit symbols can appear on several sheets. Fetch one *schematic-wide*
  // netlist and one DRC result, not a duplicate result per sheet.
  try {
    if (boards.length !== 1 || !boards[0].schematic?.uuid) throw Error('no unique linked schematic');
    const sch = boards[0].schematic;
    const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo())
      .filter(p => p.parentSchematicUuid === sch.uuid);
    const expected = new Set(sch.page.map(p => p.uuid));
    if (!pages.length || expected.size !== sch.page.length || pages.length !== expected.size)
      throw Error('incomplete schematic index');
    const sheets = [];
    await progress('sheet', 0, pages.length);
    for (const page of pages) {
      if (!expected.delete(page.uuid)) throw Error('ambiguous schematic page');
      await openDoc(page.uuid, true);
      const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
      if (active?.uuid !== page.uuid) throw Error('wrong schematic page');
      const parts = await eda.sch_PrimitiveComponent.getAll('part', false);
      sheets.push({uuid: page.uuid, name: page.name,
        parts: parts.map(p => [p.getState_UniqueId(), p.getState_Designator()])});
      await progress('sheet', sheets.length, pages.length);
    }
    // This barrier pulls every open sheet. Run it once, then reconcile the
    // complete multiset (including repeated multi-unit symbols) before DRC.
    await progress('consistent');
    const ready = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 90000});
    if (!ready?.ok || ready.timeout) throw Error('schematic not consistent');
    const verified = (await eda.sch_PrimitiveComponent.getAll('part', true))
      .map(p => [p.getState_UniqueId(), p.getState_Designator()]);
    const keys = list => list.map(item => JSON.stringify(item)).sort().join('\n');
    if (keys(verified) !== keys(sheets.flatMap(s => s.parts))) throw Error('schematic parts changed');
    await progress('netlist');
    const netlist = JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
    const drc = await eda.sch_Drc.check(true, false, true);
    if (!Array.isArray(drc) || !netlist?.components) throw Error('incomplete schematic extraction');
    schematic = {uuid: sch.uuid, sheets, components: netlist.components, drc};
  } catch (e) {
    schError = String(e.message || e);
  }
}
if (!options.boardFirst) await readSchematic();
await progress('board');
await openDoc(pcb.uuid);
await progress('drc');
const gate = await eda.pcb_Drc.check(true, false, false);
const detail = await eda.pcb_Drc.check(true, false, true);
const rats = await eda.pcb_Document.getRatlines({limit: options.view ? 500 : 100});
if (options.view) {
  const cursors = new Set();
  while (rats.hasMore && rats.nextCursor && rats.items.length < 20000) {
    if (cursors.has(rats.nextCursor)) throw Error('repeated ratline cursor');
    cursors.add(rats.nextCursor);
    const next = await eda.pcb_Document.getRatlines({cursor: rats.nextCursor, limit: 500});
    if (next.total != null && rats.total !== next.total) throw Error('ratline count changed');
    rats.items.push(...next.items);
    rats.nextCursor = next.nextCursor;
    rats.hasMore = next.hasMore;
  }
}
// A provisional count is not a verdict. The full gate/detail reconciliation
// and source and session checks still run after the final result is returned.
if (typeof gate === 'boolean' && Array.isArray(detail) && gate === !detail.length &&
    Number.isSafeInteger(rats.total) && rats.total >= 0 && (!gate || !rats.total))
  observed = {gate, ratlines: rats.total};
await progress('geometry');
const layers = (await eda.pcb_Layer.getAllLayers()).map(({id, name, type, layerStatus, locked}) =>
  ({id, name, type, layerStatus, locked}));
const nets = (await eda.pcb_Net.getAllNets()).map(({net, length}) => ({net, length}));
const netlist = JSON.parse(await eda.pcb_Net.getNetlist('JLCEDA'));
delete netlist.projectId;
const cfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
const netrules = await eda.pcb_Drc.getNetRules();
const lines = (await eda.pcb_PrimitiveLine.getAll()).map(lineRow);
const arcs = (await eda.pcb_PrimitiveArc.getAll()).map(a => [...lineRow(a), a.getState_ArcAngle()]);
const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => [
  v.getState_PrimitiveId(), v.getState_Net(), v.getState_X(), v.getState_Y(),
  v.getState_HoleDiameter(), v.getState_Diameter(), v.getState_ViaType(),
  v.getState_DesignRuleBlindViaName(), v.getState_PrimitiveLock()]);
const components = (await eda.pcb_PrimitiveComponent.getAll()).map(c => ({
  id: c.getState_PrimitiveId(), uid: c.getState_UniqueId(), ref: c.getState_Designator(),
  layer: c.getState_Layer(), x: c.getState_X(), y: c.getState_Y(),
  rotation: c.getState_Rotation(), locked: c.getState_PrimitiveLock(), pads: c.getState_Pads()
}));
const pours = (await eda.pcb_PrimitivePour.getAll()).map(p => [
  p.getState_PrimitiveId(), p.getState_Net(), p.getState_Layer(), p.getState_ComplexPolygon().getSource(),
  p.getState_PourFillMethod(), p.getState_PreserveSilos(), p.getState_PourName(), p.getState_PourPriority(),
  p.getState_LineWidth(), p.getState_PrimitiveLock()]);
const fills = (await eda.pcb_PrimitiveFill.getAll()).map(p => [
  p.getState_PrimitiveId(), p.getState_Net(), p.getState_Layer(), p.getState_ComplexPolygon().getSource(),
  p.getState_FillMode(), p.getState_LineWidth(), p.getState_PrimitiveLock()]);
const regions = await eda.pcb_PrimitivePoured.getAll();
const copper = regions.map(p => [p.getState_PourPrimitiveId(), p.getState_Layer(),
  p.getState_PourFills().length]);
const copperPaths = [], ddrPads = [];
if (pcb.uuid === options.h618Pcb || options.view) {
  for (const region of regions) {
    copperPaths.push([region.getState_PourPrimitiveId(), region.getState_Layer(),
      region.getState_PourFills().map(f => [f.path.getSource(), f.fill, f.lineWidth])]);
  }
}
if (pcb.uuid === options.h618Pcb) {
  for (const part of components.filter(c => /^(U1|U[3-9]|U10)$/.test(c.ref))) {
    const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(part.id);
    ddrPads.push([part.ref, pins.map(p => [p.getState_PadNumber(), p.getState_Net(),
      p.getState_X(), p.getState_Y(), p.getState_Layer(), p.getState_Pad()])]);
  }
}
const data = {pcb: {uuid: pcb.uuid, name: pcb.name, board: pcb.parentBoardName || ""}, pcbCount: pcbs.length,
  gate, detail, rats, layers, nets, netlist, cfg, netrules, lines, arcs, vias, components,
  pours, fills, copper, copperPaths, ddrPads, schematic, schError};
// Display primitives are optional. Never infer clearance, DRC or repair eligibility from pixels.
if (options.view) {
  const view = {pads: [], outline: [], missing: []};
  for (const part of components) {
    try {
      const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(part.id);
      const pads = pins.map(p => [p.getState_PadNumber(), p.getState_Net(),
        p.getState_X(), p.getState_Y(), p.getState_Layer(), p.getState_Pad(),
        p.getState_Rotation(), p.getState_Hole()]);
      view.pads.push([part.ref, pads]);
      if (pads.length !== part.pads.length) view.missing.push(part.ref);
    } catch {
      view.missing.push(part.ref);
    }
  }
  try {
    const edges = await eda.pcb_PrimitivePolyline.getAll(undefined, 11);
    view.outline = edges.filter(e => e.getState_Layer() === 11)
      .map(e => e.getState_Polygon().getSource());
  } catch {
    view.missing.push('outline');
  }
  data.view = view;
}
if (options.boardFirst) {
  await readSchematic();
  data.schematic = schematic;
  data.schError = schError;
}
await progress('close');
// On large reports the Windows CLI can split a UTF-8 character at a chunk
// boundary. Preserve the actual text: never drop description fields from diff.
const asciiJson = JSON.stringify(data).replace(/[\u0080-\uffff]/g,
  c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
// The native CLI caps the *outer*, escaped JSON envelope at 8 MiB.
if (asciiJson.length < 3900000) return {asciiJson};
if (!options.resultPath || asciiJson.length > options.resultLimit)
  throw Error('native PCB result exceeds local transfer limit');
const file = new Blob([asciiJson], {type: 'application/json'});
const hash = await globalThis.crypto.subtle.digest('SHA-256', await file.arrayBuffer());
const sha256 = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
if (!await eda.sys_FileSystem.saveFileToFileSystem(options.resultPath, file))
  throw Error('could not write isolated PCB result');
return {transport: 'temporary-json', bytes: file.size, sha256};
