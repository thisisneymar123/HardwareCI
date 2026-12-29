// The board and suite viewers remain live while a design test is being reviewed.
let lab;
const designs = new Map();
const isDirect = item => item.channel.startsWith("chat:");
const labTarget = () => isSheet() ? state.sheet.id : isCase() ? "case:" + regression().name + ":" + state.variant : board().id;
const labCurrent = item => state.design && lab === item && item.target === labTarget();
const labOpt = (value, text, selected) => `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(text)}</option>`;
const labButton = (action, name, symbol, cls = "outline", key = "") =>
  `<button type="button" class="${cls}" data-action="lab-${action}" data-key="${esc(key)}">${icon(symbol, 16)}${esc(name)}</button>`;
const shortId = hash => esc(hash?.slice(0, 10));
const labOrigins = {manual: "手动规则", codex: "Codex · 工作台对话", mcp: "MCP · Agent", "external-agent": "外部 Agent · 手动转交", "imported-candidate": "导入的候选", history: "已存版本", reference: "内置规则"};
const labTypes = {component_value:"器件值", pin_connected_to:"引脚连接", passive_between:"无源器件路径", nets_distinct:"网络隔离",
  native_drc:"原理图 DRC", differential_pair:"差分对", length_match:"长度匹配", ddr_byte_lane:"DDR 字节组", impedance:"阻抗约束"};
const labTitle = rule => rule.type === "passive_between" ?
  (rule.component_kind === "resistor" ? "跨网电阻" : "跨网电容") : labTypes[rule.type] || rule.type;

async function designRequest(item, action, fields = {}) {
  const response = await fetch("/api/design", {method: "POST",
    headers: {"X-HardwareCI": db.token, "Content-Type": "application/json"},
    body: JSON.stringify({version: db.version, target: item.target, action, ...fields})});
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) throw Error(body?.error || (response.status === 409 ? "已有任务运行中。" : "无法读取当前版本，请刷新。"));
  return body;
}

async function startDesign() {
  if (!db.token) return;
  if (!isCase() && !isSheet() && board()?.deferred) return openView(state.board, "issues", true);
  if (!isCase() && !isSheet() && state.tab !== "issues") switchTab("issues", false);
  closePop();
  state.design = true;
  $("designEditor").inert = $("designResults").inert = false;
  $("desk").classList.add("design-mode");
  $("left").setAttribute("aria-label", "设计要求");
  $("right").setAttribute("aria-label", "设计测试与修复");
  const query = new URLSearchParams({tab: "design"});
  if (isSheet()) {
    query.set("sheet", state.sheet.id);
  } else if (isCase()) {
    query.set("case", regression().name);
    query.set("variant", state.variant);
  } else {
    query.set("board", board().id);
    viewer.select(null, false);
    viewer.measure(); viewer.fit();
  }
  history.replaceState(null, "", "#" + query);
  header();
  footer();
  mobile("list");
  const target = labTarget();
  if (designs.has(target)) {
    lab = designs.get(target);
    $("designEditor").inert = $("designResults").inert = Boolean(lab.working);
    return renderLab();
  }
  const item = lab = {target, mode: isCase() ? "reference" : "agent", channel: db.mcp ? "mcp" : "agent",
    prompt: "", raw: "", ref: "", value: "", tab: "review"};
  $("journey").hidden = true;
  $("designEditor").innerHTML = `<h2 class="lab-head">${icon("clipboard-list")}读取设计快照</h2>`;
  $("designResults").replaceChildren();
  try {
    const context = await designRequest(item, "describe");
    if (!labCurrent(item)) return;
    item.context = context;
    if (context.codex) item.channel = "chat:codex";
    item.base = isSheet() ? null : context.baselines[0]?.target || null;
    item.ref = context.values[0]?.ref || "";
    const last = context.history.find(v => v.target === target);
    if (last) {
      try {
        const record = await designRequest(item, "record", {run: last.id});
        if (!labCurrent(item)) return;
        item.result = record; item.tab = "results"; item.base = record.record.approval.baseline;
      } catch { /* An older extraction can still supply a rule version for fresh review. */ }
    }
    if (!labCurrent(item)) return;
    if (designs.size >= 8) {
      const free = [...designs.values()].find(entry => !mcpEditing(entry));
      if (free) designs.delete(free.target);
    }
    designs.set(target, item);
    renderLab();
  } catch (err) {
    if (!labCurrent(item)) return;
    $("designEditor").innerHTML = `<h2 class="lab-head">${icon("circle-alert")}设计测试不可用</h2>
      <section class="section"><p class="amber">${esc(err.message)}</p>
      <button class="outline" data-action="open">${icon("folder-open")}重新导入</button></section>`;
    $("designResults").innerHTML = nativeSummary();
  }
}

