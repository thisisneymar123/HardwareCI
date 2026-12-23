// Python regenerates and compares the full, approved H618 plan on a clean read.
// Validate every target again in the exact session that will write the copy.
const ops = options.operations;
if (pcbs.length !== 1 || ops.length !== 19 || new Set(ops.map(o => o.id)).size !== 19)
  throw Error('unexpected PCB or target count');
await openDoc(pcb.uuid);
const cfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
const rule = cfg.config.Physics.Track['50'];
const top = rule.form.data['1'];
if (rule.unit !== 'mil' || rule.form.status !== 1 || top.minValue !== 4 ||
    top.maxValue !== 5.9 || top.defaultValue !== 5.9) throw Error('width rule changed');
const flatten = group => group.flatMap(e => Array.isArray(e.list) ? flatten(e.list) : [e]);
const errors = flatten(await eda.pcb_Drc.check(true, false, true));
const ids = new Set(errors.map(e => e.objs?.[0]));
if (errors.length !== ops.length || ids.size !== ops.length ||
    errors.some(e => e.ruleName !== '50' || e.explanation?.param?.type !== 'TrackError' ||
      e.objs?.length !== 1) || (await eda.pcb_Document.getRatlines({limit: 1})).total !== 0)
  throw Error('DRC changed before edit');
const verify = async (op, expected) => {
  const row = lineRow(await eda.pcb_PrimitiveLine.get(op.id));
  if (row[0] !== op.id || row[1] !== op.net || row[2] !== expected || row[7] !== 1 ||
      row[8] !== false || !row.slice(3, 7).every((v, i) => v === op.geometry_mil[i]))
    throw Error('unexpected trace state: ' + op.id);
};
for (const op of ops) {
  if (!ids.has(op.id) || !/^SDC[01]_(D[0-3]|CMD|CLK)$/.test(op.net)
      || op.op !== 'set_track_width' || op.layer !== 1 || op.locked !== false
      || op.before_mil !== (op.net.startsWith('SDC0') ? 6 : 10) || op.after_mil !== top.defaultValue)
    throw Error('unsafe trace request');
  await verify(op, op.before_mil);
}
const {groupId} = await eda.pcb_Document.beginCommandGroup('HardwareCI H618 SDC width');
if (!groupId) throw Error('could not start command group');
let rebuilt;
try {
  for (const op of ops) {
    await eda.pcb_PrimitiveLine.modify(op.id, {lineWidth: op.after_mil});
    await verify(op, op.after_mil);
  }
  // All approved tracks are on layer 1. A full repour also redraws the
  // unrelated VCC_DRAM plane on this revision, even if its outline is intact.
  const copper = await eda.pcb_PrimitivePour.rebuildCopperRegionsByLayer(1);
  if (!Array.isArray(copper) || !copper.length) throw Error('no copper rebuild result');
  rebuilt = copper.map(c => [c.getState_PourPrimitiveId(), c.getState_Layer()]);
  if (rebuilt.some(row => row[1] !== 1)) throw Error('unexpected copper rebuild scope');
  if (!await eda.pcb_Document.commitCommandGroup(groupId)) throw Error('commit failed');
} catch (e) {
  await eda.pcb_Document.rollbackCommandGroup(groupId);
  throw e;
}
const saved = await eda.pcb_Document.save();
if (saved !== true) throw Error('PCB save failed');
return {saved, rebuilt, modified: ops.map(o => o.id), pcb: pcb.uuid};
