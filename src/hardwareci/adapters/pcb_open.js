// Invoked only on a new local project copy via EasyEDA Pro's session API.
const options = __OPTIONS__;
const sleep = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('hardwareci-pcb-' + Date.now(), ms, r));
let state;
for (let i = 0; i < 120; ++i) {
  state = await eda.dmt_Project.getReadyState();
  if (state === 'ready' || state === 'failed') break;
  await sleep(500);
}
if (state !== 'ready' || !await eda.dmt_Project.waitForReady(undefined, 60000))
  throw Error('project not ready: ' + state);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (options.indexOnly) {
  const entries = pcbs.map(p => ({uuid: p.uuid, name: p.name, board: p.parentBoardName || ""}));
  return {pcbs: entries};
}
const candidates = pcbs.filter(p => !options.pcb || p.uuid === options.pcb);
if (candidates.length !== 1 || !candidates[0].uuid)
  throw Error('select one PCB UUID: ' + pcbs.map(p => p.name + ':' + p.uuid).join(', '));
const pcb = candidates[0];
const openDoc = async (id, checkActive = false) => {
  const tab = await eda.dmt_EditorControl.openDocument(id);
  if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 90000)) throw Error('cannot open ' + id);
  if (checkActive && (await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid === id) return;
  if (!await eda.dmt_EditorControl.activateDocument(tab)) throw Error('cannot activate ' + id);
};
const lineRow = l => [l.getState_PrimitiveId(), l.getState_Net(), l.getState_LineWidth(),
  l.getState_StartX(), l.getState_StartY(), l.getState_EndX(), l.getState_EndY(),
  l.getState_Layer(), l.getState_PrimitiveLock()];