function nativeSummary() {
  if (isSheet()) {
    const drc = state.sheet.drc;
    return group("原生检查", `<dl>${field("原理图 DRC", pill(states[drc.status] || "未知", tones[drc.status] || "amber"))}
      ${field("PCB DRC", "未执行")}</dl><details><summary>原理图检查证据</summary>${literal(drc)}</details>`);
  }
  if (isCase()) {
    const c = regression()[state.variant];
    const drc = c.report.results.find(r => r.type === "native_drc");
    return group("原理图快照", `<dl>${field("当前版本", esc(variants[state.variant]))}
      ${field("原生 DRC", pill(states[drc?.status] || "未知", tones[drc?.status] || "amber"))}
      ${field("器件 / 网络", number(c.components) + " / " + number(c.nets))}</dl>`,
      guideTip("什么是原生 DRC？", "嘉立创 EDA 对原理图的电气规则检查。通过不代表器件值符合设计要求，也不表示 PCB 合格。"));
  }
  const r = report(), pins = r.pin_check, d = r.pcb_drc, severities = r.schematic.by_severity;
  return group("原生检查", `<dl>${field("PCB DRC", pill(d.violations + " 处违规", d.violations ? "red" : "green"))}
    ${field("飞线", number(d.ratlines))}
    ${field("原理图 DRC", severities ? `${number((severities.error || 0) + (severities.fatalError || 0))} 错误 · ${number(severities.warn || 0)} 警告` : pill("未知", "amber"))}
    ${field("引脚一致性", pill(states[pins.status] || "未知", tones[pins.status] || "amber"))}
    ${pins.connected ? field("已连接引脚匹配", number(pins.matched_connected) + " / " + number(pins.connected)) : ""}</dl>
    <button class="link" data-action="tab" data-key="issues">查看 PCB 证据 ${icon("arrow-up-right", 14)}</button>`,
    guideTip("原生检查怎么看？", "PCB DRC 记录布局布线是否违反设计规则，飞线是尚未接通的连接。引脚一致性还要对照原理图网表。未知或待核对都不表示通过。"));
}

function labInputs(item) {
  if (item.mode === "reference") {
    const rows = regression()[state.variant].report.results;
    const list = rows.map(r => `<li><b>${esc(labTitle({...r.expected, type:r.type}))}</b>
      <span>${esc(labRuleText({...r.expected, type:r.type}))}</span></li>`);
    const extra = list.length <= 3 ? "" : `<details><summary>另有 ${list.length - 3} 条规则</summary>
      <ol class="rule-menu" start="4">${list.slice(3).join("")}</ol></details>`;
    return `<ol class="rule-menu">${list.slice(0, 3).join("")}</ol>${extra}
      ${labButton("reference", "预览 " + rows.length + " 条规则", "eye", item.draft ? "outline" : "primary")}
      <p class="muted">${icon("lock-keyhole",14)}仅使用本机快照，无需连接 EDA 或 AI。</p>`;
  }
  if (item.mode === "agent") {
    if (item.handoff && item.handoff.run === item.result?.record.id) {
      return `<h3>${icon("link-2")} MCP · Agent ${pill("已确认", "green")}</h3>
        <p class="mcp-request">${esc(item.handoff.requirement)}</p>
        <p class="muted">请求编号 · ${shortId(item.handoff.request_id)}</p>
        ${labButton("new", "新建设计要求", "clipboard-list", "primary")}`;
    }
    const providers = Object.entries(item.context.models).map(([k, v]) => labOpt("chat:" + k, k + " · " + v, item.channel)).join("");
    const channels = `<select id="labChannel" aria-label="对话方式">
      ${item.context.codex ? labOpt("chat:codex", "Codex · 工作台直聊", item.channel) : ""}${providers}
      ${db.mcp ? labOpt("mcp", "MCP · 外部对话", item.channel) : ""}
      ${labOpt("agent", "手动转交 · 粘贴 JSON", item.channel)}</select>`;
    if (isDirect(item)) return chatInputs(item, channels);
    const mcp = item.channel === "mcp";
    return `<label>对话方式${channels}</label>
      ${item.context.codex || providers ? "" : '<p class="muted">未找到 Codex CLI。工作台直聊需安装 CLI，用 ChatGPT 登录后刷新。</p>'}
      <div class="lab-line"><label for="labPrompt">设计要求</label>
        ${demoActive() ? guideButton("fill","填入示例","clipboard-list") : ""}</div>
      <textarea id="labPrompt" rows="4" maxlength="2000" placeholder="例如：R1 应为 4.7 kΩ">${esc(item.prompt)}</textarea>
      ${mcp ? guideButton("copy", "复制给 AI 的提问", "copy", "primary") +
        `<p class="muted">${icon("lock-keyhole", 14)}只复制文字，不发送工程。粘贴到已接入 MCP 的对话，再回这里审核。</p>` +
        guideButton("inbox","查看 MCP 请求","link-2") :
        labButton("prepare", "预览请求", "eye", "primary") +
        `<p class="muted">${icon("lock-keyhole", 14)}${item.channel === "agent" ? "需要手动把请求发给 AI，再粘贴它返回的 JSON。" : "确认发送前，内容仅保留在本机。"}</p>`}`;
  }
  if (item.mode === "value") {
    const values = item.context.values;
    if (!values.length) return '<p class="muted">当前快照没有可确认类型的电阻或电容。</p>';
    return `<label>器件 · 当前值<select id="labRef">${values.map(v =>
      labOpt(v.ref, v.ref + " · " + (v.raw || "值未知"), item.ref)).join("")}</select></label>
      <label>要求值<input id="labValue" autocomplete="off" maxlength="64" placeholder="${values.find(v => v.ref === item.ref)?.kind === "capacitor" ? "例如 100nF" : "例如 4.7kΩ"}" value="${esc(item.value)}"></label>
      ${labButton("value", "预览器件值规则", "eye", "primary")}
      <p class="muted">要求值是设计目标，不会写入器件。</p>`;
  }
  return `<div class="lab-line"><label for="labRaw">YAML / JSON</label>${labButton("file", "导入文件", "upload", "link")}</div>
    <textarea id="labRaw" rows="9" class="mono" spellcheck="false" placeholder="schema_version: 1&#10;rules:" maxlength="65536">${esc(item.raw)}</textarea>
    ${labButton("validate", "校验候选", "file-check-2", "primary")}`;
}

