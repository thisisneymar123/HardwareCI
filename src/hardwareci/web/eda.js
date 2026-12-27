// Only explicit user actions query the desktop client. The standalone report has no token.
let edaBusy = false, lastEda;
const boardLabel = b => b?.eda && b.title.startsWith(b.eda.title + " · ")
  ? b.title.slice(b.eda.title.length + 3) : b?.title;
const edaButton = () => `<button data-action="eda" class="eda-entry">
  ${icon("cloud-download", 23)}<span>从嘉立创 EDA 导入</span>${icon("chevron-right", 16)}</button>`;

async function edaRequest(action, entry, link) {
  if (!db.token || state.busy) return;
  edaBusy = true;
  state.busy = action === "import" ? "正在获取工程快照" : "正在读取工程目录";
  headerBusy("嘉立创 EDA", state.busy);
  try {
    const response = await fetch("/api/eda", {
      method: "POST", headers: {"X-HardwareCI": db.token, "Content-Type": "application/json"},
      body: JSON.stringify({action, entry, link}),
    });
    if (response.status === 409) throw Error("本机已有任务正在运行，请稍后重试。");
    if (response.status === 400 && action === "lookup")
      throw Error("请使用专业版编辑器链接（https://pro.lceda.cn/editor#id=…）或 32 位工程 UUID。");
    if (!response.ok) throw Error("本机工作台无法连接，请刷新页面。");
    const job = await response.json();
    activeJob = job.id;
    await updateJob(undefined, job);
  } catch (e) {
    edaBusy = state.busy = false;
    header();
    edaError(e.message);
  }
}

function edaError(reason) {
  modal("无法导入 EDA 工程", `<p class="red">${esc(reason)}</p>
    <div class="modal-actions"><button data-action="open">返回</button>
    <button class="primary" data-action="eda">${icon("refresh-ccw", 15)}重新连接</button></div>`);
}

