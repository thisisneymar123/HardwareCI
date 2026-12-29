// Navigation only. A guided step can select a view or prepare a candidate,
// never share a snapshot, approve rules, or grant permission to repair.
const demoName = "02-resistor-regression";
const publishedCase = () => isCase() && Object.keys(db.publicCases || {}).find(id => db.publicCases[id] === regression().name);
const hasDemo = () => db.publicCases?.["02"] === demoName;
const demoActive = () => publishedCase() === "02";
const guideButton = (name, label, symbol, cls = "link") =>
  `<button data-action="guide-${name}" class="${cls}">${icon(symbol, 16)}${esc(label)}</button>`;
const guideTip = (label, help) =>
  `<button class="term-help" aria-label="${esc(label)}" data-action="guide-tip" data-tip="${esc(help)}">${icon("circle-help", 15)}</button>`;

function journey() {
  const bar = $("journey");
  bar.hidden = !state.design || !lab?.context || !labCurrent(lab);
  if (bar.hidden) return;
  const current = lab.result ? 3 : lab.draft ? 2 : 1;
  const stage = ["选工程", lab.request ? "等候规则" : "选规则", "确认运行", "看结果"];
  const tips = ["选择要检查的工程或已保存的版本", "内置规则、AI 对话、器件值和规则文件均需审核",
    "先核对规则、目标与对照版本。确认只会运行测试，不会修改工程。", "区分设计测试与原生 DRC；失败项可查看判定证据。"];
  const pending = lab.request ? "等候候选" : lab.draft ? "待确认" : null;
  const entry = !demoActive() && hasDemo() ? guideButton("demo", "试用 R1 示例", "flask-conical")
    : isCase() ? guideButton("import", "换成我的工程", "folder-open") : "";
  bar.innerHTML = `<div class="work-flow" aria-label="设计测试进度">
    ${stage.map((s, i) => `<button class="${i === current ? "now" : i < current ? "done" : ""}"
      ${i === current ? 'aria-current="step"' : ""} data-action="guide-stage" data-key="${i}" data-tip="${esc(tips[i])}">
      <span>${i < current ? icon("check", 14) : i + 1}</span>${s}</button>`).join("")}</div>
    <div class="journey-links">${pending ? pill(pending, "amber") : ""}${entry}${guideButton("help", "使用指南", "circle-help")}</div>`;
}

function guideHelp() {
  const example = hasDemo() && !state.busy ? guideButton("demo", "试用 R1 示例", "flask-conical", "primary") : "";
  const intro = isSheet() ? "当前是原理图记录，未执行 PCB 检查。" :
    isCase() ? "当前查看案例的" + variants[state.variant] + "。切换版本会改变检查对象。" :
    board() ? "当前是已提取的工程记录。云端修改后需要重新导入。" : "还没有检查记录。";
  const section = (sym, title, text, action) => `<section class="guide-task">${icon(sym, 20)}
    <div><h3>${title}</h3><p>${text}</p>${action}</div></section>`;
  const mcp = "选择「Codex · 工作台直聊」即可在这里提问和追问，不用复制。核对发送范围，点击发送。AI 生成的规则须另行确认才会运行。" +
    (db.mcp ? "外部对话仍可通过 MCP 提交候选。" : "");
  modal("使用指南", `<div class="guide-page">
    <p class="guide-context">${icon("focus", 17)}${intro}</p>
    ${!isSheet() && !isCase() && board() ? section("scan-search", "当前这块板，先看哪里？",
      "先看 PCB 检查里的违规与飞线，点一条记录定位走线。核对阻值、网络关系等产品要求时，再切换到设计测试。",
      `<button class="link" data-action="tab" data-key="issues">${icon("scan-search", 16)}PCB 检查</button>
      <button class="link" data-action="tab" data-key="design">${icon("clipboard-list", 16)}设计测试</button>`) : ""}
    ${example ? section("flask-conical", "第一次用？先找出错填的电阻",
      "核对三条内置规则，再确认运行。原生 DRC 没报错，为什么 R1 仍然不合格？", example) : ""}
    ${section("circuit-board", "检查我的工程",
      "在嘉立创 EDA 专业版桌面端登录并保存。选择云端工程或本地 .epro2 文件，提取原理图与 PCB。用「器件值」核对单个元件，不必连接 AI。",
      guideButton("import", state.busy ? "查看进度" : "打开工程", "folder-open"))}
    ${section("message-circle", "与 AI 对话", mcp,
      (isCase() || isSheet() || board() ? guideButton("agent", "用 AI 对话", "message-circle") : "") +
      (db.mcp ? guideButton("inbox", "审核请求", "clipboard-list") : ""))}
    <details><summary>测试、原生检查、修复有什么区别？</summary>
      <p><b>设计测试</b>用当前快照验证具体要求。<b>原生检查</b>重新调用嘉立创 EDA，不能判断你期望的阻值。两者可能得出不同结论。</p>
      <p><b>对照版本</b>是用相同规则比较的另一份记录。「证据不足」不代表通过。<b>修复预览</b>不会改板，写入隔离副本须另行批准。</p>
    </details>
    <details><summary>本机环境与连接</summary>
      <dl>${field("工作台", "HardwareCI "+esc(db.appVersion))}
        ${field("公开案例", number(Object.keys(db.publicCases || {}).length)+" 组归档")}
        ${field("EDA 命令行", db.edaAvailable ? "已找到，连接未测试" : "未找到", db.edaAvailable ? "" : "amber")}
        ${field("MCP 接口", db.mcp ? "已启用" : "未启用")}</dl>
      <p>${edaHint()} 工作台只在本机运行，关闭启动窗口后需重新启动。MCP 接口启用不表示 AI 已发起请求。</p>
    </details></div>`, "wide guide-dialog");
}