function renderLab() {
  const d = lab.context;
  if (!d) return;
  const modes = [...(isCase() ? [["reference", "内置", "本案例已准备好的设计规则"]] : []),
    ["agent", "AI 对话", "请 AI 把一句话转成候选规则"], ["value", "器件值", "直接核对电阻或电容，不需要 AI"], ["file", "文件", "导入 YAML 或 JSON 规则"]];
  const baseline = d.baselines.map(b => labOpt(b.target,
    isCase() ? b.name : (b.name.includes("T") ? stamp(b.name) : b.name) + " · " + b.sha.slice(0, 8) + (b.title ? " · " + b.title : ""), lab.base)).join("");
  const cases = isCase() ? `<label>${publishedCase() ? "公开案例" : "回归案例"}<select id="labCase">${db.suite.cases.map((c, i) => {
    const id = Object.keys(db.publicCases || {}).find(k => db.publicCases[k] === c.name);
    return labOpt(i, (id ? id + " · " : "") + c.title, state.test);
  }).join("")}</select></label>` : "";
  const history = d.history.map(v => `<div class="version-row">
    <button class="version-name" data-action="lab-history" data-key="${esc(v.id)}" data-tip="作为候选重新审核">${icon("history")}
      <span>${esc(stamp(v.stamp))} · ${number(v.count)} 条<small>${shortId(v.sha)} · ${isCase() ? esc(variants[v.target.split(":").at(-1)]) : shortId(v.project)}</small></span></button>
    ${v.target === lab.target ? labButton("record", "记录", "eye", "link", v.id) : ""}</div>`).join("");
  $("designEditor").innerHTML = `<h2 class="lab-head">${icon("clipboard-list",18)}选择规则<span class="grow"></span>
      ${isCase() ? pill("检查 · " + variants[state.variant], "blue") : `<small data-tip="工程指纹">${shortId(d.sha)}</small>`}</h2>
    <div class="lab-inputs">${cases}
      <div class="segment mode-select" role="group" aria-label="规则来源">${modes.map(([id, label, help]) => `<button data-action="lab-mode" data-key="${id}" data-tip="${help}"
        aria-pressed="${lab.mode === id}" class="${opt(lab.mode === id)}">${label}</button>`).join("")}</div>
      ${labInputs(lab)}
    </div>
    <div class="lab-inputs lab-base"><div class="lab-line"><label for="labBase">对照版本</label>
      ${guideTip("对照版本是什么？", "用同一套规则再检查另一个版本，比较哪些要求由通过变成了失败。选择不比较时，只检查当前版本。")}</div>
      <select id="labBase" ${baseline ? "" : "disabled"}>
      ${labOpt("", baseline ? "不比较" : "暂无同板历史版本", lab.base || "")}${baseline}</select>
      ${baseline && lab.base ? labButton("compare", "比较版本", "git-compare", "link") : ""}
    </div>
    ${history ? `<div class="lab-history"><h3>规则版本${count(d.history.length)}</h3>${history}</div>` : ""}`;
  const bind = (id, key, event, refresh = false) => {
    $(id)?.addEventListener(event, e => {
      lab[key] = e.target.value || (key === "base" ? null : "");
      invalidateLab();
      if (refresh) renderLab();
      if (key === "ref") {
        $("labValue").placeholder = lab.context.values.find(v => v.ref === lab.ref)?.kind === "capacitor" ? "例如 100nF" : "例如 4.7kΩ";
        labLocate({component: lab.ref});
      }
    });
  };
  if ($("chatSend")) bindChat(lab);
  else bind("labPrompt", "prompt", "input");
  $("labChannel")?.addEventListener("change", e => {
    clearTimeout(lab.chat?.timer);
    lab.chat = null;
    lab.channel = e.target.value;
    invalidateLab(); renderLab();
  });
  bind("labRaw", "raw", "input"); bind("labValue", "value", "input");
  bind("labRef", "ref", "change"); bind("labBase", "base", "change", true);
  $("labCase")?.addEventListener("change", e => {
    choose(Number(e.target.value), false, false);
    startDesign();
  });
  renderLabRight();
}

function invalidateLab() {
  lab.request = lab.draft = lab.result = lab.diff = lab.error = null;
  lab.copied = false;
  lab.tab = "review";
  renderLabRight();
}

function labLocate(rule) {
  if (isCase()) return;
  const ref = rule.component || rule.anchors?.[0]?.component;
  if (isSheet()) {
    state.table = true; state.partSearch = ref || rule.net || rule.nets?.[0] || "";
    return renderWorksheet();
  }
  const c = ref && board().drawing.components.find(row => row[0] === ref);
  const nets = [...(rule.nets || []), ...(rule.dqs || []), ...(rule.net ? [rule.net] : [])];
  const paths = nets.map((net, i) => ({net, color: i % 2 ? "#58e0ff" : "#ffe070"}));
  if (c) {
    const pads = board().drawing.pads.find(row => row[0] === ref)?.[1] || [];
    const pad = rule.pin && pads.find(p => String(p[0]) === rule.pin);
    viewer.select({point: pad ? pad.slice(2, 4) : c.slice(1, 3), layer: c[3], paths, ref, label: pad ? ref + "." + rule.pin : ref}, true);
  } else if (paths.length) viewer.select({paths}, true);
  else message("当前规则没有可定位的 PCB 对象。");
}