function edaDialog(job) {
  if (job.windows) {
    modal("选择嘉立创 EDA 窗口", job.windows.map((w, i) =>
      `<button class="project-row" data-action="eda-browse" data-key="${w.entry}">
        ${icon("monitor-check", 19)}<span><b>${esc(w.title)}</b><small>窗口 ${i + 1}</small></span>
        ${icon("chevron-right", 15)}</button>`).join(""));
    return;
  }
  const {teams, folders, rows, total, matched} = job;
  const opts = values => values.map(t =>
    `<option value="${t.entry}" ${t.selected ? "selected" : ""}>${esc(t.name)}</option>`).join("");
  const snap = job.mode === "ONLINE";
  const multi = total > 40;
  const team = teams.find(t => t.selected);
  const selectors = teams.length > 1 || folders.length ? `<div class="eda-selectors">
    ${teams.length > 1 ? `<select aria-label="工作区" id="edaTeam">${opts(teams)}</select>` : ""}
    ${folders.length ? `<select aria-label="工程文件夹" id="edaFolder">
      <option value="${team?.entry || job.root}">工作区目录</option>${opts(folders)}</select>` : ""}</div>` : "";
  const workspace = team?.name === "Personal" ? "个人工作区" : team?.name || "嘉立创 EDA 专业版";
  const client = `<div class="eda-client">${led()}<span>${esc(workspace)}</span>
    <small>桌面端 ${esc(job.version.split(".").slice(0, 3).join("."))} · ${snap ? "全在线" : "半离线"}</small>
    <button data-action="eda" class="tool" aria-label="刷新工程列表" title="刷新工程列表">${icon("refresh-ccw", 16)}</button></div>`;
  const search = `<div class="find eda-search"><label>${icon("search", 16)}
      <input type="search" id="edaSearch" aria-label="搜索名称或粘贴工程链接" maxlength="1024" autocomplete="off" spellcheck="false"
        placeholder="搜索${multi ? "本页" : "工程"}名称，或粘贴工程链接 / UUID"></label>
      <button hidden id="edaLookup" class="outline" data-action="eda-lookup" data-key="${job.lookup}">
        ${icon("link-2", 15)}查找</button></div>`;
  const list = rows.map(p => `<button data-action="eda-pick" data-key="${p.entry}" aria-pressed="false" class="eda-row">
      ${icon("circuit-board", 19)}<span><b>${esc(p.title)}</b><small>${esc(p.short)}</small></span>
      ${p.active ? pill("当前打开", "green") : ""}<i>${icon("check", 14)}</i></button>`).join("");
  const pages = multi ? `<div class="eda-paging">
    <button class="tool" aria-label="上一页" data-action="eda-browse" data-key="${job.previous}" ${job.previous ? "" : "disabled"}>${icon("chevron-left")}</button>
    ${job.offset + 1}–${job.end} / ${total}
    <button class="tool" aria-label="下一页" data-action="eda-browse" data-key="${job.next}" ${job.next ? "" : "disabled"}>${icon("chevron-right")}</button>
    </div>` : "";
  modal("从嘉立创 EDA 导入", `${client}${selectors}
    ${matched ? `<button class="link eda-return" data-action="eda-browse" data-key="${job.root}">${icon("chevron-left", 15)}返回工程列表</button>` : search}
    <div class="eda-caption"><span id="edaCount">${matched ? "链接对应的工程" : "可选工程 · " + rows.length}</span>${pages}</div>
    <div class="scroll eda-list">${list}<p id="edaEmpty" class="muted" ${rows.length ? "hidden" : ""}>未找到可选工程</p></div>
    ${job.partial ? '<p class="amber">部分目录未返回，可用工程链接单独查找。</p>' : ""}
    <p class="muted eda-note">${icon("lock-keyhole", 14)} ${snap ? "此模式可获取工程包和文档清单，暂不执行原生 DRC。" :
    "仅获取所选工程的快照，不会切换或保存 EDA 窗口。未保存的修改可能不包含在内。"}</p>
    <div class="modal-actions"><button data-action="open">返回</button>
      <button class="primary" disabled id="edaImport" data-action="eda-import">
        ${icon("cloud-download", 17)}${snap ? "获取工程包" : "导入工程"}</button></div>`, "eda-browser");
  for (const el of [$("edaTeam"), $("edaFolder")]) {
    el?.addEventListener("change", () => edaRequest("browse", el.value));
  }
  const box = $("edaSearch");
  if (matched) return edaPick($("dialog").querySelector(".eda-row"));
  if (matchMedia("(pointer: fine)").matches) box.focus({preventScroll: true});
  const dialog = $("dialog");
  box.addEventListener("input", () => {
    const q = box.value.trim().toLowerCase();
    // Keep the field under the pointer as the matching list shrinks.
    if (q && !dialog.classList.contains("filtering"))
      dialog.style.setProperty("--eda-top", dialog.getBoundingClientRect().top + "px");
    dialog.classList.toggle("filtering", Boolean(q));
    const link = /^(https?:\/\/|[a-f0-9]{32}$)/.test(q);
    $("edaLookup").hidden = !link;
    let n = 0;
    for (const row of $("dialog").querySelectorAll(".eda-row")) {
      row.hidden = link || !row.textContent.toLowerCase().includes(q);
      if (!row.hidden) n++;
      if (row.hidden && row.getAttribute("aria-pressed") === "true") edaPick(null);
    }
    $("edaCount").textContent = link ? "按工程链接或 UUID 查找" : "可选工程 · " + n;
    $("edaEmpty").textContent = link ? "查找后将显示对应的工程名称" : "未找到匹配的工程";
    $("edaEmpty").hidden = n > 0;
    $("dialog").querySelector(".eda-list").scrollTop = 0;
  });
  box.addEventListener("keydown", e => {
    if (e.key === "Enter" && !$("edaLookup").hidden && !e.isComposing) $("edaLookup").click();
  });
}

function edaPick(el) {
  for (const row of $("dialog").querySelectorAll(".eda-row")) row.setAttribute("aria-pressed", String(row === el));
  $("edaImport").disabled = !el;
  $("edaImport").dataset.key = el?.dataset.key || "";
}

const edaArchiveButton = id => `<button data-action="eda-save" class="link" data-key="${esc(id)}"
  title="下载 .epro2 工程包" aria-label="下载工程包">${icon("download", 14)}下载</button>`;
function edaDownloaded(job) {
  const s = job.source;
  modal("EDA 工程快照", `<h3>${esc(s.title)}</h3>
    <p>${s.pages} 页原理图 · ${s.pcbs} 个 PCB 文档</p>
    <p class="hash">${esc(s.archive_sha256)}</p>
    <p class="amber">${esc(job.reason)}</p>
    ${job.layouts.length ? `<details class="raw-detail"><summary>PCB 清单${icon("chevron-down")}</summary>
      ${job.layouts.map(title => `<p>${esc(title)}</p>`).join("")}</details>` : ""}
    <div class="modal-actions"><button data-action="open">返回</button>${edaArchiveButton(job.id)}</div>`);
}
async function edaSave(el) {
  el.disabled = true;
  try {
    const reply = await fetch("/api/eda/archive/" + el.dataset.key, {headers: {"X-HardwareCI": db.token}});
    if (!reply.ok) throw Error();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await reply.blob());
    a.download = "HardwareCI.epro2";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  } catch {
    el.textContent = "工程包已失效，请重新导入";
  } finally {
    el.disabled = false;
  }
}
