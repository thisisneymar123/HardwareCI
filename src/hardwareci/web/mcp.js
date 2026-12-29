// The browser owns both decisions. Neither the URL nor the agent can approve a request.
const inbox = {items: [], seen: new Set(), timer: 0, loading: false, sending: false};
const mcpStates = {
  needs_context: "授权读取", ready: "等待候选", needs_review: "审核规则",
  completed: "测试完成", rejected: "已拒绝", cancelled: "已撤回", failed: "测试未完成"
};
const mcpId = item => item.request_id + ":" + item.state;
const mcpOpen = () => $("dialog").open && $("mcpReview");
const mcpEditing = (item, incoming = false) => item && (item.working || item.request || item.draft ||
  (item.mode === "agent" && item.channel.startsWith("chat:") && item.prompt) ||
  (!item.result && ((item.prompt && !(incoming && item.copied)) || item.value || item.raw)));

function mcpTool() {
  const n = inbox.items.length, hint = "MCP 设计审核" + (n ? " · " + n + " 项" : "");
  return `<button class="tool mcp-tool" id="mcpTool" data-action="mcp-open" aria-label="${hint}" data-tip="${hint}">
    ${icon("link-2")}<span>MCP</span>${n ? `<b>${n}</b>` : ""}</button>`;
}

async function mcpApi(action, fields = {}) {
  const r = await fetch("/api/mcp/reviews", {method: "POST",
    headers: {"Content-Type": "application/json", "X-HardwareCI": db.token},
    body: JSON.stringify({version: db.version, action, ...fields})});
  const data = await r.json().catch(() => null);
  if (!r.ok || !data) throw Error(data?.error || "工作台已断开或更新，请刷新。");
  return data;
}

function mcpList() {
  const buttons = inbox.items.map(item => `<button class="project-row" data-action="mcp-view" data-key="${item.request_id}">
    ${icon("clipboard-list")}<span><b>${esc(item.requirement)}</b><small class="mono">${shortId(item.request_id)}</small></span>
    ${pill(mcpStates[item.state], item.state === "ready" ? "green" : "amber")}${icon("chevron-right")}</button>`).join("");
  modal("MCP 设计审核", `<div id="mcpList"><h3>本机接口 ${pill("已启用", "green")}</h3>
    ${buttons || `<p>暂无待处理的请求</p><p class="muted">接口已开启，不代表 AI 已连接。请先在接入 HardwareCI 的对话中提出要求。</p>
      ${state.design && lab?.context ? guideButton("agent", "准备 AI 提问", "link-2") : guideButton("help", "打开使用指南", "circle-help")}
      <details class="guide-page"><summary>第一次接入？</summary>
        <p>Windows：双击解压目录中的 Connect-Codex.cmd，核对路径，输入 Y。新开一个 Codex 对话，请它调用 hardwareci_status。</p>
        <p>其他 MCP 客户端：在解压目录运行 HardwareCI.cmd --config，按输出填写命令和参数。工作台的网页地址不是 MCP 地址。</p>
      </details>`}
    <p class="mcp-note">${icon("lock-keyhole", 15)} 不开放工程写入或修复权限</p></div>`);
}

function mcpLabel(item) {
  return [item.title, item.stamp && stamp(item.stamp), item.sha.slice(0, 10)].filter(Boolean).join(" · ");
}

function mcpChoices(row) {
  const current = !isCase() && (isSheet() ? state.sheet.id : board()?.id);
  const options = [false, true].map(example => {
    const group = row.choices.filter(o => o.key.startsWith("case:") === example);
    return !group.length ? "" : `<optgroup label="${example ? "回归用例" : "工程快照"}">
      ${group.map(o => labOpt(o.key, mcpLabel(o), current)).join("")}</optgroup>`;
  }).join("");
  return `<div class="mcp-choices">
    <label>设计快照<select id="mcpTarget">${labOpt("", "选择已检查的工程") + options}</select></label>
    <label>比较基线<select id="mcpBase"></select></label></div>
    <h3>将分享给当前 Agent 的内容</h3>
    <div id="mcpContext" aria-live="polite"></div>
    <p class="mcp-note">${icon("lock-keyhole", 15)} 本次只分享列出的标识，不发送工程文件、器件值或完整网表。</p>`;
}

