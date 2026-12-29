# 验收表

本表对应 `HardwareCI_AGENT_GUIDE.md` 的 A01–A12，当前包版本为 `0.4.0`。原生检查必须连接本机嘉立创 EDA Pro CLI。复算已存的原生快照只证明规则、差异和报告可复现，不算一次新的 EDA 运行。M1–M4.5 复审见 [`milestones-audit.md`](milestones-audit.md)。

**0.4.0 工作台与交付**：[引导式浏览器回归](../tests/test_workbench_browser.py)覆盖 10 组内置候选、确认前不执行、案例 02 的两版结果和窄屏布局。[Windows 免安装包验证](../tests/test_windows_bundle.py)覆盖独立解压、端口冲突、MCP 连接和原理图快照测试。见[复现方法](install.md#构建与验证免安装包)。

[直聊回归](../tests/test_chat.py)使用受控回复，覆盖多轮追问、发送范围、一次性确认、CLI 登录类型和候选不自动执行。它不是厂商盲测。[检查进度](../tests/test_audit_progress.py)和[板图预览](../tests/test_workbench.py)分别验证初读不签发通过、输入变更时停止复用，不用预览代替原生证据。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 真实接入 | VERIFIED | `doctor` 识别 EasyEDA Pro 4.1.126；十组工程逐案 headless 打开、提取、关闭 session；证据在 [`docs/evidence/online-six-20261221`](evidence/online-six-20261221/)。 |
| A02 | 提取完整性 | VERIFIED | 工程索引与图页 UUID 对账，完整网表覆盖、唯一位号、物理引脚和格式校验失败即阻断；缺失目标不会 PASS。 |
| A03 | 语义 diff | VERIFIED | 在线 diff 定位阻值、器件移除、SPI/PCIe 引脚、网络端点、USB/PCIe 长度和阻抗约束变化；浮点取整噪声有容差。 |
| A04 | 确定性规则 | VERIFIED | 8 类规则可重复执行；正常版 10 组共 66 条规则 PASS，故障版按人工 `expected.json` 命中 FAIL/UNKNOWN。 |
| A05 | AI 真实接入 | VERIFIED | [OpenAI Codex 会话转交记录](evidence/agent-handoff-20261227/run.json)与[已确认规则](evidence/agent-handoff-20261227/rules.yaml)：校验候选、人工确认、两份原生快照复算，正常 2 PASS、故障 2 FAIL。不是直连厂商实测或盲测，未执行修复。 |
| A06 | 真实修复 | VERIFIED | 真实 EDA 隔离副本完成 R1 阻值修复，以及经明确审批的 H618 SDC 线宽修复。保存重开后 PCB DRC 19 → 0，原件哈希不变。[证据](evidence/native-pcb-20261223/summary.json) |
| A07 | 安全与回归 | VERIFIED | 默认 dry-run，规则和修复独立授权。[审批与回放测试](../tests/test_design_lab.py)覆盖跨版本、错误指纹、重复使用和记录被改动；[原生 PCB 复验](evidence/native-pcb-20261223/summary.json)核对源哈希与变更。 |
| A08 | 三套案例 | VERIFIED | 保留原有四组，并新增历史六组 good/bad 原生 `.eprj3`；在线报告记录真实网表、规则结果和差异。 |
| A09 | 错误处理 | VERIFIED | 非法规则、重复位号、缺页、目标不存在、输出目录已存在、计划过期、CLI/持久化失败均阻断或返回 UNKNOWN/ERROR。 |
| A10 | 原生检查 | VERIFIED | 逐页原理图检查，另以 [`pcb-drc`](native-pcb.md) 实测原生 PCB 严格检查和完整分组明细；普通批量快照仍不自动做 PCB DRC。未实测阻抗。 |
| A11 | 开源交付 | VERIFIED | MIT、中文 README、验收表、标准 Agent 流程和视频发布信息已同步到公开仓库；远端 `main` 与对应 Actions 已核对成功。 |
| A12 | 运行演示 | IN_PROGRESS | 已有[操作步骤](workbench.md#设计测试)、[候选与判定记录](models.md#无需新增-api-key-的-agent-协作)和[发布文案](video-release.md)。尚缺展示实际输入、失败、独立批准修复和重开复验的完整视频。 |

## 重要边界

- [MCP 设计审核](mcp.md)：已用独立工作目录、真实 stdio 客户端和浏览器回放公开案例 02。覆盖分享预览、规则确认、跨连接拒绝、报告回传及无写入票据。不代表另一次真实模型生成、盲测、现场 EDA 重检或改板。

六家厂商协议适配不代表六家模型都完成了实测。多模型同题评测独立于 A05，见[标准流程](standard-agent-test.md)。原理图修复不等于已同步 PCB。

USB/PCIe 工程是真实 EasyEDA PCB 走线演示，但不保证阻抗、串扰、EMC、制造、协议认证或人体/电气安全。`hardwareci-constraints.json` 只代表可追踪设计约束，不能替代 TDR 或板厂报告。