function labRuleText(rule) {
  const value = rule.value;
  const amount = n => {
    const units = value.unit === "ohm" ? [[1e6, "MΩ"], [1e3, "kΩ"], [1, "Ω"]] :
      [[1, "F"], [1e-3, "mF"], [1e-6, "µF"], [1e-9, "nF"], [1e-12, "pF"]];
    const [scale, unit] = units.find(([s]) => n >= s) || units.at(-1);
    return Number((n / scale).toPrecision(12)) + " " + unit;
  };
  const range = !value ? "" : value.equals != null ? amount(value.equals) :
    value.min != null && value.max != null ? amount(value.min) + " 至 " + amount(value.max) :
    value.min != null ? "≥ " + amount(value.min) : "≤ " + amount(value.max);
  const nets = rule.nets?.join(" ↔ ");
  const anchors = rule.anchors?.map(a => a.component + "." + a.pin + (a.net ? " → " + a.net : "")).join(" · ");
  switch (rule.type) {
    case "component_value": return rule.component + " · " + range;
    case "pin_connected_to": return rule.component + "." + rule.pin + " → " + rule.net;
    case "passive_between": return nets + " · 至少 " + (rule.min_count || 1) + " 个" + (range ? " · " + range : "");
    case "native_drc": return rule.allow_warnings ? "允许警告，不允许错误" : "不允许错误或警告";
    case "nets_distinct": return anchors + " · 网络互不相连";
    case "differential_pair": return nets + " · " + anchors;
    case "ddr_byte_lane": return nets + " · DQS " + rule.dqs.join(" ↔ ") + " · 最大长度差 " + rule.max_skew_mm + " mm";
    case "length_match": return nets + " · 最大长度差 " + rule.max_skew_mm + " mm" +
      (rule.min_length_mm != null ? " · 长度 ≥ " + rule.min_length_mm + " mm" : "") +
      (rule.max_length_mm != null ? " · 长度 ≤ " + rule.max_length_mm + " mm" : "");
    case "impedance": return nets + " · " + rule.target_ohm + " ± " + rule.tolerance_ohm + " Ω";
    default: return JSON.stringify(rule);
  }
}

function ruleRows(rows, candidate = false) {
  const entries = rows.map((r, i) => ({r, i}));
  if (!candidate) entries.sort((a,b) => Number(a.r.status === "PASS") - Number(b.r.status === "PASS"));
  return entries.map(({r, i}) => {
    const rule = candidate ? r : {...r.expected, type: r.type};
    const actual = r.observed?.value_raw != null ? "实测 " + r.observed.value_raw + " · " : "";
    const locate = !isCase() && (rule.component || rule.nets || rule.anchors || rule.net)
      ? labButton("locate", "定位", "locate-fixed", "link", i) : "";
    const previous = lab.result?.baseline?.results.find(b => b.rule_id === r.rule_id);
    const status = candidate ? pill("待确认", "") : pill(states[r.status] || r.status, tones[r.status] || "");
    return `<section class="lab-rule ${!candidate && r.status === "FAIL" ? "rule-fail" : ""}">
      <div class="lab-line"><strong>${esc(labTitle(rule))}</strong>${status}</div>
      <p class="rule-expect">${esc(labRuleText(rule))}</p>
      ${!candidate ? `<p class="${r.status === "FAIL" ? "red" : "muted"}">${esc(actual + r.explanation)}</p>` : ""}
      ${previous && previous.status !== r.status ? `<p class="muted">对照 ${esc(states[previous.status])} → 当前 ${esc(states[r.status])}</p>` : ""}
      <div class="lab-line"><details><summary>${candidate ? "完整规则" : "判定证据"} <span class="rule-id">${esc(candidate ? r.id : r.rule_id)}</span></summary>${literal(r)}</details>${locate}</div>
    </section>`;
  }).join("");
}

