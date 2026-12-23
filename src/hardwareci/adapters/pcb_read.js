const boards = (await eda.dmt_Board.getAllBoardsInfo()).filter(b => b.pcb?.uuid === pcb.uuid);
let schematic = null, schError = null;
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
  for (const page of pages) {
    if (!expected.delete(page.uuid)) throw Error('ambiguous schematic page');
    await openDoc(page.uuid);
    const ready = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 60000});
    if (!ready?.ok || ready.timeout) throw Error('schematic not consistent');
    const parts = await eda.sch_PrimitiveComponent.getAll('part', false);
    sheets.push({uuid: page.uuid, name: page.name,
      parts: parts.map(p => [p.getState_UniqueId(), p.getState_Designator()])});
  }
  const netlist = JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
  const drc = await eda.sch_Drc.check(true, false, true);
  if (!Array.isArray(drc) || !netlist?.components) throw Error('incomplete schematic extraction');
  schematic = {uuid: sch.uuid, sheets, components: netlist.components, drc};
} catch (e) {
  schError = String(e.message || e);
}
await openDoc(pcb.uuid);
const gate = await eda.pcb_Drc.check(true, false, false);
const detail = await eda.pcb_Drc.check(true, false, true);
const rats = await eda.pcb_Document.getRatlines({limit: 100});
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
if (pcb.uuid === options.h618Pcb) {
  for (const region of regions) {
    copperPaths.push([region.getState_PourPrimitiveId(), region.getState_Layer(),
      region.getState_PourFills().map(f => [f.path.getSource(), f.fill, f.lineWidth])]);
  }
  for (const part of components.filter(c => /^(U1|U[3-9]|U10)$/.test(c.ref))) {
    const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(part.id);
    ddrPads.push([part.ref, pins.map(p => [p.getState_PadNumber(), p.getState_Net(),
      p.getState_X(), p.getState_Y(), p.getState_Layer(), p.getState_Pad()])]);
  }
}
const data = {pcb: {uuid: pcb.uuid, name: pcb.name, board: pcb.parentBoardName}, pcbCount: pcbs.length,
  gate, detail, rats, layers, nets, netlist, cfg, netrules, lines, arcs, vias, components,
  pours, fills, copper, copperPaths, ddrPads, schematic, schError};
// On large reports the Windows CLI can split a UTF-8 character at a chunk
// boundary. Preserve the actual text: never drop description fields from diff.
return {asciiJson: JSON.stringify(data).replace(/[\u0080-\uffff]/g,
  c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'))};