function mcpSharedTargets(data) {
  const kind = {resistor: "电阻", capacitor: "电容"};
  const parts = data.components.map(c => `<div><dt>${esc(c.refdes)}</dt>
    <dd>${esc(Object.hasOwn(kind, c.kind) ? kind[c.kind] : c.kind)} · 引脚 ${esc(c.pins.join("、"))}</dd></div>`);
  if (data.nets.length) parts.push(`<div><dt>网络</dt><dd>${esc(data.nets.join("、"))}</dd></div>`);
  return `<dl>${parts.join("")}</dl><details><summary>查看原始数据</summary>${literal(data)}</details>`;
}

function mcpBindPreview(panel, row) {
  const target = $("mcpTarget"), base = $("mcpBase"), context = $("mcpContext");
  const ok = panel.querySelector('[data-action="mcp-share"]');
  let serial = 0;
  async function preview() {
    const selection = {request_id: row.request_id, target: target.value, base: base.value || null};
    const version = ++serial;
    ok.disabled = true;
    inbox.share = null;
    context.textContent = selection.target ? "正在核对可见范围…" : "尚未选择快照";
    if (!selection.target) return;
    try {
      const data = await mcpApi("preview", selection);
      if (panel !== mcpOpen() || serial !== version) return;
      context.innerHTML = mcpSharedTargets(data.context);
      inbox.share = {...selection, consent: data.consent};
      ok.disabled = false;
    } catch (err) {
      if (version === serial) context.textContent = err.message;
    }
  }
  target.onchange = () => {
    const selected = row.choices.find(o => o.key === target.value);
    const choices = selected ? row.choices.filter(o => o.key !== selected.key && o.scope === selected.scope) : [];
    base.innerHTML = labOpt("", "不比较") + choices.map(o => labOpt(o.key, mcpLabel(o))).join("");
    base.disabled = !choices.length;
    preview();
  };
  base.onchange = preview;
  target.onchange();
}

function mcpCandidate(row) {
  const rules = row.candidate.rules.map((rule, i) => `<li><b>${order(i)}</b><div>
    <strong>${esc(labTitle(rule))}</strong> <span class="mono">${esc(rule.id)}</span>
    <p>${esc(labRuleText(rule))}</p></div></li>`).join("");
  return `<h3>候选规则 · ${row.candidate.rules.length} 条${pill("严格模式", "green")}</h3>
    <ol class="mcp-rules">${rules}</ol>
    <details><summary>规则原文与审核指纹</summary><pre>${esc(row.yaml)}</pre>
      规则 SHA-256<code>${esc(row.rules_sha256)}</code>审核 SHA-256<code>${esc(row.review_sha256)}</code></details>
    <p class="mcp-note">${icon("shield-check", 16)} 确认后在本机保存并执行，向 Agent 回传逐条判定、相关数值和修复预览。不会改板。</p>`;
}

function showMcp(row) {
  const share = row.state === "needs_context", review = row.state === "needs_review";
  const ended = !share && !review && row.state !== "ready";
  const action = share ? "share" : review ? "approve" : row.state === "completed" ? "report" : null;
  const title = share ? "允许本次读取" : review ? "确认规则并运行" : "查看测试结果";
  const where = [row.target, row.baseline].map((target, i) => !target ? "" :
    `<div><dt>${i ? "比较基线" : "设计快照"}</dt><dd>${esc(mcpLabel(target))}</dd></div>`).join("");
  const detail = share ? mcpChoices(row) : review ? mcpCandidate(row) :
    `<p class="mcp-note">${icon(ended ? "file-check-2" : "clock-3", 16)}
      ${ended ? mcpStates[row.state] : "等待 Agent 提交规则，尚未运行测试。"}</p>`;
  modal("MCP · " + mcpStates[row.state], `<div id="mcpReview">
    <h3>设计要求 <span class="mono">${shortId(row.request_id)}</span></h3>
    <p class="mcp-request">${esc(row.requirement)}</p>${where ? `<dl>${where}</dl>` : ""}
    ${detail}<p id="mcpError" role="alert"></p>
    <div class="modal-actions">
      ${ended ? "" : '<button data-action="mcp-reject">拒绝</button>'}
      ${action ? `<button class="primary" data-action="mcp-${action}" ${share ? "disabled" : ""}>
        ${icon(share ? "eye" : review ? "play" : "arrow-right", 16)}${title}</button>` : '<button data-action="close">关闭</button>'}
    </div></div>`, "wide");
  inbox.detail = row;
  inbox.seen.add(mcpId(row));
  if (share) mcpBindPreview($("mcpReview"), row);
}