function labPreview() {
  const req = lab.request, draft = lab.draft;
  if (req) {
    const copy = req.channel === "agent";
    return `<div class="lab-inputs">
      <h3>${copy ? "转交给 Agent" : "模型请求"}${pill("尚未发送","amber")}</h3>
      <p>${copy ? "请求仅含规则格式、设计要求和匹配的目标。" : esc(req.channel + " · " + req.model)}</p>
      <label>完整请求<textarea readonly id="labRequest" class="mono" rows="8">${esc(req.request)}</textarea></label>
      ${copy ? `${labButton("copy", "复制请求", "copy")}
        <label>Agent 返回的 JSON<textarea id="labReply" class="mono" rows="6" placeholder='{"schema_version":1,"rules":[...]}' maxlength="65536" spellcheck="false">${esc(lab.reply || "")}</textarea></label>
        ${labButton("response", "校验候选", "file-check-2", "primary")}` :
        `<label class="lab-check"><input type="checkbox" id="labConsent">同意发送以上内容到 ${esc(req.channel)}。本次模型调用可能计费。</label>
        ${labButton("generate", "确认发送一次", "arrow-up-right", "primary")}`}
      ${labButton("discard", "取消请求", "x", "link")}
    </div>`;
  }
  if (draft) {
    const info = draft.review;
    return `<div class="lab-inputs lab-checklist"><h3>审核 ${number(draft.candidate.rules.length)} 条规则 ${pill("待确认","amber")}</h3>
      <p>${esc(labOrigins[info.origin.provider] || info.origin.provider)} ${esc(info.origin.model || "")} · 严格模式</p>
      <p class="muted">检查 ${isCase() ? variants[state.variant] : esc(isSheet() ? state.sheet.title : boardLabel(board()))} · ${shortId(info.project_sha256)}
        ${info.baseline ? " / 对照 " + esc(lab.context.baselines.find(b => b.target === info.baseline)?.name || "") + " · " + shortId(info.baseline_project_sha256) : " / 不比较"}</p>
      <details><summary>完整 YAML 与审批指纹</summary><pre>${esc(draft.yaml)}</pre>${literal({...info, review_sha256:draft.review_sha256})}</details>
      </div>${ruleRows(draft.candidate.rules, true)}
      <div class="lab-inputs lab-checklist"><details><summary>规则 SHA-256 · ${shortId(info.rules_sha256)}</summary><code>${esc(info.rules_sha256)}</code></details>
        ${labButton("edit", "编辑为手动规则", "file-text", "link")}
      </div>`;
  }
  if (lab.result) return `<div class="lab-inputs"><h3>规则版本${pill("已批准","green")}</h3>
    <pre>${esc(lab.result.yaml)}</pre><code>${esc(lab.result.report.rules_sha256)}</code>
    ${labButton("history","重新审核","history","outline",lab.result.record.id)}
    </div>${nativeSummary()}`;
  const mcp = lab.mode === "agent" && lab.channel === "mcp";
  const next = {reference: demoActive() ? "先预览内置规则，核对 R1 的目标阻值和上拉范围，再确认运行。" : "先预览内置规则，核对目标和对照版本，再确认运行。",
    agent: isDirect(lab) ? "可以直接问问题或提出检查要求。AI 的回复不是检查结论，生成的规则会在这里等你确认。"
      : mcp ? "直接在已接入 MCP 的 AI 对话中提问，或复制左侧文字。工程分享和规则运行都需要你确认。" : "写清位号、网络和目标值，预览请求。候选规则需要你审核后才会运行。",
    value: "选择器件，填写期望的电阻或电容值，再预览规则。", file: "选择规则文件或粘贴内容，通过校验后在这里确认。"};
  return `<div class="lab-inputs next-action">
    <h3>${icon(mcp ? "link-2" : "clipboard-list",18)}${mcp && lab.copied ? "已复制，等待 AI 请求" : "下一步"} ${pill("未运行", "")}</h3>
    <p>${next[lab.mode]}</p>
    ${mcp ? guideButton("inbox", "查看 MCP 请求", "link-2", "outline") : ""}
    ${!isCase() && lab.mode === "agent" && lab.context.values.length ? labButton("mode", "不用 AI，直接核对器件值", "ruler", "link", "value") : ""}
    </div>${nativeSummary()}<div class="lab-inputs lab-meta"><h3>检查依据</h3>
    <dl>${field("原理图页", number(lab.context.pages))}${field("嘉立创 EDA", esc(lab.context.client))}
      ${field("快照指纹", shortId(lab.context.sha), "mono")}</dl>
    ${isCase() ? `<button data-action="tab" data-key="cases" class="link">查看归档报告 ${icon("arrow-up-right", 14)}</button>` : ""}</div>`;
}

function labReport() {
  const r = lab.result, summary = r.report.summary;
  const code = summary.exit_code, text = ["通过", "未通过", "证据不足"][code];
  const info = r.record.approval.origin;
  const counts = (name, report) => `<div class="lab-counts"><span>${name}</span>${
    Object.entries(report.summary.counts).filter(([,n]) => n).map(([s,n]) =>
      pill(states[s] + " " + n, tones[s] || "")).join("")}</div>`;
  const compare = isCase() && r.baseline ? variants[lab.base?.split(":").at(-1)] : null;
  return `<div class="lab-inputs report-summary"><h3>设计测试 ${pill(text, ["green","red","amber"][code])}</h3>
    <div class="lab-summary">${r.baseline ? counts(compare || "对照", r.baseline) : ""}${counts(isCase() ? variants[state.variant] : "当前", r.report)}</div>
    ${code === 2 ? '<p class="amber">证据不足不能视为通过，请核对各条判定证据。</p>' : ""}
    <p class="muted">${esc(stamp(r.record.stamp))} · ${esc(labOrigins[info.provider] || info.provider)} ${esc(info.model || "")}</p>
    <div class="lab-line">${labButton("yaml", "rules.yaml", "download", "link")}${labButton("report", "报告 JSON", "download", "link")}</div>
    <details><summary>规则版本与批准记录</summary><pre>${esc(r.yaml)}</pre>${literal(r.record)}</details>
    ${r.plan.operations.length ? labButton("panel", r.repair ? "查看副本复验" : "预览修复计划", "shield-check", "outline", "repair") : ""}
    </div>${ruleRows(r.report.results)}${nativeSummary()}`;
}

