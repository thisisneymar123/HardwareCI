"use strict";

const $ = id => document.getElementById(id);
const db = JSON.parse($("workspace").textContent);
db.sheets ??= [];
const canDesign = Boolean(db.token && typeof startDesign === "function");
$("workspace").remove();
const esc = value => String(value ?? "").replace(/[&<>"']/g, s => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[s]));
const icon = (name, size = 17) => `<svg class="ico" aria-hidden="true" width="${size}" height="${size}"><use href="#i-${name}"/></svg>`;
const number = n => Number.isFinite(n) ? n.toLocaleString("en-US") : "未知";
const fmt = (n, digits = 3) => Number.isFinite(n) ? n.toFixed(digits) : "未知";
const order = i => String(i + 1).padStart(2, "0");
const stamp = iso => iso.slice(0, 16).replace("T", " ");
const opt = (active, cls = "active") => active ? cls : "";
const swatch = color => `<i class="swatch" style="--swatch:${color}"></i>`;
const tool = (name, hint, action, active, extra = "") => `<button class="tool ${opt(active)}" data-action="${action}"
  aria-label="${esc(hint)}" data-tip="${esc(hint)}" ${active === undefined ? "" : `aria-pressed="${!!active}"`} ${extra}>${icon(name)}</button>`;
const pill = (text, tone) => `<span class="pill ${tone}">${esc(text)}</span>`;
const count = (n, tone = "") => `<span class="count ${tone}">${number(n)}</span>`;
const field = (label, value, cls = "") => `<div class="field"><dt>${esc(label)}</dt><dd class="${cls}">${value}</dd></div>`;
const group = (title, body, action = "") => `<section class="section"><h3>${esc(title)}${action}</h3>${body}</section>`;
const led = (tone = "green") => `<i class="led ${tone}"></i>`;
const literal = value => `<pre>${esc(JSON.stringify(value, null, 2))}</pre>`;
const names = {issues: "违规", nets: "网络", ddr: "DDR3L", pairs: "差分对", groups: "等长组", fix: "线宽改动", cases: "回归用例"};
const cats = {"Physical Error": "物理规则", "Clearance Error": "间距不足", "Connection Error": "连接断开",
  "Netlist Error": "网表不一致", "Differential Pair Error": "差分对违规", "Length Error": "长度违规",
  "Clearance Error in the same footprint": "封装内间距不足"};
const variants = {good: "正常版", bad: "故障版"};
const tones = {PASS: "green", FAIL: "red", ERROR: "red", UNKNOWN: "amber", REVIEW: "amber"};
const states = {PASS: "通过", FAIL: "失败", ERROR: "错误", UNKNOWN: "未知", REVIEW: "待核对", SKIP: "跳过"};
const classes = {1: "顶层", 2: "底层", 12: "多层"};
const state = {
  tab: "issues", board: 0, issue: 0, network: 0, signal: 0, receiver: "", test: 0, variant: "bad",
  filter: "", search: "", rows: [], pane: "list", busy: false, schZoom: 1, focusCase: true, compare: null,
  pairs: 0, groups: 0, channel: "", design: false,
};
const board = () => db.boards[state.board];
const report = () => board()?.report;
const regression = () => db.suite.cases[state.test];
const isCase = () => state.tab === "cases";
const isSheet = () => state.tab === "sheet";
const isPCB = () => ["issues", "nets"].includes(state.tab);
const isGroup = () => ["groups", "pairs"].includes(state.tab);
const channels = () => ["ddr", "groups", "pairs"].filter(k => k === "ddr" ? signals.length : report()?.signal_groups?.[k].length);
const activeGroup = () => channelRows[state.tab][state[state.tab]];
const lengthText = n => Number.isFinite(n) ? fmt(n) + " mm" : "未知";
const layerName = id => classes[id] || report().copper_layers.find(l => l.id === id)?.name || "未知";
const orderedLayers = () => [...report().copper_layers].sort((a, b) => (a.id === 2 ? 100 : a.id) - (b.id === 2 ? 100 : b.id));
let issues = [], networks = [], signals = [], channelRows = {}, timer, pollTimer, popAnchor;

function normalizeIssues(b) {
  const lines = new Map(b.drawing.lines.map(l => [l[0], l]));
  const ops = new Map(b.plan?.operations.map(op => [op.id, op]));
  return b.report.pcb_drc.findings.map((item, index) => {
    const p = item.explanation?.param || {}, raw = item.explanation?.errData;
    const id = item.objs?.[0], row = p.width ? lines.get(id) : null;
    const parts = [item.obj1, item.obj2].filter(Boolean).map(o => o.suffix || o.typeName);
    const nets = [...new Set(parts.map(s => /^\((.+?)\):/.exec(s)?.[1]).filter(Boolean))];
    const net = row?.[1] || item.net || nets.find(n => n !== "GND") || nets[0];
    const label = net || item.ruleName || item.errorObjType;
    const layer = row?.[7] || raw?.layerIds?.[0];
    const kind = p.type === "DifferentPairWidthError" ? "差分线宽违规" :
      p.width ? "线宽违规" : p.minDistance && item.errorType === "Differential Pair Error" ? "差分间距违规"
      : cats[item.errorType] || item.errorType;
    // Native DRC positions are in units of 10 mil; track IDs identify exact centerlines.
    const pos = item.pos || raw?.position;
    const point = row ? [(row[3] + row[5]) / 2, (row[4] + row[6]) / 2] :
      (Number.isFinite(pos?.x) && Number.isFinite(pos?.y) ? [pos.x * 10, pos.y * 10] : null);
    const measured = p.width || p.minDistance || "";
    const op = ops.get(id);
    const title = op ? "线宽超限" : kind;
    const group = op ? net.split("_")[0] : title;
    return {item, label, index, layer, title, id, row, point, measured, rule: p.shouldBe, op, group, parts,
      paths: net ? [{net, color: "#ffe070"}] : []};
  });
}

const viewer = new BoardViewer($("board"), {
  pick(type, key) {
    if (isCase()) return;
    if (state.design) {
      if (type === "issue") return viewer.select(issues[key], true);
      viewer.select({paths: [{net: key, color: "#ffe070"}]}, false);
      return message(key);
    }
    if (type === "issue") {
      if (state.tab !== "issues") return;
      clearSearch();
      choose(key, true);
    } else {
      if (state.tab === "ddr" && signals.includes(key)) {
        const i = signals.indexOf(key);
        if (i >= 0) { clearSearch(); choose(i, false); }
        return;
      }
      const i = networks.indexOf(key);
      if (i < 0) return;
      state.network = i;
      switchTab("nets", false);
      mobile("detail");
    }
  },
  cursor(x, y) {
    if ($("coords")) $("coords").textContent = Number.isFinite(x)
      ? `X ${fmt(x * milMM, 2)}   Y ${fmt(y * milMM, 2)} mm` : "";
  },
  scale(zoom, s) {
    if (!$("zoom")) return;
    $("zoom").textContent = Math.round(zoom * 100) + "%";
    const bar = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200].filter(n => n * s / milMM <= 92).pop() || 0.05;
    $("scale").style.width = bar * s / milMM + "px";
    $("scale").textContent = bar + " mm";
  },
});

let opening = 0;
async function openView(index, tab = "issues", design = false, caseName = "") {
  const order = ++opening;
  const read = async key => {
    const item = key === "suite" ? db.suite : db.boards[key];
    if (!item?.deferred) return;
    const response = await fetch(`/api/data/${db.version}/${key}`, {headers: {"X-HardwareCI": db.token}});
    if (!response.ok) throw Error("record not found");
    const data = await response.json();
    if (key === "suite") db.suite = data;
    else if (data.id === item.id) db.boards[key] = data;
    else throw Error("record changed");
  };
  $("app").setAttribute("aria-busy", "true");
  try {
    if (db.boards.length && tab !== "cases") await read(index);
    if (tab === "cases" && db.suite) await read("suite");
  } catch {
    if (order === opening) modal("记录已更新", '<p>无法读取当前版本的本机记录。</p><button class="outline" data-action="reload">刷新工作台</button>');
    return false;
  } finally {
    if (order === opening) $("app").removeAttribute("aria-busy");
  }
  if (order !== opening) return false;
  if (db.boards.length && tab !== "cases") loadBoard(index);
  if (tab === "cases" && db.suite) {
    if (caseName) state.test = Math.max(0, db.suite.cases.findIndex(c => c.name === caseName));
    switchTab(tab);
  }
  else if (tab === "nets" || channels().includes(tab) || (tab === "fix" && board()?.fix)) switchTab(tab);
  if (design && db.token) await startDesign();
  return true;
}
function loadBoard(index) {
  state.board = index;
  state.issue = state.network = state.signal = 0;
  state.receiver = "";
  issues = normalizeIssues(board());
  networks = board().drawing.nets.map(n => n.net).filter(Boolean).sort((a, b) => a.localeCompare(b, "en", {numeric: true}));
  const ddr = report().ddr3l;
  signals = Object.keys(board().routes).filter(n => ddr.paths[n]?.status === "TRACED_XY")
    .sort((a, b) => a.localeCompare(b, "en", {numeric: true})).sort((a, b) => Number(b === "SCKP") - Number(a === "SCKP"));
  state.pairs = state.groups = 0;
  for (const key of ["groups", "pairs"]) {
    channelRows[key] = [...(report().signal_groups?.[key] || [])]
      .sort((a,b) => String(a.name).localeCompare(String(b.name), "zh-CN", {numeric:true}));
  }
  state.channel = channels()[0];
  viewer.load(board(), issues);
  switchTab("issues", false);
}

function header() {
  if (!state.design) $("journey").hidden = true;
  const b = board(), cases = isCase();
  const name = isSheet() ? state.sheet.title : b?.eda?.pcbs === 1 ? b.eda.title : boardLabel(b);
  $("project").dataset.tip = cases ? "切换工程" : name || "切换工程";
  $("project").innerHTML = `${icon(cases ? "flask-conical" : b?.eda ? "cloud-download" : "circuit-board", 19)}
    <span>${esc(cases ? "示例工程" : name || "选择工程")}</span>${icon("chevron-down", 15)}`;
  const tabs = [];
  if (canDesign && (b || cases || isSheet())) tabs.push(["design", "clipboard-list", "设计测试"]);
  if (b && !isSheet()) {
    tabs.push(["issues", "scan-search", "PCB 检查"]);
    if (!cases && state.channel) tabs.push([state.channel, "route", "高速网络"]);
    if (!cases && b.fix) tabs.push(["fix", "git-compare-arrows", "修复对比"]);
  }
  if (db.suite) tabs.push(["cases", "flask-conical", "案例库"]);
  const hints = {design:"用规则验证设计要求，不需要重跑 EDA", issues:"查看 PCB 原生违规、飞线和网络连接",
    fix:"对照原件和已修复副本的检查记录", cases:"查看已归档的正常版和故障版报告"};
  $("nav").innerHTML = tabs.map(([tab, sym, text]) => {
    const live = state.design ? tab === "design" : state.tab === tab || (tab === "issues" && isPCB());
    return `<button data-action="tab" data-key="${tab}" data-tip="${hints[tab] || "检查布线路径和长度差，不代表已做信号仿真"}"
      class="${opt(live)}" aria-current="${live ? "page" : "false"}">${icon(sym)}${text}</button>`;
  }).join("");
  const run = db.token ? `<button class="open-project" aria-label="打开工程" data-tip="打开工程 · 嘉立创 EDA 或本机" data-action="open">
    ${icon("folder-open", 17)}<span>打开工程</span></button>
    <button class="primary recheck ${opt(state.busy, "busy")}" data-action="run" aria-label="${state.busy ? "检查进度" : "运行检查"}"
      data-tip="${state.busy ? "查看当前任务进度" : "EDA 重检：重新调用嘉立创 EDA 提取数据。运行设计规则不需要重检。"}">
    ${icon("refresh-ccw", 16)}<span>${state.busy ? "进行中" : "EDA 重检"}</span></button>` : "";
  $("actions").innerHTML = `${db.notices.length ? tool("triangle-alert", "待核对的记录", "notices") : ""}
    ${canDesign && !state.design && (b || cases || isSheet()) ?
      `<button class="tool chat-launch" data-action="guide-agent" aria-label="AI 对话" data-tip="在工作台直接提问或生成规则">${icon("message-circle", 17)}<span>AI 对话</span></button>` : ""}
    ${db.token ? tool("circle-help", "使用指南", "guide-help") : ""}
    ${db.mcp && typeof mcpTool === "function" ? mcpTool() : ""}
    ${b || cases || isSheet() ? tool("history", "运行记录与证据", "evidence") : ""}
    ${b || cases || isSheet() ? tool("download", "导出结果", "export") : ""}${run}`;
  document.title = `${cases ? "回归用例" : name || "工作台"} · HardwareCI`;
}

function footer() {
  const r = report(), item = isSheet() ? state.sheet : isCase() ? regression()[state.variant] : null;
  const source = item || r;
  if (!source) { $("status").innerHTML = ""; return; }
  const counts = isSheet() ? [[item.components, "器件"], [item.nets, "网络"], [item.pages.length, "图页"]]
    : item ? [[item.components, "器件"], [item.nets, "网络"], [item.report.results.length, state.design ? "内置规则" : "规则"]]
    : [[r.copper_layers.length, "层"], [r.inventory.components, "器件"], [r.inventory.nets, "网络"],
       [r.inventory.lines, "线段"], [r.inventory.vias, "过孔"]];
  $("status").innerHTML = `<button data-action="evidence">${icon("shield-check", 15)}
    嘉立创 EDA ${esc(source.evidence.cli.version.split(".").slice(0, 3).join("."))}<span class="muted">· ${item && isCase() ? "归档证据" : "隔离副本"}</span></button>
    <span class="stats">${counts.map(([n, l]) => `<span>${number(n)} ${l}</span>`).join("")}</span>
    <span class="grow"></span><button data-action="evidence" class="record">${icon("clock-3", 14)}${
      isCase() && db.suite.path?.endsWith("online-six-20261221") ? "案例归档 · 2026-12-21" :
      "记录于 " + stamp(isSheet() ? item.stamp : item ? db.suite.stamp : board().stamp)}</button>`;
}

function switchTab(tab, focus = true) {
  closePop();
  state.design = false;
  $("desk").classList.remove("design-mode");
  $("left").setAttribute("aria-label", "选择检查项");
  $("right").setAttribute("aria-label", "检查详情");
  state.tab = tab;
  if (isGroup() || tab === "ddr") state.channel = tab;
  state.filter = state.search = "";
  state.pane = "list";
  state.schZoom = 1;
  $("app").classList.remove("expanded");
  $("desk").classList.toggle("case-mode", isCase());
  $("schematic").hidden = !isCase();
  $("board").hidden = $("viewTools").hidden = $("viewFoot").hidden = isCase();
  if (!isCase()) {
    viewer.mode = tab === "fix" ? "split" : "none";
    viewer.split = 0.5;
    viewer.dim = tab !== "issues";
    state.compare = null;
    viewer.layers = new Set(orderedLayers().map(l => l.id));
    viewer.measure();
    if (tab === "issues") viewer.fit();
  }
  header(); listHead(); selectCurrent(focus && tab !== "issues"); mobile("list");
  if (db.token) {
    const query = new URLSearchParams({tab});
    if (!isCase()) query.set("board", board().id);
    else { query.set("case", regression().name); query.set("variant", state.variant); }
    history.replaceState(null, "", "#" + query);
  }
}

function selected() {
  if (isGroup()) return state[state.tab];
  return ({issues: state.issue, fix: state.issue, nets: state.network, ddr: state.signal, cases: state.test})[state.tab];
}
function choose(key, focus = true, detail = true) {
  if (isCase()) { state.test = key; state.schZoom = 1; state.focusCase = true; }
  else if (state.tab === "nets") { state.network = key; state.compare = null; }
  else if (state.tab === "ddr") { state.signal = key; state.receiver = ""; }
  else if (isGroup()) state[state.tab] = key;
  else state.issue = key;
  selectCurrent(focus);
  if (detail) mobile("detail");
}
function selectCurrent(focus) {
  if (isCase()) {
    $("split").hidden = true;
    renderCase();
  } else {
    let sel;
    if (state.tab === "ddr") {
      const net = signals[state.signal], ddr = report().ddr3l;
      const pair = pairName(net);
      const ends = Object.keys(ddr.paths[net].paths_mm);
      if (!ends.includes(state.receiver)) {
        state.receiver = ends.sort((a, b) => pair ? ddr.receiver_pair_delta_mm[pair][b] - ddr.receiver_pair_delta_mm[pair][a] : a.localeCompare(b))[0];
      }
      const pairNets = pair ? [pair + "P", pair + "N"] : [net];
      sel = {target: state.receiver, paths: pairNets.map((n, i) => ({
        net: n, branch: board().routes[n][state.receiver], color: i ? "#58e0ff" : "#ffe070",
      }))};
    } else if (isGroup()) {
      sel = {paths: groupMembers().filter(m => m.index >= 0)};
    } else if (state.tab === "nets") {
      const net = networks[state.network];
      const paired = comparison();
      const paths = [{net, color: "#ffe070"}];
      if (paired) paths.push({net: paired, color: "#58e0ff"});
      sel = net ? {paths} : null;
    } else sel = issues[state.issue];
    viewer.select(sel, focus);
    drawTools();
  }
  renderList(true); detail(); footer();
}

function mobile(pane) {
  state.pane = pane;
  $("desk").dataset.pane = pane;
  $("mobileSwitch").innerHTML = [["list", state.design ? "选择规则" : names[state.tab]], ["detail", state.design ? "审核与结果" : isCase() ? "规则详情" : "详情"]]
    .map(([key, text]) => `<button class="${opt(key === pane)}" data-action="mobile" data-key="${key}">${text}</button>`).join("");
}
function listHead() {
  const tab = state.tab;
  const channelTabs = () => `<div class="list-tabs channels">${channels().map(k =>
    `<button class="${opt(tab === k)}" data-action="channel" data-key="${k}">${names[k]}
       ${count(k === "ddr" ? signals.length : report().signal_groups[k].length)}</button>`).join("")}</div>`;
  const tabs = isPCB() ? `<div class="list-tabs">
    <button class="${opt(tab === "issues")}" data-action="issues">违规项 ${count(issues.length, issues.length ? "red" : "green")}</button>
    <button class="${opt(tab === "nets")}" data-action="nets">网络 ${count(networks.length)}</button></div>`
    : tab === "ddr" || isGroup() ? channelTabs()
    : `<h2>${names[tab]} ${count(tab === "fix" ? issues.length : db.suite.cases.length)}</h2>`;
  if (tab === "issues" && !issues.length) { $("listHead").innerHTML = tabs; return; }
  const placeholder = isCase() ? "搜索用例或器件" : tab === "ddr" ? "搜索信号或接收端" : isGroup() ? "搜索网络或组名" : "搜索网络或对象";
  $("listHead").innerHTML = `${tabs}<div class="find"><label>${icon("search", 16)}
    <input type="search" id="search" aria-label="搜索列表" placeholder="${placeholder}" autocomplete="off" spellcheck="false" value="${esc(state.search)}"></label>
    ${tool("list-filter", "筛选", "filter", Boolean(state.filter))}</div>`;
  $("search").addEventListener("input", e => {
    state.search = e.target.value; renderList(false);
    if (state.rows.length && !state.rows.includes(selected())) return choose(state.rows[0], false, false);
    $("detailTitle").querySelector(".steps")?.replaceWith(stepsNode());
  });
}
function clearSearch() {
  state.search = state.filter = "";
  listHead();
}
function pairName(net) {
  const name = net.slice(0, -1);
  return report().ddr3l.receiver_pair_delta_mm[name] ? name : null;
}
function laneName(net) {
  if (net.startsWith("SCK")) return "时钟";
  const index = net.match(/\d+/)?.[0];
  return "DATAG" + (1 + (/^SDQ\d/.test(net) ? Math.floor(index / 8) : Number(index)));
}
function listRows() {
  if (isCase()) return db.suite.cases.map((c, i) => ({
    main: c.title, sub: `${c.bad.report.results.length} 条规则 · ${c.diff.events.length} 处差异`,
    group: i < 4 ? "基线用例" : "扩展场景", more: c.detail, measure: icon("chevron-right", 14),
  }));
  if (state.tab === "nets") return networks.map(n => {
    const info = viewer.data.netMap.get(n);
    const layer = info.tracks[0]?.[7];
    return {main: n, sub: `${info.tracks.length} 段走线 · ${info.vias.length} 过孔`,
      group: nativePair(n) ? "差分网络" : info.tracks.length ? "其他走线" : "无线段", more: info.pads.map(p => p.ref).join(" "),
      measure: Number.isFinite(info.length) ? `${fmt(info.length * milMM, 2)} mm` : "未知", layer};
  });
  if (isGroup()) return channelRows[state.tab].map(g => {
    const nets = g.members.map(m => m.net);
    return {main: g.name, sub: state.tab === "pairs" ? nets.join(" / ") : `${nets.length} 个网络 · 全网长度极差`,
      group: g.status === "MEASURED" ? "已测量" : "覆盖不完整", more: nets.join(" "), measure: lengthText(g.spread_mm)};
  });
  if (state.tab === "ddr") return signals.map(n => ({
    main: n, sub: `${laneName(n)} · ${Object.keys(report().ddr3l.paths[n].paths_mm).length} 个接收端`,
    group: laneName(n), more: Object.keys(report().ddr3l.paths[n].paths_mm).join(" "),
    measure: `${fmt(report().ddr3l.net_lengths_mm[n], 2)} mm`,
  }));
  return issues.map(i => ({
    main: i.label, sub: [i.title, i.layer ? layerName(i.layer) : ""].filter(Boolean).join(" · "),
    group: i.group, more: [i.id, ...i.parts, i.item.ruleName, i.measured].join(" "),
    measure: state.tab === "fix" ? `${i.op.before_mil} ${icon("arrow-right", 12)} ${i.op.after_mil}`
      : esc(i.measured).replace("mil", " mil"), layer: i.layer,
  }));
}
function renderList(reveal) {
  state.rows = [];
  const query = state.search.trim().toLowerCase(), tab = state.tab;
  const items = listRows();
  if (tab === "issues" && !items.length) {
    viewer.issueFilter = null;
    const r = report();
    const pairs = (board().drawing.pairs || []).filter(p => networks.includes(p.positiveNet) && networks.includes(p.negativeNet));
    $("list").innerHTML = `<div class="clean">
      ${icon("circle-check", 30)}<h2>PCB DRC 未发现违规</h2>
      <span>0 处违规 · ${r.pcb_drc.ratlines} 条飞线</span>
      ${r.pin_check.status !== "PASS" ? pill("引脚状态 · " + (states[r.pin_check.status] || "未知"), tones[r.pin_check.status] || "amber") : ""}
      <button class="outline" data-action="nets">${icon("network", 16)}浏览网络</button>
    </div>${pairs.length ? `<h4>工程差分对 · ${pairs.length}</h4>` : ""}
      ${pairs.map(p => `<button class="row" data-action="pair" data-key="${networks.indexOf(p.positiveNet)}">
        <span class="row-info"><strong>${esc(p.name)}</strong><small>${esc(p.positiveNet)} / ${esc(p.negativeNet)}</small></span>
        ${icon("chevron-right", 15)}</button>`).join("")}`;
    $("listFoot").innerHTML = `<span>${icon("network", 15)}${networks.length} 个网络</span>`;
    return;
  }
  let html = "";
  for (const [i, row] of items.entries()) {
    if ((state.filter && row.group !== state.filter) ||
        (query && ![row.main, row.sub, row.more, row.group].join(" ").toLowerCase().includes(query))) continue;
    state.rows.push(i);
    const active = i === selected();
    if (isCase() && !query && !state.filter && [0, 4].includes(i)) html += `<h4>${row.group}</h4>`;
    html += `<button data-action="choose" data-key="${i}" class="row ${opt(active)} ${tab}" aria-current="${active}">
      <span class="row-index">${tab === "issues" ? icon("circle-alert", 16) : tab === "fix" ? icon("circle-check", 16) : order(i)}</span>
      <span class="row-info" title="${esc(row.main + ' · ' + row.sub)}"><strong>${esc(row.main)}</strong><small>${esc(row.sub)}</small></span>
      <span class="row-value">${row.measure}</span></button>`;
  }
  if (tab === "issues") {
    viewer.issueFilter = query || state.filter ? new Set(state.rows) : null;
    viewer.request();
  }
  if (!state.rows.length) html = `<div class="list-empty">${icon("search", 22)}无匹配项<button class="link" data-action="reset">清除筛选</button></div>`;
  $("list").innerHTML = html;
  $("listFoot").innerHTML = state.filter || state.search
    ? `<button class="foot-link" data-action="reset">${esc(state.filter || "匹配")} · ${state.rows.length} / ${items.length} ${icon("x", 14)}</button>`
    : tab === "issues" ? `<span>${led("red")}${issues.length} 处违规</span><span>${icon("network", 14)} ${report().pcb_drc.ratlines} 条飞线</span>`
    : tab === "nets" ? `<span>${icon("circuit-board", 15)}原生 PCB DRC</span>${pill(issues.length ? issues.length + " 处违规" : "通过", issues.length ? "red" : "green")}`
    : tab === "ddr" ? `<span>${icon("route", 15)}接收端路径</span><b>${report().ddr3l.receiver_paths} / ${report().ddr3l.expected_receiver_paths}</b>`
    : isGroup() ? `<span>${icon("route", 15)}已测量${names[tab]}</span><b>${items.filter(r => r.group === "已测量").length} / ${items.length}</b>`
    : tab === "fix" ? `<span>${icon("ruler", 15)}线宽单位</span><b>mil</b>`
    : `<span>${icon("flask-conical", 15)}10 组用例</span><span>20 份快照</span>`;
  if (reveal) $("list").querySelector(".active")?.scrollIntoView({block: "nearest"});
  else $("list").scrollTop = 0;
}

function drawTools() {
  const full = $("app").classList.contains("expanded"), compare = state.tab === "fix";
  const center = compare ? `<div class="segment dark-segment">${[["before","修复前"],["split","对比"],["after","修复后"]].map(([key, text]) =>
    `<button class="${opt(viewer.mode === key)}" data-action="comparison" data-key="${key}">${text}</button>`).join("")}</div>` : "";
  $("viewTools").innerHTML = `<div class="top-tools"><div class="glass">
    <button class="layers" data-action="layers" aria-label="图层设置">${icon("layers", 16)}<span>图层</span>${icon("chevron-down", 14)}</button>
    <i></i>${tool("microchip", "器件位号", "labels", viewer.labels)}
    ${state.tab === "issues" && issues.length ? tool("scan", "违规标记", "markers", viewer.markers) : ""}
    ${viewer.data.rats?.total ? tool("waypoints", "飞线", "showRats", viewer.showRats) : ""}
    ${tool("focus", "淡化其他走线", "dim", viewer.dim)}</div>${center}
    <div class="glass">${tool(full ? "minimize" : "maximize", full ? "退出大图" : "放大画布", "expand")}</div></div>
    ${compare && viewer.mode === "split" ? `<div class="diff-ends"><span>修复前 · ${issues[state.issue].op.before_mil} mil</span><span>修复后 · ${issues[state.issue].op.after_mil} mil</span></div>` : ""}`;
  $("viewFoot").innerHTML = `<div class="bottom-tools"><div class="glass zoom">
    ${tool("minus", "缩小", "out")}<button id="zoom" data-action="fit" data-tip="适合画布" aria-label="适合画布"></button>
    ${tool("plus", "放大", "in")}<i></i>${tool("scan", "查看全板", "fit")}${tool("locate-fixed", "定位选中项", "focus")}</div>
    <span id="coords"></span><span id="scale"></span></div>
    <div class="legend">${orderedLayers().map((l, i) => `<button class="${opt(!viewer.layers.has(l.id), "off")}"
      aria-pressed="${viewer.layers.has(l.id)}" data-action="layer" data-key="${l.id}" data-tip="${esc(l.name)}">${swatch(colorOf(l.id))}
      <span>${esc(classes[l.id] || l.name)}</span><span class="layer-short">L${i + 1}</span></button>`).join("")}</div>`;
  $("split").hidden = viewer.mode !== "split";
  moveDivider(viewer.split);
  viewer.request();
}
function moveDivider(ratio) {
  viewer.split = clamp(ratio, 0.05, 0.95);
  $("split").style.left = viewer.split * 100 + "%";
  $("handle").setAttribute("aria-valuenow", Math.round(viewer.split * 100));
  viewer.request();
}
function layersMenu() {
  const rows = orderedLayers().map((l, i) => `<div class="layer-item">
    <button data-action="layer" data-key="${l.id}" aria-pressed="${viewer.layers.has(l.id)}">
    ${icon(viewer.layers.has(l.id) ? "eye" : "eye-off", 15)}${swatch(colorOf(l.id))}L${i + 1} · ${esc(layerName(l.id))}</button>
    <button class="link" data-action="solo" data-key="${l.id}">独显</button></div>`).join("");
  const items = [["pads","焊盘"],["vias","过孔"],["labels","器件位号"]];
  if (viewer.data.pours.length && (viewer.mode === "none" || viewer.data.complete)) items.push(["showCopper","铺铜区域"]);
  if (viewer.data.rats?.total) items.push(["showRats","飞线 · " + viewer.data.rats.items.length + "/" + viewer.data.rats.total]);
  return `<div class="pop-title">铜层<button class="link" data-action="all">全部显示</button></div>${rows}
    <hr>${items.map(([key, label]) =>
      `<button data-action="${key}" aria-pressed="${viewer[key]}">${icon(viewer[key] ? "eye" : "eye-off", 15)}${label}</button>`).join("")}`;
}
function filterMenu() {
  const rows = listRows();
  return ["", ...new Set(rows.map(r => r.group))].map((name, index) =>
    `<button data-action="pick-filter" data-key="${index}" class="${opt(state.filter === name)}">
      ${esc(name || "全部")} <span class="grow"></span>${count(name ? rows.filter(r => r.group === name).length : rows.length)}
      ${state.filter === name ? icon("check", 15) : ""}</button>`).join("");
}
function steps() {
  const index = state.rows.indexOf(selected());
  return `<div class="steps"><span>${index < 0 ? "··" : order(index)} / ${state.rows.length}</span>
    ${tool("chevron-left", "上一项", "prev") }${tool("chevron-right", "下一项", "next")}</div>`;
}
function stepsNode() {
  const template = document.createElement("template");
  template.innerHTML = steps();
  return template.content.firstChild;
}
function detail() {
  const tab = state.tab;
  const title = {issues: "违规详情", nets: "网络详情", ddr: "接收端路径", pairs: "差分对", groups: "等长组", fix: "修复验证", cases: "检查结果"}[tab];
  if (tab === "issues" && !issues.length) {
    $("detailTitle").innerHTML = "<h2>检查概览</h2>";
    const r = report();
    $("detail").innerHTML = group("当前 PCB", `<dl>
      ${field("文档", esc(r.pcb.name))}${field("器件", number(r.inventory.components))}
      ${field("铜层", r.copper_layers.length)}${field("差分对定义", number(r.constraints.differentialPair))}
      ${field("等长组", number(r.constraints.equalLengthNetGroup))}</dl>`) + auditInfo(r);
    $("detail").scrollTop = 0;
    return;
  }
  $("detailTitle").innerHTML = `<h2>${title}</h2>${steps()}`;
  $("detail").innerHTML = isCase() ? caseDetail() : tab === "ddr" ? ddrDetail() : isGroup() ? groupDetail()
    : tab === "nets" ? netDetail() : tab === "fix" ? fixDetail() : issueDetail();
  $("detail").scrollTop = 0;
}
function focusTitle(label, hint, usable = true) {
  return `<div class="subject"><div><strong>${esc(label)}</strong>${hint}</div>
    ${usable ? tool("locate-fixed", "定位到画布", "focus") : ""}</div>`;
}
function metric(label, value, unit, tone) {
  return `<div class="metric"><span>${esc(label)}</span><strong class="${tone}">${esc(value)} <small>${esc(unit)}</small></strong></div>`;
}
function widthChart(op, fixed) {
  const {before_mil: before, after_mil: after} = op;
  return `<div class="measurements">
    ${metric(fixed ? "修复前" : "实际线宽", before, "mil", "red")}${icon("arrow-right", 17)}
    ${metric(fixed ? "修复后" : "规则上限", after, "mil", "green")}</div>
    <div class="width-plot" role="img" aria-label="${before} mil 与 ${after} mil 线宽对比">
      <i style="height:${before * 1.7}px"></i><i style="height:${after * 1.7}px"></i></div>`;
}
function subjectHint(i) {
  return `<div class="subject-info">${pill(i.title, "red")}
    ${i.layer ? `<span>${swatch(colorOf(i.layer))}${esc(layerName(i.layer))}</span>` : ""}</div>`;
}
function issueDetail() {
  const i = issues[state.issue];
  const readout = s => String(s ?? "未知").replace(/\s*mil/g, "").replace(/\s*~\s*/g, " 至 ").replace(/^>=/, "≥").replace(/^<=/, "≤");
  const type = i.item.explanation?.param?.type;
  const measurement = i.op ? widthChart(i.op, false) : i.measured
    ? `<dl class="native-value">${field(type === "ClearanceError" ? "实际间距" : "实际值", esc(readout(i.measured)) + (/mil/.test(i.measured) ? " mil" : ""), "red")}
      ${field("规则要求", esc(readout(i.rule)) + (/mil/.test(i.rule) ? " mil" : ""))}</dl>` : "";
  const detail = `<section class="section">${focusTitle(i.label, subjectHint(i), !!i.point)}${measurement}
    <dl>${field("规则名称", esc(i.item.ruleName || "未知"), "mono")}
    ${i.op ? field("允许范围", esc(i.rule.replaceAll("mil", "").replace("~", "至")) + " mil") : ""}
    ${i.op ? field("超出上限", "+" + number(i.op.before_mil - i.op.after_mil) + " mil", "red") : ""}
    ${i.row ? field("线段长度", fmt(distance(i.row.slice(3,5), i.row.slice(5,7)) * milMM) + " mm") : ""}
    ${i.point ? field("坐标 (mm)", `${fmt(i.point[0] * milMM, 2)}, ${fmt(i.point[1] * milMM, 2)}`, "mono") : ""}
    ${!i.row ? i.parts.map((p, n) => field("对象 " + (n + 1), esc(p))).join("") : ""}
    ${i.row ? field("图元 ID", `${esc(i.id)}${tool("copy", "复制图元 ID", "copy-id")}`, "mono object-id") : ""}</dl>
    ${!i.point ? `<p class="muted">本项未返回定位坐标。${i.item.errorType === "Netlist Error" ? "PCB 与原理图网表不一致，尚未同步。" : ""}</p>` : ""}
    ${!i.op ? `<details class="raw-detail"><summary>原生违规记录 ${icon("chevron-down", 15)}</summary>${literal(i.item)}</details>` : ""}
    </section>`;
  let verify = "";
  if (board().fix) {
    const [a,b] = board().fix.record.violations;
    verify = group("修复复验", `<div class="delta"><span>PCB DRC</span><div>${a}${icon("arrow-right", 16)}<strong>${b}</strong></div></div>
      <p class="muted">副本重开核验：${a} 段均为 ${i.op.after_mil} mil。</p>
      <button data-action="tab" data-key="fix" class="outline">${icon("git-compare-arrows", 16)}查看修复对比${icon("arrow-right", 15)}</button>`,
      `<span class="verified">${icon("circle-check", 15)}DRC 通过</span>`);
  } else if (board().plan) {
    verify = group("修复计划", `<p>仅生成计划，未写入工程。${board().plan.operations.length} 段候选线宽修改需要审批。</p>
      <button class="outline" data-action="plan">${icon("file-json", 16)}查看计划</button>`, pill("待审批", "amber"));
  }
  return detail + verify + auditInfo(report());
}
function auditInfo(r) {
  const pins = r.pin_check, sch = r.schematic, drc = r.pcb_drc;
  const errors = (sch.by_severity?.error || 0) + (sch.by_severity?.fatalError || 0);
  return group("整板检查", `<dl>
    ${field("原生 PCB DRC", drc.status === "PASS" ? "通过" : drc.violations + " 处违规", drc.status === "PASS" ? "green" : "red")}
    ${field("飞线", drc.ratlines + " 条", drc.ratlines ? "red" : "")}
    ${field("网表引脚匹配", pins.connected ? `${pins.matched_connected} / ${pins.connected}` : "未知")}
    ${field("引脚核对", states[pins.status] || "未知", tones[pins.status] || "amber")}
    ${field("原理图 DRC", !sch.by_severity ? "未知" : errors ? errors + " 错误" : sch.by_severity.warn ? sch.by_severity.warn + " 警告" : "无警告或错误",
      errors ? "red" : !sch.by_severity || sch.by_severity.warn ? "amber" : "")}</dl>
      ${!r.inventory.lines && !r.inventory.arcs ? '<p class="caution">未读到布线。引脚分配一致不等于已经布通。</p>' : ""}
      ${coverageNote(r)}`,
    `<button class="link" data-action="evidence">证据${icon("chevron-right", 14)}</button>`);
}
function coverageNote(r) {
  const sch = r.schematic;
  if (sch.missing_pages?.length) {
    return `<p class="caution">原理图仅返回 ${number(sch.returned_pages)} / ${number(sch.expected_pages)} 页。
      未返回 ${esc(sch.missing_pages.join("、"))}，整板核对结果未知。</p>`;
  }
  if (sch.status === "UNKNOWN") return `<p class="caution">${sch.reason === "no unique linked schematic" ?
    "没有唯一关联的原理图，只报告 PCB 侧结果。" : "原理图读取不完整，不能判定引脚核对通过。"}</p>`;
  if (r.pin_check.status === "UNKNOWN") return '<p class="caution">器件或引脚身份无法完整对应，未判定为通过。</p>';
  if (r.pin_check.status === "REVIEW") {
    const p = r.pin_check;
    const notes = [];
    if (p.pcb_only_pin_keys) {
      const wired = p.pcb_only_connected?.length;
      const detail = wired ? `，其中 ${number(wired)} 个已接网` : wired === 0 ? "，均未接网" : "";
      notes.push(`${number(p.pcb_only_pin_keys)} 个引脚只在 PCB 上出现${detail}`);
    }
    if (p.missing_unassigned?.length) notes.push(`${number(p.missing_unassigned.length)} 个未接网的原理图引脚未在 PCB 上找到`);
    if (notes.length) return `<p class="caution">${notes.join("；")}。</p>`;
  }
  return "";
}
function groupMembers() {
  const entries = activeGroup().members.map(m => ({...m, index: networks.indexOf(m.net)}));
  if (state.tab === "groups") entries.sort((a, b) => (b.length_mm ?? -1) - (a.length_mm ?? -1));
  return entries.map((m, i) => ({...m,
    color: i === 0 ? "#ffe070" : i === entries.length - 1 ? "#58e0ff" : "#65e5b4",
  }));
}
function groupDetail() {
  const g = activeGroup(), members = groupMembers(), pair = state.tab === "pairs";
  const measured = members.filter(m => Number.isFinite(m.length_mm));
  const max = Math.max(0, ...measured.map(m => m.length_mm));
  const complete = g.status === "MEASURED";
  const rows = members.map((m, i) => {
    const bar = max && m.length_mm ? 100 * m.length_mm / max : 0;
    const role = pair ? (i ? "N" : "P") : order(i);
    const action = m.index >= 0 ? `data-action="pair" data-key="${m.index}"` : "disabled";
    return `<button class="group-net" ${action} title="${esc(m.net)}"><span>${role}</span>${swatch(m.color)}
      <strong>${esc(m.net)}</strong><b>${lengthText(m.length_mm)}</b>
      <i style="width:${bar}%"></i></button>`;
  }).join("");
  return `<section class="section">${focusTitle(g.name, "", members.some(m => m.index >= 0))}
      <div class="metric spread"><span>${pair ? "全网长度差" : "全网长度极差"}</span>
        <strong>${complete ? fmt(g.spread_mm) + " <small>mm</small>" : "未知"}</strong></div>
      <dl>${field("有效长度", measured.length + " / " + members.length)}
        ${!pair && complete ? field("最长", lengthText(members[0].length_mm)) +
          field("最短", lengthText(members[members.length - 1].length_mm)) : ""}</dl>
      ${!complete ? '<p class="caution">网络定义、布线或长度数据不完整，无法比较。</p>' : ""}
      ${report().pcb_drc.ratlines ? '<p class="caution">此板仍有飞线，当前长度不代表布通后的结果。</p>' : ""}
      <p class="muted">${pair ? "P/N 按工程定义。" : ""}EDA 全网长度不等于接收端路径，未判定阻抗或时序。</p>
    </section>` + group("成员网络", rows || '<span class="muted">无有效成员</span>', count(members.length));
}
function nativePair(net) {
  return board().drawing.pairs?.find(p => p.positiveNet === net || p.negativeNet === net);
}
function comparison() {
  if (state.compare !== null) return state.compare;
  const net = networks[state.network], pair = nativePair(net);
  const other = pair?.positiveNet === net ? pair?.negativeNet : pair?.positiveNet;
  return other && other !== net && networks.includes(other) ? other : "";
}
function networkComparison(name, net) {
  const pair = nativePair(name), target = comparison(), partner = target ? viewer.data.netMap.get(target) : null;
  const available = Number.isFinite(net.length) && Number.isFinite(partner?.length);
  const groupInfo = (board().drawing.groups || []).filter(g => g.nets?.includes(name));
  const membership = groupInfo.map(g => {
    const values = g.nets.map(n => viewer.data.netMap.get(n)?.length);
    const delta = values.length > 1 && new Set(g.nets).size === g.nets.length &&
      values.every(v => Number.isFinite(v) && v > 0) ? fmt((Math.max(...values) - Math.min(...values)) * milMM) + " mm" : "未知";
    return field("等长组 " + g.name, `${g.nets.length} 网 · 极差 ${delta}`);
  }).join("");
  return group("网络对比", `<select id="partner" aria-label="对照网络">
    <option value="">选择另一条网络</option>${networks.map((other, i) => other === name ? "" :
      `<option value="${i}" ${target === other ? "selected" : ""}>${esc(other)}</option>`).join("")}</select>
    <dl>${partner && available ? field(name, swatch("#ffe070") + fmt(net.length * milMM) + " mm")
      + field(target, swatch("#58e0ff") + fmt(partner.length * milMM) + " mm")
      + field("全网长度差", net.tracks.length && partner.tracks.length && net.length > 0 && partner.length > 0
        ? fmt(Math.abs(net.length - partner.length) * milMM) + " mm" : "未知") : partner ? field("全网长度差", "未知") : ""}
      ${pair ? field("工程差分对", esc(pair.name)) : ""}${membership}</dl>
    ${partner ? '<p class="muted">网络总长来自 EDA，不代表接收端时延或阻抗。</p>' : ""}`);
}
function netDetail() {
  const name = networks[state.network], net = viewer.data.netMap.get(name);
  if (!net) return auditInfo(report());
  const refs = [...new Set(net.pads.map(p => p.ref))];
  const layers = [...new Set(net.tracks.map(l => l[7]))];
  return `<section class="section">${focusTitle(name, `<p class="muted">${net.tracks.length} 段走线 · ${net.vias.length} 过孔</p>`)}
    <dl>${field("网络总长", Number.isFinite(net.length) ? lengthText(net.length * milMM) : "未知")}
    ${field("可见焊盘记录", String(net.pads.length))}${field("走线层", layers.map(id => `<span>${swatch(colorOf(id))}${esc(layerName(id))}</span>`).join(" ") || "无")}
    </dl></section>` + networkComparison(name, net) + auditInfo(report())
    + (refs.length ? group("焊盘所属器件", `<p class="mono refs">${refs.map(esc).join(" · ")}</p>`) : "");
}
function fixDetail() {
  const fix = board().fix, rec = fix.record, op = issues[state.issue].op;
  const delta = rec.diff;
  return `<section class="section">${focusTitle(op.net, `<div class="subject-info">${pill("已重开复验", "green")}<span>${swatch(colorOf(1))}顶层</span></div>`)}
    ${widthChart(op, true)}<dl>${field("图元 ID", `${esc(op.id)}${tool("copy", "复制图元 ID", "copy-id")}`, "mono object-id")}
    ${field("端点与网络", "未改变", "green")}</dl></section>`
    + group("独立复验", `<dl>${field("PCB DRC", rec.violations.join(" → "), "green")}
      ${field("飞线", rec.ratlines.join(" → "))}
      ${field("线宽改动", `${delta.width_changes.length} / ${number(delta.line_count)} 段`)}
      ${field("意外线段变化", String(delta.unexpected_line_ids.length))}
      ${field("顶层重铺", delta.repoured_geometry_changes.map(p => esc(p.net)).join("、") || "无形状变化")}
      ${field("其余铜层", "未变", "green")}${field("原件哈希", "一致", "green")}</dl>
      <button class="outline" data-action="plan">${icon("file-check-2")}查看审批计划</button>`,
      `<span class="verified">${icon("shield-check", 16)}范围一致</span>`)
    + auditInfo(fix.after.report)
    + group("验证边界", "<p>仅验证原生检查与授权改动。未验证 DDR 时序、阻抗或实板功能。</p>");
}
function ddrDetail() {
  const net = signals[state.signal], ddr = report().ddr3l, pair = pairName(net), ref = state.receiver;
  const path = ddr.paths[net], lane = ddr.lanes.find(l => l.group === laneName(net));
  const receiverRows = Object.entries(path.paths_mm).sort((a,b) => pair ?
    ddr.receiver_pair_delta_mm[pair][b[0]] - ddr.receiver_pair_delta_mm[pair][a[0]] : a[0].localeCompare(b[0]));
  const legs = pair ? ["P", "N"].map((side, i) => field(pair + side,
    `${swatch(i ? "#58e0ff" : "#ffe070")}${fmt(ddr.paths[pair + side].paths_mm[ref])} mm`)).join("") :
    field("接收端路径", fmt(path.paths_mm[ref]) + " mm");
  const warn = ddr.warnings.find(w => w.pair === pair);
  return `<section class="section">${focusTitle(net, `<p class="muted">${esc(laneName(net))} · U1 → ${esc(ref)}</p>`)}
    <dl>${legs}${pair ? field("接收端 P/N 差", fmt(ddr.receiver_pair_delta_mm[pair][ref]) + " mm") +
      field("全网 P/N 差", fmt(ddr.net_total_pair_delta_mm[pair]) + " mm") : ""}
    ${lane ? field("组内全网极差", fmt(lane.net_total_range_mm) + " mm") : ""}</dl>
    ${warn ? `<p class="caution">${icon("triangle-alert", 15)}差分对 ${esc(warn.name)} 的 P/N 定义与引脚名相反，不代表物理接反。</p>` : ""}
    </section>` + group("接收端", `<div class="recv-head"><span>器件</span><span>路径 / mm</span><span>${pair ? "P/N 差" : "终点"}</span></div>
      ${receiverRows.map(([target, length], i) => `<button class="receiver ${opt(ref === target)}" data-action="receiver" data-key="${esc(target)}">
        <b>${esc(target)}</b><span>${fmt(length)}</span><span>${pair ? fmt(ddr.receiver_pair_delta_mm[pair][target]) : "DQ"}</span>
        ${pair ? `<i style="width:${100 * ddr.receiver_pair_delta_mm[pair][target] / (ddr.receiver_pair_delta_mm[pair][receiverRows[0][0]] || 1)}%"></i>` : ""}</button>`).join("")}`)
    + group("追踪范围", `<dl>${field("信号网络", signals.length)}${field("接收端路径", ddr.receiver_paths + " / " + ddr.expected_receiver_paths)}
      ${field("差分定义待核对", ddr.warnings.length + " 对", "amber")}</dl>
      <p class="muted">仅计算 XY 走线中心线，不含过孔深度、封装或焊盘内部距离。未进行时序仿真。</p>`);
}

function changeText(obj) {
  if (obj == null) return "无";
  if (typeof obj === "number") return number(obj);
  if (typeof obj !== "object") return String(obj);
  if (Array.isArray(obj) && obj.every(t => Array.isArray(t) && t.length === 2))
    return obj.map(([part, pin]) => String(part).split("@")[0] + "." + pin).join(", ");
  return obj.raw || obj.refdes || JSON.stringify(obj);
}
async function loadCaseImage(item) {
  if (item.image) return item.image;
  if (!db.token || !item.imageKey) throw Error("missing image");
  item.pending ??= fetch(`/api/data/${db.version}/${item.imageKey}`, {headers: {"X-HardwareCI": db.token}})
    .then(async response => {
      if (!response.ok) throw Error("record changed");
      const data = await response.json();
      if (!data.image?.startsWith("iVBOR")) throw Error("invalid image");
      item.image = data.image;
      return item.image;
    }).finally(() => { delete item.pending; });
  return item.pending;
}
function renderCase() {
  const c = regression(), variant = state.variant, item = c[variant];
  const demo = demoActive() && item.r1Focus;
  const actions = Object.entries(variants).map(([key, text]) => `<button data-action="variant" data-key="${key}" aria-pressed="${key === variant}"
    class="${opt(key === variant)}" data-tip="切换被检查的版本：${text}">${text}</button>`).join("");
  const labels = {COMPONENT_VALUE_CHANGED: "数值", COMPONENT_REMOVED: "移除", COMPONENT_ADDED: "新增",
    NET_ENDPOINTS_CHANGED: "端点", NET_PROPERTY_CHANGED: "网络属性", PIN_CONNECTION_CHANGED: "引脚"};
  const changes = c.diff.events.map(e => `<div class="change">
    <span>${esc(labels[e.type] || e.type)}</span><b>${esc(e.object.replace(/@[\w-]+/, ""))}</b>
    <span>${esc(changeText(e.before))}</span>${icon("arrow-right", 14)}<span>${esc(changeText(e.after))}</span></div>`).join("");
  const summary = demoActive() && c.diff.events.find(e => e.type === "COMPONENT_VALUE_CHANGED" && e.refdes === "R1");
  const display = v => v.unit === "ohm" && Number.isFinite(v.si) ? number(v.si / 1000) + " kΩ" : esc(changeText(v));
  const marker = demo && summary && state.focusCase ? `<div class="ref-marker ${variant}" aria-hidden="true">
    <span>R1 · ${display(variant === "bad" ? summary.after : summary.before)}</span></div>` : "";
  const diff = summary ? `<div class="value-diff">
    <h3>${icon("git-compare",18)}R1 阻值变化</h3>
    <div><small>正常版</small><b>${display(summary.before)}</b></div>
    ${icon("arrow-right",18)}<div><small>故障版</small><b class="red">${display(summary.after)}</b></div>
    ${summary.before.si > 0 && Number.isFinite(summary.after.si) ? pill("× " + number(summary.after.si / summary.before.si), "red") : ""}
    </div>` : `<h3>设计差异 <small>正常版 → 故障版</small></h3>${changes}`;
  $("schematic").innerHTML = `<div class="case-heading"><div><h2>${esc(c.title)}</h2><p>${esc(c.detail)}</p></div></div>
    <div class="case-tools"><div class="segment">${actions}</div>
    <span class="grow"></span>${demo ? tool("focus","聚焦电路","sch-content",state.focusCase) : ""}
    ${tool("minus","缩小原理图","sch-out")}${tool("plus","放大原理图","sch-in")}${tool("scan","查看整张原理图","sch-fit")}
      ${tool($("app").classList.contains("expanded") ? "minimize" : "maximize","切换大图","expand")}</div>
    <div id="sheet" class="scroll${demo && state.focusCase ? " circuit-focus" : ""}">
      ${item.image ? `<img id="sheetImage" alt="${esc(c.title + ' ' + variants[variant])} 原生原理图"
        src="data:image/png;base64,${item.image}">${marker}` : '<div class="pending-sheet" role="status">正在读取原理图…</div>'}</div>
    <div class="changes scroll">${diff}</div>`;
  if (item.image) return resizeSheet();
  const slot = $("sheet");
  loadCaseImage(item).then(() => {
    if (slot.isConnected && isCase() && regression()[state.variant] === item) renderCase();
  }).catch(() => {
    if (slot.isConnected) slot.innerHTML = `<div class="pending-sheet" role="alert">原理图读取失败
      <button data-action="reload" class="outline">刷新工作台</button></div>`;
  });
}
function resizeSheet() {
  const sheet = $("sheet"), img = $("sheetImage");
  if (!sheet || !img || sheet.classList.contains("circuit-focus")) return;
  const {clientWidth: w, clientHeight: h, scrollWidth: sw, scrollHeight: sh} = sheet;
  const x = (sheet.scrollLeft + w / 2) / sw, y = (sheet.scrollTop + h / 2) / sh;
  img.style.width = img.style.height = state.schZoom * 100 + "%";
  sheet.scrollLeft = x * sheet.scrollWidth - w / 2;
  sheet.scrollTop = y * sheet.scrollHeight - h / 2;
}
function caseDetail() {
  const c = regression()[state.variant], items = c.report.results;
  const status = c.report.summary.counts;
  const rules = items.slice().sort((a,b) => Number(a.status === "PASS") - Number(b.status === "PASS"))
    .map(row => `<details class="rule" ${row.status !== "PASS" ? "open" : ""}>
      <summary>${led(tones[row.status] || "amber")}<b>${esc(row.rule_id)}</b>${icon("chevron-down", 15)}</summary>
      <p>${esc(row.explanation)}</p>
      ${row.affected?.length ? `<p class="mono">${[...new Set(row.affected.map(key => esc(c.refs[key] || key)))].join(" · ")}</p>` : ""}
      <details><summary>实际值与规则</summary>${literal({observed: row.observed, expected: row.expected})}</details>
    </details>`).join("");
  return `<section class="section">${focusTitle(variants[state.variant], `<p class="muted">${items.length} 条规则 · 原理图与设计约束</p>`, false)}
    ${db.token ? `<button class="outline" data-action="tab" data-key="design">${icon("clipboard-list")}审查设计规则</button>` : ""}
    <div class="rule-counts">${Object.keys(status).filter(s => status[s] || s === "PASS").map(s =>
      pill(`${states[s] || s} ${status[s]}`, tones[s] || "")).join("")}</div></section>${rules}`;
}

function message(text, error = false) {
  clearTimeout(timer);
  $("notice").className = error ? "failed" : "";
  $("notice").hidden = false;
  $("notice").textContent = text;
  timer = setTimeout(() => { $("notice").hidden = true; }, error ? 6500 : 3000);
}
function closePop() {
  if ($("popover").matches(":popover-open")) $("popover").hidePopover();
  $("popover").replaceChildren();
  popAnchor = null;
}
function pop(anchor, contents, alignEnd = false) {
  const p = $("popover");
  if (popAnchor === anchor && p.matches(":popover-open")) { closePop(); return; }
  closePop();
  popAnchor = anchor;
  p.innerHTML = contents;
  p.showPopover();
  const r = anchor.getBoundingClientRect();
  p.style.left = clamp(alignEnd ? r.right - p.offsetWidth : r.left, 8, innerWidth - p.offsetWidth - 8) + "px";
  p.style.top = (r.bottom + p.offsetHeight + 10 > innerHeight ? Math.max(6, r.top - p.offsetHeight - 6) : r.bottom + 6) + "px";
}
function modal(title, contents, size = "") {
  closePop();
  const el = $("dialog");
  el.className = size;
  el.innerHTML = `<div class="modal-head"><h2 id="modalTitle">${esc(title)}</h2>${tool("x", "关闭", "close")}</div>
    <div class="scroll modal-body">${contents}</div>`;
  if (!el.open) el.showModal();
}
function projectPicker(design = false) {
  const items = db.boards.map((b, i) => {
    const r = b.report, fix = b.fix;
    return `<button class="project-row ${opt(!isCase() && !isSheet() && state.board === i)}" data-action="switch" data-design="${design}" data-key="${i}">
      ${icon(b.eda ? "cloud-download" : "circuit-board", 21)}<span><b>${esc(boardLabel(b))}</b>
      ${b.eda ? `<small>${esc(b.eda.title)} · ${esc(stamp(b.eda.stamp))}</small>` : ""}
      <small>${r.copper_layers.length} 层 · ${r.inventory.components} 器件 · ${esc(r.project_sha256.slice(0, 8))}</small></span>
      ${fix ? pill(fix.record.violations.join(" → ") + " 复验", "green") : r.pcb_drc.violations ?
        pill(r.pcb_drc.violations + " 处违规", "red") : pill("DRC 通过", "green")}${icon("chevron-right", 15)}</button>`;
  }).join("");
  const sheets = db.sheets.map((s,i) => `<button class="project-row ${opt(isSheet() && state.sheet.id === s.id)}" data-action="sheet" data-key="${i}">
    ${icon("file-text", 20)}<span><b>${esc(s.title)}</b><small>仅原理图 · ${number(s.components)} 器件 · ${shortId(s.sha)}</small></span>${icon("chevron-right", 15)}</button>`).join("");
  const search = db.boards.length + db.sheets.length > 4 ? `<div class="find board-search"><label>${icon("search", 16)}
    <input type="search" id="boardSearch" aria-label="搜索工程" placeholder="搜索工程、PCB 或哈希" autocomplete="off"></label></div>` : "";
  const open = db.token ? `<button class="outline chooser-open" data-action="open">${icon("folder-open")}打开其他工程</button>` : "";
  modal("选择工程", open + search + items + sheets + (db.suite ? `<button class="project-row ${opt(isCase())}" data-action="tab" data-key="cases">
    ${icon("flask-conical", 20)}<span><b>案例库</b><small>原理图与设计规则 · 正常版 / 故障版</small></span>${icon("chevron-right", 15)}</button>` : "")
    + `<p id="emptySearch" hidden class="muted">没有匹配的工程</p>`);
  $("boardSearch")?.addEventListener("input", e => {
    const rows = [...$("dialog").querySelectorAll(".project-row")], q = e.target.value.trim().toLowerCase();
    for (const [i, row] of rows.entries()) {
      row.hidden = !(row.textContent + " " + (db.boards[i]?.id || db.sheets[i-db.boards.length]?.id || "")).toLowerCase().includes(q);
    }
    $("emptySearch").hidden = rows.some(row => !row.hidden);
    $("dialog").querySelector(".modal-body").scrollTop = 0;
  });
}
function sessionInfo(entry) {
  const {cli, session_close: close, client_mode: mode} = entry.evidence;
  return `<details class="session"><summary>${icon("monitor-check", 16)}
    <span>${esc(entry.path)}<small>${esc(entry.stamp ? stamp(entry.stamp) + " · " : "")}${esc(cli.version)}
    ${mode ? " · " + esc(mode) : ""} · 已关闭</small></span>${icon("chevron-down", 15)}</summary>
    <dl>${field("会话", esc(cli.session_id), "mono")}${field("关闭", esc(close.value.status), "green")}</dl>
    ${entry.eda ? `<h3>嘉立创 EDA 快照</h3><p>${esc(entry.eda.title)} · ${esc(stamp(entry.eda.stamp))}</p>
      <p class="hash">${esc(entry.eda.archive_sha256)}</p><p class="muted">原窗口保留，以上关闭记录仅指检查副本。</p>` : ""}
    <pre>${cli.commands.map(esc).join("\n")}</pre></details>`;
}
function evidence() {
  const design = state.design && lab?.result ? `<details class="raw-detail"><summary>当前设计测试 · ${number(lab.result.report.results.length)} 条规则</summary>
    <p class="mono">design/${esc(lab.result.record.id)}/</p>${literal(lab.result.record)}</details>` : "";
  if (isSheet()) return modal("原理图证据", `<h3>${esc(state.sheet.title)}</h3>
    <p class="hash">${esc(state.sheet.sha)}</p>${sessionInfo(state.sheet)}${design}${literal(state.sheet.drc)}`);
  if (isCase()) {
    const c = regression();
    modal("回归证据", `<h3>${esc(c.title)}</h3>${design}<h3>内置用例</h3>${["good", "bad"].map(k => sessionInfo(c[k]) + literal({
      project_sha256: c[k].report.snapshot_sha256, rules_sha256: c[k].report.rules_sha256,
    })).join("")}<p class="muted">本页为原生原理图与 HardwareCI 设计规则的记录，不代替原生 PCB DRC。</p>`);
    return;
  }
  const b = board(), r = b.report, ref = b.reference;
  const history = b.history.map(sessionInfo).join("");
  const fixedHistory = b.fix ? `<h3>隔离副本 · 复验</h3>
    <p class="hash">${esc(b.fix.after.report.project_sha256)}</p>${b.fix.after.history.map(sessionInfo).join("")}
    <h3>授权改动</h3><p>${esc(b.fix.path)} · 19 段 SDC 顶层线宽调整为 5.9 mil，并重铺顶层。</p>
    ${sessionInfo({path: b.fix.path, evidence: b.fix.record.mutation.evidence, stamp: b.fix.stamp})}` : "";
  const source = ref ? `<p class="source"><a href="https://github.com/${esc(ref.repository)}/tree/${esc(ref.revision)}"
    target="_blank" rel="noopener noreferrer">${esc(ref.repository)} ${icon("external-link", 13)}</a> · ${esc(ref.license)}</p>` : "";
  const d = b.drawing, pins = r.pin_check;
  const sch = r.schematic.drc?.map(item => `<p>${pill(item.type, item.type === "warn" ? "amber" : "red")}
    ${esc(item.rule)} · ${esc([...new Set((item.primitives || []).map(p => String(p.name || "").split("(")[0]))].join(", "))}</p>`).join("");
  const ddr = r.ddr3l;
  modal("运行记录与证据", `<h3>${esc(b.title)}</h3>${source}${design}
    <p class="hash">${esc(r.project_sha256)}</p>${history}${fixedHistory}
    <h3>原生 PCB DRC ${pill(r.pcb_drc.violations + " 处违规", r.pcb_drc.violations ? "red" : "green")}</h3>
    <dl>${Object.entries(r.pcb_drc.by_category).map(([type, n]) => field(cats[type] || type, number(n))).join("")}
      ${field("飞线", number(r.pcb_drc.ratlines))}</dl>
    <h3>原理图与引脚</h3>${coverageNote(r)}
    ${sch ? `<details class="raw-detail"><summary>原理图 DRC 明细 · ${r.schematic.drc.length} 条 ${icon("chevron-down",15)}</summary>${sch}</details>`
      : `<p>${r.schematic.by_severity ? "无原理图违规" : "未知"}</p>`}
    <dl>${field("引脚状态", esc(states[pins.status] || "未知"))}
      ${field("原理图页数", number(r.schematic.pages?.length ?? r.schematic.returned_pages))}
      ${field("原理图已连接", number(pins.connected))}
      ${field("连接匹配", number(pins.matched_connected))}
      ${field("仅 PCB 存在的引脚键", number(pins.pcb_only_pin_keys))}
      ${field("缺少的未分配引脚", pins.missing_unassigned?.map(p => esc(p.slice(1).join("."))).join(", ") || (pins.missing_unassigned ? "无" : "未知"))}</dl>
    ${pins.mismatches?.length ? `<details class="raw-detail"><summary>引脚不匹配 · ${pins.mismatches.length} 处 ${icon("chevron-down",15)}</summary>${literal(pins.mismatches)}</details>` : ""}
    ${pins.reason ? `<p class="muted">${esc(pins.reason)}</p>` : ""}
    ${ddr ? `<h3>DDR3L · ${esc(ddr.status)}</h3><p>${esc(ddr.reason || (ddr.warnings?.length ?
      ddr.warnings.map(w => w.pair).join("、") + " 的差分对元数据极性顺序待核对。" : "未见极性定义警告。"))}</p>` : ""}
    <h3>视图覆盖范围</h3><p>走线、圆弧、过孔和已提取的焊盘；不含阻焊和完整丝印。显示几何不参与 DRC 判定。</p>
    <dl>${field("焊盘坐标 / 原生记录", `${d.pads.reduce((sum, p) => sum + p[1].length, 0)} / ${number(pins.pad_records)}`)}
    ${field("板框记录", d.outline.length)}
    ${field("铺铜区域记录", d.copper?.length || 0)}
    ${field("飞线几何 / 总数", `${d.rats?.items.length ?? 0} / ${r.pcb_drc.ratlines}`)}
    ${d.missing.length ? field("几何不完整", esc(d.missing.join("、")), "amber") : ""}
    ${viewer.data.detached ? field("板框与布线分离", "按走线范围显示", "amber") : ""}</dl>
    <p class="muted">时间为本机报告文件时间。原生 DRC 不是信号完整性、上电、训练或量产验收。</p>`, "wide");
}
function plan() {
  const b = board();
  modal("线宽修复计划", `<p>${b.fix ? "历史审批对应的隔离副本已复验。" : "仅为候选计划，尚未执行。"} 工作台不写入工程。</p>
    <h3>计划 SHA-256</h3><p class="hash">${esc(b.plan.plan_sha256)}</p>
    <button data-action="save-plan" class="outline">${icon("download")}导出 plan.json</button>
    <h3>${b.plan.operations.length} 段顶层走线</h3>${b.plan.operations.map(op =>
      `<div class="plan-op"><b>${esc(op.net)}</b><span>${esc(op.id)}</span><strong>${op.before_mil} → ${op.after_mil} mil</strong></div>`).join("")}`, "wide");
}
function exportsMenu() {
  const choices = [["file-json", isCase() ? "内置用例报告" : "原生检查报告", "report"]];
  const design = state.design && lab?.result ? [["report", "设计测试报告", "file-json"], ["yaml", "已批准规则", "file-text"],
    ["plan", "规则修复计划", "clipboard-list"], ...(lab.result.diff ? [["diff", "基线差异", "git-compare"]] : [])]
    .map(([key, name, sym]) => labButton(key, name, sym, "")).join("") + "<hr>" : "";
  if (isSheet()) return design + `<button data-action="lab-drc">${icon("file-json",16)}原理图 DRC</button>`
    + (state.sheet.image ? `<button data-action="lab-image">${icon("image",16)}原理图 PNG</button>` : "");
  if (!isCase() && issues.length) choices.push(["file-text", "全部违规 CSV", "violations"]);
  if (!isCase() && (report().signal_groups?.groups.length || report().signal_groups?.pairs.length))
    choices.push(["route", "高速网络 CSV", "signals"]);
  if (!isCase() && board().fix) choices.push(["file-check-2","复验报告","after"], ["git-compare","修复差异","repair"]);
  if (!isCase() && board().plan) choices.push(["clipboard-list", "审批计划", "plan"]);
  if (isCase()) choices.push(["git-compare", "设计差异", "diff"]);
  choices.push(["image", isCase() ? "原理图 PNG" : "画布 PNG", "png"]);
  return design + choices.map(([sym, name, key]) => `<button data-action="save-${key}">${icon(sym, 16)}${name}</button>`).join("");
}
function tableExport(key) {
  const r = report(), project = [r.project_sha256, r.pcb.name, r.pcb.uuid];
  const rows = [["工程 SHA-256", "PCB", "PCB UUID"]];
  if (key === "violations") {
    rows[0].push("编号", "违规类型", "对象", "层", "实际值", "规则要求", "规则名", "X (mm)", "Y (mm)", "对象明细");
    for (const i of issues) rows.push([...project, i.index + 1, i.title, i.label, i.layer ? layerName(i.layer) : "",
      i.measured, i.rule, i.item.ruleName, ...(i.point ? i.point.map(n => Number(fmt(n * milMM, 6))) : ["",""]), i.parts.join(" ; ")]);
  } else {
    rows[0].push("类型", "名称", "网络", "全网长度 (mm)", "组内极差 (mm)", "测量状态");
    for (const k of ["groups", "pairs"]) for (const group of r.signal_groups[k]) {
      for (const m of group.members.length ? group.members : [{}])
        rows.push([...project, names[k], group.name, m.net, m.length_mm, group.spread_mm, group.status]);
    }
  }
  const cell = v => {
    if (typeof v === "number") return String(v);
    const s = String(v ?? "");
    // Never let a net name or description be interpreted as a spreadsheet formula.
    return '"' + (/^\s*[=+@-]/.test(s) ? "'" : "") + s.replaceAll('"', '""') + '"';
  };
  return "\ufeff" + rows.map(row => row.map(cell).join(",")).join("\r\n") + "\r\n";
}
function boardPng() {
  const source = $("board"), canvas = document.createElement("canvas");
  canvas.width = source.width; canvas.height = source.height;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#101c23"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(source, 0, 0);
  if (viewer.mode === "split") {
    ctx.fillStyle = "#ffffffc4"; ctx.fillRect(Math.round(canvas.width * viewer.split), 0, 2, canvas.height);
    ctx.scale(viewer.ratio, viewer.ratio);
    ctx.font = "bold 13px sans-serif";
    const w = viewer.w;
    for (const [i, label] of [...document.querySelectorAll(".diff-ends span")].entries()) {
      const width = ctx.measureText(label.textContent).width + 18;
      const x = i ? w - width - 12 : 12;
      ctx.fillStyle = "#101c23ee"; ctx.fillRect(x, 12, width, 29);
      ctx.fillStyle = i ? "#74e5b9" : "#ffa59c";
      ctx.fillText(label.textContent, x + 9, 31);
    }
  }
  return canvas.toDataURL("image/png");
}
async function exportFile(key) {
  const a = document.createElement("a"), b = board(), c = isCase() ? regression() : null;
  const stem = c ? c.name + "-" + state.variant : "pcb-" + b.report.project_sha256.slice(0, 8) + "-" + b.report.pcb.uuid;
  if (key === "png") {
    try {
      a.href = c ? "data:image/png;base64," + await loadCaseImage(c[state.variant]) : boardPng();
    } catch { return message("无法导出原图，请刷新后重试。", true); }
    a.download = stem + ".png";
  } else if (key === "violations" || key === "signals") {
    a.href = URL.createObjectURL(new Blob([tableExport(key)], {type: "text/csv;charset=utf-8"}));
    a.download = stem + "-" + key + ".csv";
  } else {
    const payload = {report: c ? c[state.variant].report : b.report, plan: b?.plan,
      after: b?.fix?.after.report, repair: b?.fix?.record, diff: c?.diff}[key];
    a.href = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], {type: "application/json"}));
    a.download = stem + "-" + key + ".json";
  }
  a.click();
  if (a.href.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

let lastImport = db.recent;
function openDialog(error) {
  if (state.busy) return runDialog();
  const recent = lastImport;
  modal("打开工程", `${edaButton()}${recent ? `<button class="project-row eda-recent" data-action="eda-resume">
      ${icon("history", 17)}<span><b>${esc(recent.title)}</b>
      <small>${recent.options ? "最近导入" : "仅工程包"} · ${recent.file ? "本机" : "EDA"} · ${esc(stamp(recent.stamp))}</small></span>${icon("chevron-right", 15)}</button>` : ""}
    <div class="local-label">本机文件</div>
    <div class="drop-target">${icon("folder-open", 35)}
    <h3>拖入工程文件或文件夹</h3>
    <p>.eprj2 文件、.epro2 工程包或含 .eprj3 的完整文件夹</p>
    <div><button class="primary" data-action="pick-file">选择文件</button>
      <button class="outline" data-action="pick-folder">选择文件夹</button></div>
    </div>${error ? `<p class="red">${esc(error)}</p>` : ""}
    <p class="muted">${icon("lock-keyhole", 14)} 本机文件限 256 MiB。请先关闭正在编辑的 .eprj2 数据库。</p>
    <p class="muted">.epro2 自动在本机展开，无需切换 EDA 模式或新建云工程。</p>
    <p class="eda-hint ${db.edaAvailable ? "muted" : "amber"}">${edaHint()}</p>
    ${hasDemo() ? guideButton("demo", "不导入，先试用 R1 示例", "flask-conical") : ""}`);
}
async function readEntry(entry, prefix, result) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    result.push([prefix + file.name, file]);
    return;
  }
  const reader = entry.createReader();
  for (;;) {
    const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
    if (!entries.length) break;
    for (const child of entries) {
      if (child.isDirectory && !prefix && !["pcb", "sch", "panel"].includes(child.name)) continue;
      await readEntry(child, prefix + (child.isDirectory ? child.name + "/" : ""), result);
    }
  }
}
async function importFiles(items, folder) {
  if (!db.token || state.busy) return;
  const set = items.filter(([path]) => folder
    ? /^([^/]+\.eprj3|hardwareci-constraints\.json|(pcb|sch|panel)\/.*\.(epcb2|esch2|epan2|ecfg))$/i.test(path)
    : /\.(eprj2|epro2|eprj3)$/i.test(path));
  const projects = set.filter(([name]) => !name.includes("/") && /\.(eprj2|eprj3|epro2)$/i.test(name));
  if (projects.length !== 1) return openDialog("请一次选择一个 .eprj2、.epro2 文件，或直接包含 .eprj3 的工程文件夹。");
  if (/\.eprj3$/i.test(projects[0][0]) && !set.some(([name]) => /\.(epcb2|esch2)$/i.test(name)))
    return openDialog(".eprj3 只是索引。请拖入它所在的工程文件夹，包含 pcb、sch 等子目录。");
  if (set.reduce((s, [, f]) => s + f.size, 0) > 256 * 1024 * 1024 || set.length > 4096)
    return openDialog("工程超过 256 MiB 或 4096 个文件。");
  const header = JSON.stringify(set.map(([name, f]) => [name, f.size])) + "\n";
  const packet = new Blob([header, ...set.map(e => e[1])], {type: "application/octet-stream"});
  state.busy = projects[0][0];
  headerBusy("读取工程", state.busy);
  try {
    const response = await fetch("/api/project", {method: "POST", headers: {"X-HardwareCI": db.token},
      body: packet});
    if (!response.ok) throw Error(response.status === 409 ? "本机已有检查任务，请稍后再试。" : "本机服务拒绝了文件，请重新选择。");
    const job = await response.json();
    activeJob = job.id;
    await updateJob(undefined, job);
  } catch (e) {
    state.busy = false; header();
    openDialog(e.message);
  }
}
let cachedLayout;
function showLayout(target, node) {
  node.replaceChildren();
  node.hidden = !target?.layout;
  if (node.hidden) return;
  const key = target.sha + ":" + target.pcb;
  node.innerHTML = '<canvas width="900" height="310" aria-label="本机走线与器件位置预览"></canvas><small>读取本机板图…</small>';
  const canvas = node.firstElementChild;
  if (cachedLayout?.key !== key) {
    cachedLayout = {key, data: fetch("/api/layout/" + target.id + "/" + target.sha,
      {headers: {"X-HardwareCI": db.token}}).then(r => r.status === 200 ? r.json() : null).catch(() => null)};
  }
  cachedLayout.data.then(data => {
    if (!canvas.isConnected) return;
    if (!data) { node.hidden = true; return; }
    const {LINE: lines, COMPONENT: parts, VIA: vias} = data;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const include = (x, y) => {
      x0 = Math.min(x0, x); x1 = Math.max(x1, x);
      y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    };
    for (const [x, y, u, v] of lines) { include(x, y); include(u, v); }
    for (const [x, y] of [...parts, ...vias]) include(x, y);
    const ctx = canvas.getContext("2d"), {width, height} = canvas;
    const s = Math.min((width - 32) / Math.max(1, x1-x0), (height - 32) / Math.max(1, y1-y0));
    ctx.setTransform(s, 0, 0, -s, width/2 - s*(x0+x1)/2, height/2 + s*(y0+y1)/2);
    ctx.lineCap = "round";
    for (const [x, y, u, v, layer, w] of lines) {
      ctx.strokeStyle = layer === 1 ? "#ee876b" : layer === 2 ? "#70bef5" : "#67c89c";
      ctx.lineWidth = Math.max(1.15/s, Math.min(w, 12/s));
      ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(u,v); ctx.stroke();
    }
    ctx.fillStyle = "#ffe19a";
    for (const [x,y] of vias) ctx.fillRect(x-1/s,y-1/s,2/s,2/s);
    ctx.fillStyle = "#f0f9ee";
    for (const [x,y] of parts) ctx.fillRect(x-2/s,y-2/s,4/s,4/s);
    node.lastElementChild.textContent = "本机预览 · 直线、过孔和器件位置 · 非检查结果";
  });
}
function headerBusy(title, text, target) {
  header();
  modal(title, `<p class="job-status busy" role="status">${icon("refresh-ccw")} <span id="phase">${esc(text)}</span></p>
    <div class="layout-preview" id="liveLayout" hidden></div>
    <p class="muted">${edaBusy ? "只读访问，不切换或关闭你的 EDA 窗口。" : "正在读取隔离副本，未改动原工程。"}</p>`);
  if (target !== undefined) showLayout(db.targets[target], $("liveLayout"));
}
let activeJob = "";
function runDialog(only, archiveId) {
  if (state.busy) {
    return headerBusy("正在处理", state.busy);
  }
  const i = db.targets.findIndex(t => isSheet() ? t.kind === "schematic" && t.sha === state.sheet.sha
    : isCase() ? t.kind === "examples"
    : t.sha === report()?.project_sha256 && (t.pcb === report()?.pcb.uuid || ["reference", "index"].includes(t.kind)));
  if (!only && i < 0 && (board() || isSheet()) && !isCase()) {
    return openDialog("当前记录没有关联的工程，请重新从 EDA 导入或选择本机文件。");
  }
  const selectedTarget = only ? (only.find(id => db.targets[id].kind === "batch") ?? only[0]) : Math.max(0, i);
  const items = db.targets.filter(t => !only || only.includes(t.id));
  const singleSource = only && items[0]?.source;
  const local = only && lastImport?.file && lastImport.options.includes(selectedTarget) ? lastImport : null;
  const options = items.map(t => {
    const meta = t.kind === "reference" ? "从 GitHub 获取" : t.kind === "examples" ? "原理图及规则"
      : (t.source ? "快照 " : "本机 ") + t.sha.slice(0, 8);
    const name = singleSource?.title || local?.title;
    const label = name ? t.title.replace(name + " · ", "") : t.title + " · " + meta;
    return `<option value="${t.id}" ${t.id === selectedTarget ? "selected" : ""}>${esc(label)}</option>`;
  });
  modal("运行检查", `${singleSource || local ? `<h3 class="eda-title">${esc((singleSource || local).title)}</h3>` : ""}
    <label class="target">检查对象<select id="target">${options.join("")}</select></label>
    <div id="snapshotMatch"></div><div class="layout-preview" id="openLayout" hidden></div>
    <div id="scope"></div><div class="modal-actions"><button data-action="close">取消</button>
    <button id="start" class="primary" data-action="start">${icon("play", 15)}开始检查</button></div>`);
  const explain = () => {
    const t = db.targets[Number($("target").value)];
    showLayout(t, $("openLayout"));
    const desc = t.kind === "reference" ? "从 GitHub 获取 xiangfeng681-lang/h618-devboard 固定版本并核验哈希。CC BY-NC-SA 4.0，仅限非商用。"
      : t.kind === "examples" ? "重新提取 10 组、共 20 份原理图快照，运行设计规则和语义差异对照。"
      : t.kind === "index" ? "在本机隔离目录读取文档清单。"
      : t.kind === "schematic" ? "仅提取原理图、器件属性、网表及原生原理图 DRC。没有可检查的 PCB，不计为 PCB 通过。"
      : t.kind === "batch" ? "逐块运行原生 PCB DRC、飞线统计和引脚核对。没有关联原理图的板会标为核对未知。"
      : "在独立副本上执行嘉立创原生 PCB DRC，核对原理图、网络和焊盘。";
    $("scope").innerHTML = `${t.source ? `<div class="eda-summary">
        ${icon("cloud-download", 17)}<span>EDA 快照 · ${esc(stamp(t.source.stamp))}
          <small>工程包 ${esc(t.source.archive_sha256.slice(0, 8))} · 检查副本 ${esc(t.sha.slice(0, 8))}</small></span>
        ${archiveId ? edaArchiveButton(archiveId) : ""}</div>
        <p class="muted">${t.source.pages} 页原理图 · ${t.source.pcbs} 个 PCB 文档。云端有新修改时请重新导入。</p>` : ""}
      ${local ? `<div class="eda-summary">${icon("folder-open", 17)}<span>已导入 · ${esc(local.file)}
        <small>${local.pcbs ? `${local.pages} 页原理图 · ${local.pcbs} 个 PCB 文档 · ` : ""}检查副本 ${esc(t.sha.slice(0, 8))}</small></span></div>` : ""}
      <p>${desc}</p>
      ${t.skipped ? `<p class="caution">索引中另有 ${t.skipped} 个空 PCB，未纳入检查，不计为通过。</p>` : ""}
      ${only && items.filter(x => x.kind === "pcb").length > 16 ? '<p class="muted">此工程超过 16 块 PCB，请逐块检查。</p>' : ""}
      <p class="muted">检查需要嘉立创 EDA 专业版桌面端。不会执行修复或创建云工程。</p>
      ${db.edaAvailable ? "" : `<p class="eda-hint amber">${edaHint()}</p>`}`;
    const existing = t.kind === "schematic" ? db.sheets.findIndex(s => s.sha === t.sha && s.uuid === t.pcb)
      : canDesign && t.kind === "pcb" ? db.boards.findIndex(b =>
      b.id === t.sha + ":" + t.pcb && b.report.pin_check.status !== "UNKNOWN") : -1;
    const known = t.kind === "schematic" ? db.sheets[existing] : db.boards[existing];
    $("snapshotMatch").innerHTML = existing < 0 ? "" : `<div class="reuse">
      <p>工程与文档指纹一致 · 已核验于 ${esc(stamp(known.stamp))}</p>
      <button class="primary" data-action="${t.kind === "schematic" ? "sheet" : "reuse"}" data-key="${existing}">${icon("clipboard-list")}使用已有快照做设计测试</button></div>`;
    $("start").className = existing >= 0 ? "outline" : "primary";
    $("start").innerHTML = icon("play", 15) + (existing >= 0 ? "完整重检" : t.kind === "reference" ? "获取并检查" : t.kind === "index" ? "读取清单" : "开始检查");
  };
  $("target").addEventListener("change", explain);
  explain();
}
async function jobRequest(target, revision) {
  const request = {headers: {"X-HardwareCI": db.token}};
  if (activeJob) request.headers["X-HardwareCI-Job"] = activeJob;
  if (Number.isInteger(revision)) request.headers["X-HardwareCI-Revision"] = String(revision);
  if (target !== undefined) {
    request.method = "POST";
    request.headers["Content-Type"] = "application/json";
    request.body = JSON.stringify({target});
  }
  const reply = await fetch("/api/job", request);
  if (reply.status === 409) throw Error("已有任务正在进行，请稍后重试。");
  if (!reply.ok) throw Error("本机检查服务不可用，请刷新页面。");
  return reply.json();
}
async function updateJob(target, received, revision) {
  clearTimeout(pollTimer);
  try {
    const job = received || await jobRequest(target, revision);
    if (activeJob && !received && target === undefined && activeJob !== job.id) {
      activeJob = "";
      edaBusy = state.busy = false;
      sessionStorage.removeItem("hardwareci-active");
      header();
      if ($("phase")) modal("任务状态已变更", "<p>请刷新页面或重新选择工程。</p>");
      return;
    }
    if (job.state === "running") {
      if (job.kind === "eda" && !received && activeJob !== job.id) return;
      edaBusy = job.kind === "eda";
      activeJob = job.id;
      sessionStorage.setItem("hardwareci-active", job.id);
      const seconds = Number.isFinite(job.started) ? Math.max(0, Math.floor(Date.now() / 1000 - job.started)) : 0;
      const phase = job.phase || (job.kind === "index" ? "读取工程目录" : job.kind === "examples" ? "设计回归" : "");
      const text = (job.total > 1 ? `${job.step} / ${job.total} · ` : "") + job.title +
        (phase ? `\n${phase}` : "") + ` · ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
      const busy = Boolean(state.busy);
      state.busy = text;
      if (!busy) header();
      if (target !== undefined || (!busy && edaBusy)) headerBusy(edaBusy ? "嘉立创 EDA" : "正在检查", text, target);
      if ($("phase")) $("phase").textContent = text;
      pollTimer = setTimeout(() => updateJob(undefined, undefined, job.revision),
        Number.isInteger(job.revision) ? 10 : 450);
    } else if (activeJob === job.id || target !== undefined) {
      const hiddenEda = edaBusy && !$("dialog").open && received === undefined;
      edaBusy = state.busy = false;
      activeJob = "";
      sessionStorage.removeItem("hardwareci-active");
      header();
      if (job.state === "ready") {
        db.targets = job.choices;
        lastImport = {...job.recent, id: job.kind === "eda" ? job.id : undefined};
      }
      if (job.kind === "eda") {
        if (job.state === "downloaded") lastImport = {...job.source, download: job};
        if (hiddenEda) {
          if (job.state === "error") return message("未完成 EDA 导入，请重新选择工程。", true);
          if (job.source) message("工程快照已就绪，可在「打开工程」中继续。");
          return;
        }
        if (job.state === "sources") return edaDialog(job);
        if (job.state === "downloaded") return edaDownloaded(job);
        if (job.state === "error") return edaError(job.error);
      }
      if (job.kind === "repair") return repairFinished(job);
      if (job.state === "ready") {
        runDialog(job.options, lastImport.id);
      }
      if (job.state === "error" && job.kind === "index") openDialog(job.error);
      else if (job.state === "error") modal("检查未完成", `<p class="red">${esc(job.error)}</p>
        ${db.boards.length || db.suite ? "<p>仍显示上一次完整记录。</p>" : ""}
        ${lastImport?.options ? `<div class="modal-actions"><button data-action="open">${icon("folder-open", 16)}打开工程</button></div>` : ""}`);
      if (job.state === "done") {
        sessionStorage.setItem("hardwareci-run", JSON.stringify(job));
        location.reload();
      }
    }
  } catch (exc) {
    edaBusy = state.busy = false; header();
    if ($("start")) $("start").disabled = false;
    modal("服务暂不可用", exc.message?.startsWith("已有任务") ? "<p>已有任务正在进行，请稍后重试。</p>" : "<p>无法确认检查状态，请刷新本机工作台。</p>");
  }
}

function step(direction) {
  const list = state.rows;
  if (!list.length) return;
  const at = list.indexOf(selected());
  const next = at < 0 ? 0 : (at + direction + list.length) % list.length;
  choose(list[next], true, state.pane === "detail");
}
function expand() {
  $("app").classList.toggle("expanded");
  if (isSheet()) renderWorksheet();
  else if (isCase()) renderCase();
  else {
    viewer.measure(); drawTools();
  }
}
function showLayerChoices() {
  const open = popAnchor?.dataset.action === "layers";
  drawTools();
  if (open) pop($("viewTools").querySelector(".layers"), layersMenu());
}
function action(el) {
  const {action: name, key} = el.dataset, index = Number(key);
  if (name.startsWith("guide-") && db.token) return guideAction(el, name.slice(6), key);
  if (name.startsWith("mcp-") && db.mcp) return mcpAction(el, name.slice(4), key);
  if (name.startsWith("lab-")) return designAction(el, name.slice(4), key);
  if (name.startsWith("save-")) { closePop(); exportFile(name.slice(5)); return; }
  if (name === "tab" || name === "switch") $("dialog").close();
  switch (name) {
    case "close": return $("dialog").close();
    case "open": return openDialog();
    case "eda": return edaRequest("list");
    case "eda-resume": return lastImport.options ? runDialog(lastImport.options, lastImport.id) : edaDownloaded(lastImport.download);
    case "eda-browse": return edaRequest("browse", key);
    case "eda-lookup": return edaRequest("lookup", key, $("edaSearch").value.trim());
    case "eda-pick": return edaPick(el);
    case "eda-import": return edaRequest("import", key);
    case "eda-save": return edaSave(el);
    case "pick-file": $("projectFile").click(); break;
    case "pick-folder": $("projectFolder").click(); break;
    case "projects": return projectPicker();
    case "reload": return location.reload();
    case "switch": return openView(index, "issues", el.dataset.design === "true");
    case "sheet": $("dialog").close(); return openWorksheet(index);
    case "reuse": $("dialog").close(); return openView(index, "issues", true);
    case "tab":
      if (key === "design") return startDesign();
      if (key === "cases" || board()?.deferred || isSheet()) return openView(state.board, key);
      return switchTab(key);
    case "channel": return switchTab(key);
    case "cases": return openView(state.board, "cases");
    case "issues": return switchTab("issues", false);
    case "nets": return switchTab("nets", false);
    case "pair": state.network = index; switchTab("nets"); return mobile("detail");
    case "mobile": return mobile(key);
    case "evidence": return evidence();
    case "notices": return modal("无法载入的记录", db.notices.map(n => `<p>${esc(n)}</p>`).join(""));
    case "export": return pop(el, exportsMenu(), true);
    case "plan": return plan();
    case "copy-id":
      return navigator.clipboard.writeText(issues[state.issue].id).then(() => message("已复制图元 ID"), () => message("复制失败", true));
    case "run": return runDialog();
    case "start": el.disabled = true; return updateJob(Number($("target").value));
    case "choose": return choose(index);
    case "prev": return step(-1);
    case "next": return step(1);
    case "filter": return pop(el, filterMenu(), true);
    case "reset": clearSearch(); renderList(true); return detail();
    case "pick-filter": {
      state.filter = ["", ...new Set(listRows().map(r => r.group))][index];
      closePop(); listHead(); renderList(false);
      if (state.rows.length && !state.rows.includes(selected())) choose(state.rows[0], false, false);
      else detail();
      break;
    }
    case "layers": return pop(el, layersMenu());
    case "layer":
      if (viewer.layers.has(index) && viewer.layers.size === 1) return message("至少保留一个铜层");
      if (viewer.layers.has(index)) viewer.layers.delete(index);
      else viewer.layers.add(index);
      return showLayerChoices();
    case "solo": viewer.layers = new Set([index]); return showLayerChoices();
    case "all": viewer.layers = new Set(orderedLayers().map(l => l.id)); return showLayerChoices();
    case "labels": case "pads": case "vias": case "dim": case "markers": case "showRats": case "showCopper":
      viewer[name] = !viewer[name]; return showLayerChoices();
    case "fit": return viewer.fit();
    case "focus":
      viewer.focus(); return drawTools();
    case "in": return viewer.zoom(1.4);
    case "out": return viewer.zoom(1 / 1.4);
    case "expand": return expand();
    case "comparison": viewer.mode = key; return drawTools();
    case "receiver": state.receiver = key; return selectCurrent(true);
    case "variant":
      state.variant = key; renderCase(); detail(); footer();
      if (state.design) return startDesign();
      return;
    case "sch-content":
      state.focusCase = !state.focusCase; state.schZoom = 1;
      return renderCase();
    case "sch-in": case "sch-out": case "sch-fit":
      if ($("sheet")?.classList.contains("circuit-focus")) {
        state.focusCase = false;
        state.schZoom = name === "sch-in" ? 2 : 1;
        renderCase();
        $("sheet").scrollTop = $("sheet").scrollHeight * 0.32 - $("sheet").clientHeight / 2;
        return;
      }
      state.schZoom = name === "sch-fit" ? 1 : clamp(state.schZoom * (name === "sch-in" ? 1.4 : 1 / 1.4), 1, 9);
      return resizeSheet();
  }
}

document.addEventListener("change", e => {
  if (e.target.id === "partner") {
    state.compare = e.target.value === "" ? "" : networks[Number(e.target.value)];
    selectCurrent(true);
  }
});
$("dialog").addEventListener("close", () => {
  if (!$("dialog").open) $("dialog").replaceChildren();
});
document.addEventListener("click", e => {
  $("tip").hidden = true;
  const el = e.target.closest("[data-action]");
  if (!$("popover").contains(e.target) && popAnchor !== el) closePop();
  if (el) action(el);
  if (e.target === $("dialog")) {
    const r = e.target.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) $("dialog").close();
  }
});
function showHint(e) {
  const target = e.target.closest("[data-tip]");
  const tip = $("tip");
  tip.hidden = true;
  if (!target || popAnchor || $("dialog").open) return;
  tip.textContent = target.dataset.tip; tip.hidden = false;
  const r = target.getBoundingClientRect();
  tip.style.left = clamp(r.left + r.width / 2 - tip.offsetWidth / 2, 5, innerWidth - tip.offsetWidth - 5) + "px";
  tip.style.top = Math.max(5, r.bottom + tip.offsetHeight + 8 > innerHeight ? r.top - tip.offsetHeight - 7 : r.bottom + 7) + "px";
}
document.addEventListener("pointerover", e => { if (e.pointerType === "mouse") showHint(e); });
document.addEventListener("focusin", e => { if (e.target.matches(":focus-visible")) showHint(e); });
document.addEventListener("focusout", () => { $("tip").hidden = true; });
document.addEventListener("pointerout", e => {
  if (!e.relatedTarget || !e.target.closest("[data-tip]")?.contains(e.relatedTarget)) $("tip").hidden = true;
});
document.addEventListener("keydown", e => {
  if ($("dialog").open || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "Escape") {
    $("tip").hidden = true;
    if (popAnchor) closePop();
    else if ($("app").classList.contains("expanded")) expand();
    return;
  }
  if (e.target.matches("input,select,textarea,[role=slider]") || state.design || !$("listHead").childElementCount) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); step(e.key === "ArrowDown" ? 1 : -1);
  }
  if (e.key === "/" && $("search")) { e.preventDefault(); $("search").focus(); }
  if (!isCase() && ["+", "=", "-"].includes(e.key)) viewer.zoom(e.key === "-" ? 1 / 1.4 : 1.4);
  if (!isCase() && e.key === "0") viewer.fit();
});
window.addEventListener("resize", closePop);
for (const id of ["projectFile", "projectFolder"]) {
  $(id).addEventListener("change", e => {
    const folder = id === "projectFolder";
    const items = Array.from(e.target.files, f => [folder ? f.webkitRelativePath.split("/").slice(1).join("/") : f.name, f]);
    e.target.value = "";
    if (items.length) importFiles(items, folder);
  });
}
window.addEventListener("dragover", e => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  if (db.token && !state.busy) $("dropOverlay").hidden = false;
});
window.addEventListener("dragleave", e => { if (!e.relatedTarget) $("dropOverlay").hidden = true; });
window.addEventListener("drop", async e => {
  e.preventDefault();
  $("dropOverlay").hidden = true;
  if (!db.token) return message("本文件为只读报告。新检查需在本机工作台中运行。");
  if (state.busy) return message("已有任务正在运行。");
  const entries = Array.from(e.dataTransfer.items, item => item.webkitGetAsEntry?.()).filter(Boolean);
  const files = Array.from(e.dataTransfer.files);
  if (entries.length > 1 || files.length > 1) return openDialog("请一次拖入一个工程文件或工程文件夹。");
  const items = [], folder = entries[0]?.isDirectory;
  try {
    if (folder) await readEntry(entries[0], "", items);
    else if (files.length) items.push([files[0].name, files[0]]);
    else return;
    await importFiles(items, folder);
  } catch {
    openDialog("无法读取该工程，请使用文件选择器重试。");
  }
});
$("handle").innerHTML = icon("chevrons-up-down", 17);
$("handle").addEventListener("pointerdown", e => e.currentTarget.setPointerCapture(e.pointerId));
$("handle").addEventListener("pointermove", e => {
  if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
  const rect = $("board").getBoundingClientRect();
  moveDivider((e.clientX - rect.left) / rect.width);
});
$("handle").addEventListener("keydown", e => {
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") moveDivider(viewer.split + (e.key === "ArrowLeft" ? -0.02 : 0.02));
});

async function start() {
  let completed;
  const landing = !location.hash;
  const importing = location.hash === "#import";
  if (db.token) {
    try {
      activeJob = sessionStorage.getItem("hardwareci-active") || "";
      completed = JSON.parse(sessionStorage.getItem("hardwareci-run"));
      sessionStorage.removeItem("hardwareci-run");
    } catch {}
  }
  if (db.token && importing && !activeJob && !completed) openDialog();
  const q = new URLSearchParams(location.hash.slice(1));
  const sheet = completed?.sheet || (!completed && q.get("sheet"));
  const recentSheet = db.targets[db.recent?.options?.[0]];
  const match = db.sheets.findIndex(s => s.id === sheet || (landing && !completed && s.sha === recentSheet?.sha));
  if (match >= 0 || (!db.boards.length && !db.suite && db.sheets.length)) {
    await openWorksheet(Math.max(0, match));
  } else if (db.boards.length || db.suite) {
    const recent = db.targets[db.recent?.options?.[0]];
    const lastBoard = db.boards.find(b => b.id === recent?.sha + ":" + recent?.pcb);
    const key = completed?.board || q.get("board") || (landing && lastBoard?.id);
    const active = db.boards.findIndex(b => b.id === key || (key && b.fix?.after.id === key));
    const design = canDesign && (landing || importing || q.has("mcp") || q.get("tab") === "design" || completed?.board);
    const wantCase = db.suite && !completed?.board && (completed?.suite || !db.boards.length
      || q.get("tab") === "cases" || (design && (q.has("case") || (!key && !q.has("board")))));
    const page = wantCase ? "cases" : completed?.board || design ? "issues" : q.get("tab") || "issues";
    if (wantCase) state.variant = q.get("variant") === "good" ? "good" : "bad";
    const example = q.get("case") || (design ? "02-resistor-regression" : "");
    if (!await openView(Math.max(0, active), page, design && (!key || active >= 0), example)) return;
    if (completed?.board && board().fix?.after.id === completed.board) {
      switchTab("fix"); viewer.mode = "after"; drawTools();
    }
    if (!completed && key && active < 0) message("指定的记录不存在，已打开首条完整记录。", true);
  }
  if (!db.suite && !db.boards.length && !db.sheets.length) {
    header();
    $("desk").hidden = true;
    $("empty").hidden = false;
    $("empty").innerHTML = `${icon("circuit-board", 52)}<h2>没有完整的检查记录</h2>
      ${db.token ? `<button data-action="open" class="primary">${icon("folder-open")}打开工程</button>` : ""}`;
  }
  if (db.token) updateJob();
  if (db.token && landing && !db.boards.length && !db.sheets.length && !completed && !activeJob) {
    const first = db.targets.find(t => ["pcb","schematic","index"].includes(t.kind));
    if (first) runDialog(db.targets.filter(t => t.sha === first.sha).map(t => t.id));
  }
  if (completed?.results?.length > 1 || completed?.failures?.length) {
    const source = board()?.eda?.title;
    const items = completed.results.map(row => {
      const index = db.boards.findIndex(b => b.id === row.board);
      if (index < 0) return "";
      return `<button class="project-row" data-action="switch" data-key="${index}">${icon("circuit-board")}
        <span><b>${esc(source ? boardLabel(db.boards[index]) : row.title)}</b><small>${number(row.ratlines)} 条飞线 · 引脚状态：${states[row.pins] || "未知"}</small></span>
        ${pill(row.drc ? row.drc + " 处违规" : "DRC 通过", row.drc ? "red" : "green")}</button>`;
    }).join("");
    const failed = completed.failures.map(f => `<p class="red">${esc(f.title)}：${esc(f.reason)}</p>`).join("");
    modal("多板检查结果", (source ? `<h3 class="eda-title">${esc(source)}</h3>` : "") + items + failed);
  } else if (completed) message(completed.sheet ? "原理图提取完成 · 未执行 PCB DRC" :
    completed.suite ? "10 组回归检查完成" : "检查完成 · 原生 PCB DRC " + number(completed.drc) + " 处违规");
  if (db.mcp) startMcp(q.get("mcp"));
}
window.addEventListener("hashchange", () => { if (db.token) start(); });
start();