async function mcpReport(row) {
  const key = row.target.key;
  if (mcpEditing(designs.get(key), true)) {
    // Keep in-progress manual proposals and input in the current tab.
    window.open("/#mcp=" + row.request_id, "_blank", "noopener");
    return;
  }
  $("dialog").close();
  designs.delete(key);
  if (key.startsWith("case:")) {
    const [, name, variant] = key.split(":");
    state.variant = variant;
    await openView(0, "cases", true, name);
  } else if (key.startsWith("sch:")) {
    await openWorksheet(db.sheets.findIndex(s => s.id === key));
  } else {
    await openView(db.boards.findIndex(b => b.id === key), "issues", true);
  }
  if (lab?.target !== key || !labCurrent(lab) || !lab.context) return;
  const item = lab;
  if (item.result?.record.id !== row.run) {
    const result = await designRequest(item, "record", {run: row.run});
    if (!labCurrent(item)) return;
    item.result = result; item.tab = "results"; item.base = result.record.approval.baseline;
  }
  item.mode = "agent"; item.channel = "mcp"; item.handoff = row;
  renderLab();
  mobile("detail");
}

async function mcpAction(el, action, key) {
  if (inbox.sending) return;
  inbox.sending = true;
  const panel = mcpOpen(), row = inbox.detail;
  el.disabled = true;
  try {
    if (action === "open") {
      await mcpRefresh();
      return mcpList();
    }
    if (action === "view") return showMcp(await mcpApi("detail", {request_id: key}));
    if (!panel || !panel.contains(el)) return;
    if (action === "report") return await mcpReport(row);
    const fields = {request_id: row.request_id};
    if (action === "share") {
      const share = inbox.share;
      if (!share || share.request_id !== row.request_id || share.target !== $("mcpTarget").value ||
          share.base !== ($("mcpBase").value || null)) throw Error("分享范围已变化，请重新核对。");
      Object.assign(fields, share);
    }
    if (action === "approve") fields.approval = row.review_sha256;
    panel.inert = true;
    const next = await mcpApi(action, fields);
    if (panel !== mcpOpen()) return;
    if (next.state === "rejected") $("dialog").close();
    else if (next.state === "completed" && !mcpEditing(designs.get(next.target.key), true)) await mcpReport(next);
    else showMcp(next);
  } catch (err) {
    if (panel && panel === mcpOpen()) $("mcpError").textContent = err.message;
    else message(err.message, true);
  } finally {
    if (panel) panel.inert = false;
    el.disabled = inbox.sending = false;
    startMcp();
  }
}

async function mcpRefresh() {
  const {items} = await mcpApi("list");
  const before = inbox.items.map(mcpId).join();
  inbox.items = items;
  if (before !== items.map(mcpId).join()) {
    if ($("mcpTool")) $("mcpTool").outerHTML = mcpTool();
    if ($("dialog").open && $("mcpList")) mcpList();
    inbox.seen = new Set(items.map(mcpId).filter(key => inbox.seen.has(key)));
  }
}

async function pollMcp() {
  if (inbox.loading || inbox.sending || document.hidden) return;
  inbox.loading = true;
  let id;
  try {
    await mcpRefresh();
    if (inbox.sending || state.busy) return;
    const panel = mcpOpen();
    if (panel) {
      const row = inbox.detail;
      if (!["needs_context", "needs_review", "ready"].includes(row.state) ||
          inbox.items.some(item => mcpId(item) === mcpId(row))) return;
      id = row.request_id;
    } else if (!$("dialog").open) {
      id = inbox.link;
      if (!id && !(state.design && mcpEditing(lab, true)) && !document.activeElement.matches("input,textarea,select")) {
        id = inbox.items.find(item => item.state !== "ready" && !inbox.seen.has(mcpId(item)))?.request_id;
      }
    }
    if (!id) return;
    const detail = await mcpApi("detail", {request_id: id});
    if (inbox.sending || (panel ? panel !== mcpOpen() : $("dialog").open)) return;
    inbox.link = null;
    showMcp(detail);
  } catch (err) {
    if (id && id === inbox.link) { inbox.link = null; message(err.message, true); }
    if (mcpOpen()) $("mcpError").textContent = err.message;
  } finally {
    inbox.loading = false;
  }
}

function startMcp(link) {
  if (/^[a-f0-9]{24}$/.test(link)) inbox.link = link;
  clearTimeout(inbox.timer);
  const tick = async () => {
    await pollMcp();
    if (inbox.tick === tick) inbox.timer = setTimeout(tick, inbox.items.length ? 1000 : 2800);
  };
  inbox.tick = tick;
  tick();
}
document.addEventListener("visibilitychange", () => {
  if (inbox.tick && !document.hidden) startMcp();
});