function labComparison() {
  const diff = lab.result?.diff || lab.diff;
  const titles = {COMPONENT_VALUE_CHANGED:"器件值", COMPONENT_ADDED:"增加器件", COMPONENT_REMOVED:"移除器件",
    PIN_CONNECTION_CHANGED:"引脚网络", NET_ENDPOINTS_CHANGED:"网络端点", NET_PROPERTY_CHANGED:"网络属性",
    NET_RENAMED:"网络改名", COVERAGE_CHANGED:"覆盖变化", AMBIGUOUS_MATCH:"匹配歧义"};
  const rows = diff.events.slice(0, 120).map(e => `<section class="lab-rule">
    <h3>${esc(titles[e.type] || e.type)}<span>${esc(e.refdes || e.object)}</span></h3>
    <p>${esc(changeText(e.before))} → ${esc(changeText(e.after))}</p>
    <details><summary>事件详情</summary>${literal(e)}</details></section>`).join("");
  return `<div class="lab-inputs">
    <h3>语义比较 ${diff.comparable ? count(diff.events.length) : pill("不可比较", "amber")}</h3>
    <dl>${field("基线",shortId(diff.base_project_sha256),"mono")}${field("当前",shortId(diff.head_project_sha256),"mono")}</dl>
    ${!diff.comparable ? '<p class="amber">图页覆盖或器件身份无法对齐。</p>' :
      !rows ? '<p>已核验的器件、连接及可比较属性没有变化。</p>' : ""}
    ${diff.events.length > 120 ? '<p class="muted">当前显示前 120 项。</p>' : ""}
    ${labButton("diff", "导出完整差异", "download", "link")}</div>${rows}`;
}

function labPlan() {
  const {plan, repair_ticket, record, repair} = lab.result;
  const op = plan.operations[0];
  if (!op) {
    const blocked = lab.result.report.summary.blocking;
    return group("修复计划", `<p>${blocked ? "没有满足安全条件的自动修复操作。仅支持唯一、可改值且不绑定固定料号的通用电阻。" :
      "本组规则没有需要修复的失败项。"}</p><p class="muted">未写入工程。</p>${labButton("plan","导出计划","download","link")}`);
  }
  return `<div class="lab-inputs">
    <h3>原理图修复 ${pill(repair?.status || "仅预览", repair?.status === "VERIFIED_FIX" ? "green" : "amber")}</h3>
    <div class="lab-change">${esc(op.target.refdes)} · ${esc(op.precondition.value_raw)} ${icon("arrow-right")} ${esc(op.new_value.raw)}</div>
    <p>关联失败规则：${esc(op.linked_rule_ids.join("、"))}</p>
    <p>源工程 SHA-256</p><code>${esc(plan.base_project_hash)}</code>
    <p>计划 SHA-256</p><code>${esc(plan.plan_sha256)}</code>
    <details><summary>目标、前置条件与预期差异</summary>${literal(plan)}</details>
    ${labButton("plan", "导出计划", "download", "link")}
    ${repair ? `<p>${repair.source_unchanged ? "原件指纹一致" : "原件未核实"} · 仅原理图，不代表 PCB 或生产放行。</p>
      <p class="mono">design/${esc(record.id)}/repair/</p>${literal(repair)}` :
      repair_ticket ? labButton("permission", "审核副本写入", "shield-check", "outline") :
      '<p class="muted">未写入。历史记录不携带写入权限，仅本次审核的受支持用例可申请修改隔离副本。</p>'}
    </div>`;
}

function renderLabRight() {
  journey();
  const tabs = [["review", lab.request ? "请求" : "审核", "查看候选规则和审批信息"], ["results","结果","确认运行后查看每条要求是否满足"],
    ["diff","差异","对比两个版本的器件与连接变化"], ["repair","修复预览","先查看计划，不会写入工程"]];
  const html = lab.tab === "results" ? labReport() : lab.tab === "diff" ? labComparison() : lab.tab === "repair" ? labPlan() : labPreview();
  $("designResults").innerHTML = `<div class="lab-tabs">${tabs.map(([key, label, help]) => {
    const ready = key === "review" || (key === "diff" ? lab.base : lab.result);
    return `<button data-action="lab-panel" data-key="${key}" data-tip="${ready ? help : key === "diff" ? "需要先选择对照版本" : "确认并运行规则后可用"}"
      class="${opt(lab.tab === key)}" aria-pressed="${lab.tab === key}" ${ready ? "" : "disabled"}>${label}</button>`;
  }).join("")}</div>
  <div class="scroll" id="labDocument">${lab.error ? `<p class="lab-error" role="alert">${esc(lab.error)}</p>` : ""}${html}</div>
  ${lab.tab === "review" && lab.draft ? `<div class="approval-foot">
    <small>${icon("lock-keyhole", 13)}保存规则和测试记录，不改工程</small>
    ${labButton("approve", "确认规则并运行", "play", "primary")}</div>` : ""}`;
  $("labReply")?.addEventListener("input", e => {lab.reply = e.target.value;});
  bindConsent("labConsent", "generate");
}

function bindConsent(id, name) {
  if (!$(id)) return;
  const button = document.querySelector(`[data-action="lab-${name}"]`);
  button.disabled = true;
  $(id).addEventListener("change", e => { button.disabled = !e.target.checked; });
}

