# 用 MCP 从对话发起硬件测试

如果只是想在工作台里提问或继续追问，直接使用[工作台直聊](workbench.md#设计测试)，不需要本页的注册步骤。以下说明针对想从**外部 Agent 会话**调用 HardwareCI 的用户。

**你描述要求，Agent 写候选，你确认，HardwareCI 判定。** MCP 免去了手动复制请求和 JSON，不替你批准规则，也不会把整个工程发给模型。它使用当前 Agent 的模型，不要求新增厂商 API Key；会话自身的用量按该服务计算。

## 接入 Codex

**Windows 快速接入**：先将 [免安装 ZIP](install.md#windows-免安装) 完整解压到固定位置。双击 `HardwareCI.cmd` 启动工作台，再双击 `Connect-Codex.cmd`。确认路径无误才输入 `Y`。需要能找到 `codex.exe`，不会替换其他同名配置。新开一个 Codex 会话，请它「调用 hardwareci_status 检查连接」。显示 `connected` 且地址与当前工作台相同，才说明两者已连通。其他 MCP 客户端可在解压目录运行 `.\HardwareCI.cmd --config` 获取适配本机路径的标准输入输出配置。

**已经接入就不必重复注册。** 下面是从源码手动配置的另一种方式；不要把它的 `runs` 路径和免安装版混用。

从可信的 HardwareCI 仓库根目录执行以下 PowerShell 命令，需要 Python 3.11+、Codex CLI。第一次注册前，若已有名为 `hardwareci` 的配置，先用 `codex mcp get hardwareci` 核对，不要覆盖别人的配置。

```powershell
$root = (Get-Location).Path
$py = Join-Path $root 'work\mcp-runtime\Scripts\python.exe'
python -m venv work\mcp-runtime
& $py -m pip install -e '.[mcp]'
codex mcp add hardwareci -- $py -I -X utf8 -m hardwareci mcp --runs "$root\runs" --root $root --start-ui
codex mcp get hardwareci
```

新开一次 Codex 会话，先说「调用 hardwareci_status」。若工具未出现，重启客户端再检查 [Codex MCP 设置](https://developers.openai.com/codex/mcp/)。`offline` 且 `can_start_on_prepare=true` 只表示此刻没有工作台，第一条设计请求会按需启动临时工作台，并返回链接。

日常使用建议从仓库根目录独立启动工作台，可保留多个会话共享的窗口：

```powershell
& $py -I -X utf8 -m hardwareci ui --runs "$root\runs" --open
```

两端的 `--runs` 必须是同一个可信本机目录。独立工作台默认在 [127.0.0.1:8765](http://127.0.0.1:8765/)，临时工作台使用空闲端口、随 stdio 进程结束。只开一个工作台即可。打开多个时请给 MCP 启动参数加 `--port 8765` 指明目标。`--start-ui` 可省略，省略后 MCP 不会自行启动工作台。

工作台重启后，MCP 服务会在首次 `hardwareci_status` 遇到旧连接失效时尝试重新查找一次。它不会重发设计要求或审批。未确认的旧请求不会随重启恢复，请先核对状态和已有记录。升级前已打开的 AI 会话可能还在用旧版服务，需新开会话。

**其他客户端**：这是标准 stdio 服务，不是 HTTP MCP 地址。以独立虚拟环境中 Python 的绝对路径为 `command`，逐项传以下 `args`（示例目录需替换）。无需传模型密钥或浏览器凭据。

```json
{
  "command": "D:/HardwareCI/work/mcp-runtime/Scripts/python.exe",
  "args": ["-I", "-X", "utf8", "-m", "hardwareci", "mcp", "--runs", "D:/HardwareCI/runs", "--root", "D:/HardwareCI", "--start-ui"]
}
```

## 试一块板

可以直接在会话提问，也可以在工作台选「AI 对话 → MCP · 外部对话 → 复制给 AI 的提问」。后者只是准备好提问文本，要由你粘贴到已接入的会话里。工作台右上角的「MCP」是请求收件箱，不是聊天窗口。

**公开案例**，在对话中说：

> 请用 HardwareCI MCP 检查公开案例 02。R1 必须是 4.7 kΩ；3V3 与 I2C_SDA 之间至少有一只 2.2–10 kΩ 的电阻。提交这两条候选，等我在工作台确认后再给出结果。

1. 打开 Agent 返回的 `review_url`，或在已打开的工作台右上角点 MCP。核对故障版、正常版基线、两条规则及其单位。
2. 点「确认规则并运行」。正常版 2 条通过；故障版 R1 为 47 kΩ，阻值过大，符合范围的上拉电阻为 0，两条都失败。它们指向同一个变化。
3. 在原会话中让 Agent 取结果。预览建议把 R1 改回 4.7 kΩ，`applied=false`。这里复用两份真实 EDA 归档，不是重跑 EDA。

**自己的工程**：

1. 在工作台[从嘉立创 EDA 导入](workbench.md#从-eda-导入)或打开本机工程，完成原生检查或复用匹配的已核验快照。
2. 在对话中说「用 HardwareCI 检查我导入的板，确认 R27 是 10 kΩ，不要用公开案例」。请换成板上真实位号。不要粘贴私密网表或访问凭据。
3. 工作台弹出「授权读取」。选择快照和可选基线，核对位号、器件类型、引脚号和网络清单。点「允许本次读取」只分享预览中的目标，不授权测试。选择有变需重新核对。不匹配时请让 Agent 澄清要求。
4. Agent 提交候选后核对规则。点「拒绝」终止；点关闭只收起弹窗。点「确认规则并运行」才在本机保存规则、测试、比较，并把逐条状态、相关数值和有限的修复预览交回该连接。完整报告留在 `runs/design/<运行编号>/`。

只有明确指定的公开编号 `01` 至 `10` 可跳过读取授权，且两份快照必须逐项匹配已固定指纹的公开归档。重新提取的同名工程可能不匹配，此时不要指定公开编号，改由用户确认快照。未确认身份、范围或覆盖度时，不得猜测板卡或将未知算成通过。

## Agent 约定

| 工具 | 参数和动作 |
| --- | --- |
| `hardwareci_status` | 无参数。查询工作台、可用公开案例及本连接的请求。不会列出私有工程。 |
| `hardwareci_prepare` | `requirement` 为原始要求。仅明确指定公开案例时传 `public_case: "02"` 等两位编号。`needs_context` 时把链接交给人；`ready` 才能使用 `targets` 和 `rule_format`。 |
| `hardwareci_propose` | 提交 `request_id` 和 `rules` 数组，1 至 32 条，使用 SI 数值、字符串引脚号、唯一规则 ID。不要附加外层 JSON、严重性、来源或判定。只允许已分享的目标。 |
| `hardwareci_result` | 原连接传 `request_id` 和可选 `wait_seconds`（0 至 20）。`needs_review` 只是待确认；只有 `completed` 的 `result` 是测试结果。保留 FAIL、UNKNOWN、ERROR 的区别。 |
| `hardwareci_cancel` | 原连接撤回未结束的请求，不删除已保存记录。 |

`needs_context` 或 `needs_review` 时应把审核链接发给人并等待，不能用浏览器自动化、Shell、HTTP 或其他工具代替人批准。超时后查同一请求，不重复提交。如果对话已结束、传输已重连或请求超过 15 分钟，请重新提要求；不同连接不能接管旧请求。切换快照会使旧授权失效。工作台重启会清空未完成的请求，已保存的记录仍在。

## 范围与验证

- 服务只通过标准输入输出与 Agent 通信，本机工作台仅监听 `127.0.0.1`。`runs/.mcp/` 是连接凭据目录，不要提交、打包、共享或放到公用同步目录。不要向外网转发工作台端口。
- MCP 不提供任意文件读取、Shell、模型直连、EDA 操作、审批或写入工具。这限制的是这五个工具，不是操作系统沙箱。若其他工具能直接访问用户文件、浏览器或终端，应另外限制它们。已发送到对话中的内容也受所选 Agent 的数据策略约束。
- 关闭本次工作台的接口：`hardwareci ui --no-mcp`。从 Codex 移除注册：`codex mcp remove hardwareci`。仅关一个窗口不阻止已配置 `--start-ui` 的其他连接启动新工作台。
- [协议测试](../tests/test_mcp_stdio.py) 与 [审批边界测试](../tests/test_mcp_bridge.py) 使用临时目录、真实 stdio 和公开案例，模拟浏览器点击只发生在测试环境。未调用付费模型，未修改 EDA 原件。不是厂商盲测。真实候选来源和对照报告见[案例 02](models.md#无需新增-api-key-的-agent-协作)。

```powershell
& $py -m pip install -e '.[dev]' playwright
$env:HARDWARECI_UI_RUNS = 'runs'
& $py -m pytest tests/test_mcp_bridge.py tests/test_mcp_stdio.py
```

浏览器用例默认使用已安装的 Microsoft Edge；未设置 `HARDWARECI_UI_RUNS` 时跳过。即使设置，MCP 集成测试仍只读公开样例，结果写入测试临时目录。
