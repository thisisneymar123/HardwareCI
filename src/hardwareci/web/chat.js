// A draft preview stays on loopback. Only the send button consumes a single-use ticket.
const chatLabel = item => item.channel === "chat:codex" ? "Codex" : item.channel.slice(5);

function chatInputs(item, channels) {
  const chat = item.chat ||= {messages: []};
  const turns = chat.messages.map(row =>
    '<div class="chat-turn"><b>' + (row.user ? "你" : esc(chatLabel(item))) + '</b><p>' + esc(row.text) + '</p></div>');
  const sending = chat.sending ? '<p class="chat-wait busy" role="status">' + icon("refresh-ccw", 14) + '正在等待回复…</p>' : "";
  return '<div class="chat-box">' +
    '<div class="lab-line">' + channels +
      '<button class="tool" data-action="lab-chat-new" aria-label="新建对话" data-tip="新建对话，清空当前聊天记录">' + icon("message-square-plus", 17) + '</button></div>' +
    (turns.length || sending ? '<div class="chat-log" id="chatLog" role="log" aria-label="本次对话">' + turns.join("") + sending + '</div>' : "") +
    '<div class="lab-line"><label for="labPrompt">' + (turns.length ? "继续提问" : "问 AI") + '</label>' +
      (demoActive() ? guideButton("fill", "填入示例", "clipboard-list") :
        labButton("chat-explain", "解读检查", "scan-search", "link")) + '</div>' +
    '<textarea id="labPrompt" rows="3" maxlength="2000" placeholder="例如：检查 R1 是否为 4.7 kΩ">' + esc(item.prompt) + '</textarea>' +
    '<label class="lab-check"><input type="checkbox" id="chatShare" ' + (chat.share ? "checked" : "") +
      '>附上检查摘要和相关数值</label>' +
    (chat.error ? '<p role="alert" class="red">' + esc(chat.error) + '</p>' : "") +
    '<div class="chat-preview" id="chatPreview" aria-live="polite"></div>' +
    '<button type="button" class="primary" data-action="lab-chat-send" id="chatSend" disabled>' + icon("send", 15) +
      '发送给 ' + esc(chatLabel(item)) + '</button>' +
    '<p class="muted">' + icon("lock-keyhole", 13) +
    (item.channel === "chat:codex" ? "通过 ChatGPT 登录，消耗 Codex 额度。" : "使用已配置的模型，可能计费。") +
    '不发送工程文件。</p></div>';
}

function previewChat(item) {
  const chat = item.chat, node = $("chatPreview"), send = $("chatSend");
  if (!node) return;
  clearTimeout(chat.timer);
  chat.pending = null;
  send.disabled = true;
  const prompt = item.prompt.trim();
  const seq = chat.seq = (chat.seq || 0) + 1;
  node.textContent = prompt ? "本机正在核对发送范围…" : chat.share ? "下条消息会附上检查摘要。" : "仅发送对话和点名对象的标识。";
  if (!prompt || chat.sending) return;
  const current = () => labCurrent(item) && chat === item.chat && chat.seq === seq && node.isConnected;
  chat.timer = setTimeout(async () => {
    if (!current()) return;
    try {
      const request = await designRequest(item, "chat-preview", {base: item.base, prompt,
        thread: chat.thread || null, channel: item.channel.slice(5), share: !!chat.share});
      if (!current()) return;
      const {components, nets} = request.targets;
      const names = [...components.map(c => c.refdes), ...nets];
      const label = ["本条消息", request.turns ? "前 " + request.turns + " 轮对话" : "",
        components.length ? "位号、类型及引脚号" : "", nets.length ? "网络名" : "",
        request.observations ? "检查摘要及点名对象测量值" : ""].filter(Boolean).join("、");
      node.innerHTML = '<details><summary>发送范围 · ' + esc(label) + '</summary>' +
        '<pre>' + esc(request.request) + '</pre></details>' +
        (names.length ? '<p>' + esc(names.join(" · ")) + '</p>' : "");
      chat.pending = request;
      send.disabled = false;
    } catch (e) {
      if (current()) node.innerHTML = '<p class="red" role="alert">' + esc(e.message) + '</p>';
    }
  }, 180);
}

function bindChat(item) {
  if (!$("chatSend")) return;
  const log = $("chatLog");
  if (log) log.scrollTop = log.scrollHeight;
  $("chatShare").addEventListener("change", e => {
    item.chat.share = e.target.checked;
    previewChat(item);
  });
  $("labPrompt").addEventListener("input", e => {
    item.prompt = e.target.value;
    previewChat(item);
  });
  $("labPrompt").addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !e.isComposing && !$("chatSend").disabled) {
      e.preventDefault();
      $("chatSend").click();
    }
  });
  previewChat(item);
}

async function chatAction(item, action) {
  if (!isDirect(item) || !item.chat) return;
  const chat = item.chat;
  if (action === "chat-explain") {
    if (item.prompt.trim()) return message("请先清空输入框，避免覆盖你的问题。");
    chat.share = $("chatShare").checked = true;
    $("labPrompt").value = "请用简单的话解释这份原生检查摘要，哪些问题还需要我确认？";
    $("labPrompt").dispatchEvent(new Event("input"));
    $("labPrompt").focus();
    return;
  }
  if (action === "chat-new") {
    clearTimeout(chat.timer);
    item.chat = null;
    item.prompt = "";
    item.error = "";
    if (item.draft) invalidateLab();
    renderLab();
    $("labPrompt")?.focus();
    return;
  }
  if (action !== "chat-send" || !chat.pending || chat.sending) return;
  const {ticket, prompt_sha256: consent} = chat.pending;
  const prompt = item.prompt.trim();
  chat.pending = null;
  chat.messages.push({user: true, text: prompt});
  chat.sending = item.working = true;
  if (item.draft) { item.draft = null; item.tab = "review"; }
  chat.error = "";
  item.prompt = item.error = "";
  renderLab();
  $("designEditor").inert = $("designResults").inert = true;
  try {
    const reply = await designRequest(item, "chat-send", {ticket, consent});
    chat.thread = reply.thread;
    chat.messages.push({text: reply.answer});
    chat.messages = chat.messages.slice(-20);
    chat.share = false;
    if (reply.draft) {
      item.draft = reply.draft;
      item.request = item.result = item.diff = null;
      item.tab = "review";
    }
  } catch (err) {
    chat.messages.pop();
    item.prompt = prompt;
    chat.error = err.message || "未收到回复，请检查连接。";
  } finally {
    chat.sending = item.working = false;
    if (labCurrent(item)) {
      $("designEditor").inert = $("designResults").inert = false;
      renderLab();
      if (!chat.error && item.draft) mobile("detail");
      else mobile("list");
      $("chatLog")?.scrollIntoView({block: "nearest"});
      if (!item.draft) $("labPrompt")?.focus({preventScroll: true});
    }
  }
}