function labExport(key) {
  const result = lab.result;
  const data = {yaml: result?.yaml, plan: result?.plan, report: result?.report, diff: result?.diff || lab.diff}[key];
  if (!data) return;
  const yaml = key === "yaml";
  const a = document.createElement("a");
  a.download = yaml ? "rules.yaml" : key + ".json";
  a.href = URL.createObjectURL(new Blob([yaml ? data : JSON.stringify(data, null, 2)],
    {type: yaml ? "text/yaml;charset=utf-8" : "application/json"}));
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function designAction(el, action, key) {
  const item = lab;
  if (isSheet() && action === "sheet-view") {
    state.table = !state.table; state.partSearch = "";
    return renderWorksheet();
  }
  if (isSheet() && ["drc","image"].includes(action)) {
    closePop();
    const a = document.createElement("a");
    a.download = action === "drc" ? "schematic-drc.json" : "sheet.png";
    a.href = action === "drc" ? URL.createObjectURL(new Blob([JSON.stringify(state.sheet.drc,null,2)], {type:"application/json"}))
      : "data:image/png;base64," + state.sheet.image;
    a.click();
    if (action === "drc") setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    return;
  }
  if (!item || !labCurrent(item) || item.working) return;
  if (action.startsWith("chat-")) return chatAction(item, action);
  if (action === "new") {
    item.handoff = null;
    invalidateLab(); renderLab(); mobile("list"); $("labPrompt")?.focus(); return;
  }
  if (action === "mode") {
    if (item.mode === key) return;
    item.mode = key; invalidateLab(); renderLab();
    if (key === "value" && item.ref) labLocate({component: item.ref});
    return;
  }
  if (action === "panel") {
    if (key !== "diff" || item.diff || item.result?.diff) {
      item.tab = key; renderLabRight(); return;
    }
    action = "compare";
  }
  if (["yaml", "report", "diff", "plan"].includes(action)) { closePop(); return labExport(action); }
  if (action === "locate") {
    const row = item.draft ? item.draft.candidate.rules[Number(key)] : item.result.report.results[Number(key)].expected;
    return labLocate(row);
  }
  if (action === "discard") { invalidateLab(); renderLab(); mobile("list"); return; }
  if (action === "edit") {
    item.raw = item.draft.yaml; item.mode = "file";
    invalidateLab(); renderLab(); mobile("list"); return;
  }
  if (action === "file") {
    const input = $("rulesFile");
    input.onchange = async () => {
      const file = input.files[0];
      input.value = "";
      if (!file || !labCurrent(item)) return;
      if (file.size > 65536) return message("规则文件不能超过 64 KiB。", true);
      try {
        const text = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
        if (!labCurrent(item)) return;
        item.raw = text; invalidateLab(); renderLab();
      } catch { message("无法读取 UTF-8 规则文件。", true); }
    };
    return input.click();
  }
  if (action === "copy") {
    try { await navigator.clipboard.writeText(item.request.request); message("已复制本次请求。"); }
    catch { $("labRequest")?.select(); message("剪贴板不可用，已选中请求。", true); }
    return;
  }
  if (action === "permission") {
    const p = item.result.plan;
    modal("批准原理图副本修复", `<div class="lab lab-inputs"><p>仅新建隔离副本。保存并重开，核对全部已批准规则、原生原理图 DRC 与下列变更。</p>
      ${literal(p.expected_diff)}
      <p>源工程 SHA-256</p><code>${esc(p.base_project_hash)}</code>
      <p>计划 SHA-256</p><code>${esc(p.plan_sha256)}</code>
      <label class="lab-check"><input id="repairConsent" type="checkbox">仅批准此计划执行一次，不更改原件或 PCB。</label>
      ${labButton("repair", "批准并修复隔离副本", "shield-check", "primary")}
      <button data-action="close">取消</button></div>`);
    return bindConsent("repairConsent", "repair");
  }
  const send = (name, fields) => designRequest(item, name, fields);
  const base = item.base;
  const old = el.innerHTML;
  item.working = true;
  item.error = "";
  el.disabled = true;
  el.innerHTML = icon("refresh-ccw", 16) + "处理中";
  $("designEditor").inert = $("designResults").inert = true;
  try {
    if (action === "repair") {
      if (!$("repairConsent")?.checked || state.busy) throw Error("未确认或已有检查任务进行中。");
      const job = await send("repair", {ticket:item.result.repair_ticket, approval:item.result.plan.plan_sha256});
      item.result.repair_ticket = null;
      activeJob = job.id;
      headerBusy("修复隔离副本", "正在复核原始工程与计划");
      return updateJob(undefined, job);
    }
    if (action === "compare") {
      if (!base) throw Error("请选择比较基线。");
      item.diff = await send("compare", {base}); item.tab = "diff";
    } else if (action === "record") {
      const result = await send("record", {run:key});
      item.request = item.draft = item.diff = null;
      item.base = result.record.approval.baseline;
      item.result = result; item.tab = "results";
    } else if (action === "prepare") {
      const request = await send("prepare", {prompt: item.prompt, channel: item.channel, base});
      item.request = request; item.reply = ""; item.tab = "review";
      item.draft = item.result = null;
    } else if (action === "approve") {
      const draft = item.draft;
      const result = await send("approve", {ticket:draft.ticket, approval:draft.review_sha256});
      item.result = {...result, yaml: draft.yaml};
      item.draft = null; item.tab = "results";
      const r = result.record;
      const entry = {id:r.id, stamp:r.stamp, sha:r.approval.rules_sha256, project:r.approval.project_sha256,
        count:result.report.results.length, target:item.target, baseline:base};
      for (const view of designs.values()) {
        if (view !== item && !view.context.baselines.some(v => v.target === item.target)) continue;
        view.context.history = [entry, ...view.context.history.filter(v =>
          v.target !== entry.target || v.sha !== entry.sha || v.baseline !== base)].slice(0, 20);
      }
    } else {
      let draft;
      if (action === "response" || action === "generate") {
        const request = item.request;
        if (action === "generate" && !$("labConsent")?.checked) throw Error("请先核对发送内容。");
        const fields = action === "response" ? {text:item.reply || ""} : {consent:request.prompt_sha256};
        draft = await send(action, {ticket:request.ticket, ...fields});
      } else if (action === "history") {
        draft = await send(action, {base, run:key});
      } else if (action === "value") {
        draft = await send(action, {base, value:item.value, ref:item.ref});
      } else if (action === "reference" || action === "validate") {
        draft = await send("validate", {base, text:action === "reference" ? null : item.raw});
      } else return;
      item.draft = draft; item.request = item.result = null; item.tab = "review";
    }
    if (labCurrent(item)) { renderLab(); mobile("detail"); }
  } catch (err) {
    item.error = err.message || "未能完成操作。";
    if (action === "response" && item.error.includes("JSON")) {
      item.error = "请只粘贴一份完整的 JSON，不要包含代码围栏、解释或重复的字段。";
    }
    if (action === "generate") {
      item.request = null;
      item.error += " 请重新预览请求。";
    }
    if (action === "approve") item.draft = null;
    if (action === "repair") $("dialog").close();
    if (labCurrent(item)) { renderLabRight(); mobile("detail"); }
  } finally {
    el.disabled = false; el.innerHTML = old;
    item.working = false;
    if (labCurrent(item)) $("designEditor").inert = $("designResults").inert = false;
  }
}

function repairFinished(job) {
  if (job.state !== "repaired") return modal("修复未完成", `<p class="red">${esc(job.error || "未取得复验结果。")}</p>`);
  const r = job.repair;
  const item = [...designs.values()].find(d => d.result?.record.id === r.run);
  if (item && item.result.plan.plan_sha256 === r.plan_sha256) {
    item.result.repair = r; item.tab = "repair";
    if (labCurrent(item)) { renderLabRight(); mobile("detail"); }
  }
  modal("修复复验", `<p>${esc(r.status)} · ${r.source_unchanged ? "原件指纹一致" : "原件未核实"}</p>
    <p class="mono">design/${esc(r.run)}/repair/result.json</p>`);
}

async function openWorksheet(index) {
  const order = ++opening;
  try {
    const response = await fetch(`/api/data/${db.version}/s${index}`, {headers: {"X-HardwareCI": db.token}});
    if (!response.ok) throw Error();
    const entry = await response.json();
    if (order !== opening) return;
    if (entry.id !== db.sheets[index].id) throw Error();
    state.tab = "sheet"; state.sheet = entry; state.schZoom = 1;
    state.table = !entry.image; state.partSearch = "";
    $("app").classList.remove("expanded");
    $("desk").classList.add("case-mode");
    $("schematic").hidden = false;
    $("board").hidden = $("viewTools").hidden = $("viewFoot").hidden = $("split").hidden = true;
    renderWorksheet();
    await startDesign();
  } catch {
    modal("无法核对原理图快照", '<button class="outline" data-action="reload">刷新工作台</button>');
  }
}

function renderWorksheet() {
  const s = state.sheet;
  $("schematic").innerHTML = `<div class="case-heading"><h2>${esc(s.title)}</h2></div>
    <div class="case-tools">
      ${s.image ? labButton("sheet-view",state.table ? "原理图" : "引脚表","columns-2","link") : pill("引脚表","")}
      <span class="grow"></span>
      ${state.table ? `<input type="search" id="partSearch" aria-label="搜索引脚表" placeholder="位号或网络" value="${esc(state.partSearch)}">` :
        tool("minus","缩小原理图","sch-out") + tool("plus","放大原理图","sch-in") + tool("scan","适合窗口","sch-fit")}
      ${tool($("app").classList.contains("expanded") ? "minimize" : "maximize","切换大图","expand")}</div>
    ${state.table ? '<div id="parts" class="scroll"></div>' :
      `<div id="sheet" class="scroll"><img id="sheetImage" alt="原生原理图" src="data:image/png;base64,${s.image}"></div>`}`;
  if (!state.table) return resizeSheet();
  const names = new Map(s.pages.map(p => [p.uuid,p.name]));
  function draw() {
    const q = state.partSearch.trim().toLowerCase();
    const partRows = s.parts.filter(c => c.refdes.toLowerCase().includes(q)
      || c.pins.some(p => p.net_name?.toLowerCase().includes(q)));
    partRows.sort((a,b) => Number(b.refdes.toLowerCase() === q) - Number(a.refdes.toLowerCase() === q));
    $("parts").innerHTML = partRows.map(c => `<details class="rule" ${q && c.refdes.toLowerCase() === q ? "open" : ""}>
       <summary><b>${esc(c.refdes)} · ${esc(c.value_raw || names.get(c.page_id))}</b>${count(c.pins.length)}${icon("chevron-down",14)}</summary>
       <p>${esc(names.get(c.page_id))}</p><dl>${c.pins.map(p => field(esc(p.number + " " + (p.name || "")), esc(p.net_name || "未分配"))).join("")}</dl></details>`).join("") || '<p class="section">没有匹配的引脚</p>';
    $("parts").scrollTop = 0;
  }
  $("partSearch").addEventListener("input", e => { state.partSearch = e.target.value; draw(); });
  draw();
}