function edaHint() {
  return db.edaAvailable ? "提取工程时需要专业版桌面客户端在线，网页版登录不能替代。" :
    "新检查需要嘉立创 EDA 专业版桌面端。未找到程序时，请将 HARDWARECI_EDA_CLI 指向安装目录里的 lceda-pro.exe 后重启。已归档的设计测试不受影响。";
}

function focusEditor() {
  mobile("list");
  $("designEditor").scrollTop = 0;
  const target = $("labPrompt") || $("labValue") || $("labRaw") || $("designEditor").querySelector('[data-action="lab-reference"]');
  target?.focus({preventScroll:true});
}

async function guideAction(el, action, key) {
  if (action === "help") return guideHelp();
  if (action === "tip") return modal(el.getAttribute("aria-label"), `<p>${esc(el.dataset.tip)}</p>`);
  if (action === "import") return openDialog();
  if (action === "inbox") return mcpAction(el, "open");
  if (action === "stage" && key === "0") return projectPicker(true);
  $("dialog").close();
  if (action === "demo" && hasDemo() && !state.busy) {
    const cached = designs.get("case:" + demoName + ":bad");
    if (cached?.working) return message("该示例正在处理，请稍后再试。", true);
    const index = state.board;
    state.variant = "bad"; state.focusCase = true; state.schZoom = 1;
    if (!await openView(index, "cases", true, demoName) || !demoActive() || !lab?.context || !labCurrent(lab)) return;
    if (mcpEditing(cached)) {
      mobile(cached.draft || cached.request ? "detail" : "list");
      return message("已保留你在这个示例中未完成的要求。");
    }
    lab.mode = "reference";
    lab.base = lab.context.baselines.find(b => b.target.endsWith(":good"))?.target || null;
    invalidateLab();
    renderLab();
    focusEditor();
    return;
  }
  if (action === "agent" && !state.design) await startDesign();
  if (!state.design || !lab?.context || lab.working || !labCurrent(lab)) return;
  if (action === "copy" && lab.channel === "mcp") return copyForAgent();
  if (action === "fill" && demoActive() && $("labPrompt")) {
    if (lab.prompt.trim()) return message("请先清空原要求，避免覆盖你的输入。");
    $("labPrompt").value = "R1 必须为 4.7 kΩ，3V3 和 I2C_SDA 之间至少有一只 2.2–10 kΩ 的电阻。";
    $("labPrompt").dispatchEvent(new Event("input"));
    return $("labPrompt").focus();
  }
  if (action === "agent") {
    if (lab.mode !== "agent") {
      if (lab.draft || lab.request) return message("当前还有待审核的规则或请求。请先处理，或在规则区切换到 AI 对话。");
      await designAction(el, "mode", "agent");
    }
    return focusEditor();
  }
  if (key === "1") return focusEditor();
  if (key === "2" && !lab.draft && !lab.result && !lab.request) {
    focusEditor();
    return message("还没有待确认的规则，请先选择规则来源并预览。");
  }
  if (key === "3" && !lab.result) return message("确认并运行规则后才有测试结果。");
  if (key !== "2" && key !== "3") return;
  await designAction(el, "panel", key === "3" ? "results" : "review");
  mobile("detail");
}

function mcpPrompt() {
  const published = publishedCase();
  const builtIn = published && state.variant === "bad" && lab.base === "case:" + regression().name + ":good";
  const target = builtIn ? "使用 HardwareCI MCP 检查公开案例 " + published + "，以正常版对照故障版。" :
    "使用 HardwareCI MCP 申请读取由我在工作台选定的快照，请勿自行指定公开案例或读取本机文件。";
  return target + "\n" + lab.prompt.trim() + "\n提交候选规则并给我审核链接，等我确认后再取结果。不要修改工程。";
}

async function copyForAgent() {
  if (!lab.prompt.trim()) {
    $("labPrompt")?.focus();
    return message("请写明位号或网络名和具体要求，例如 R1 应为 4.7 kΩ。", true);
  }
  const item = lab, text = mcpPrompt();
  try {
    await navigator.clipboard.writeText(text);
    if (!labCurrent(item) || item.mode !== "agent" || item.channel !== "mcp" || item.working ||
        item.draft || item.result || text !== mcpPrompt()) return;
    item.copied = true;
    renderLabRight();
    message("提问已复制。请发给已接入 MCP 的 AI 对话。");
  } catch {
    modal("复制给 AI 的提问", `<div class="lab"><textarea readonly id="manualCopy" rows="7">${esc(text)}</textarea></div>`);
    $("manualCopy").select();
  }
}
