# M1–M4.5 复审

本审计把 `HardwareCI_AGENT_GUIDE.md` 的里程碑和仓库真实证据分开记录。`M4.5` 不是指南里的官方阶段，而是本项目在 M4 与发布前之间追加的功能强化阶段。

## M1 工程提取与 IR

**结论：VERIFIED。** `EasyEDAAdapter` 通过 `lceda-pro` headless session 读取工程索引、图页 UUID、JLCEDA 原理图网表、器件属性和原生原理图 DRC。格式校验、覆盖完整性、唯一位号和引脚完整性在进入规则引擎前执行。在线证据见 [`docs/evidence/online-six-20261221`](evidence/online-six-20261221/)，客户端为 EasyEDA Pro 4.1.126。

本轮额外核对了 PCB：USB/PCIe 工程的网络长度由 `pcb_Net.getAllNets()` 在线读回，并把原始 mil 和归一化 mm 一起记录。空 PCB 不再触发 headless 枚举，避免把宿主等待误报成成功。

## M2 Diff + Rule Engine

**结论：VERIFIED。** 语义 diff 对器件值、器件移除、网络端点、引脚映射、PCB 长度和设计阻抗分别出事件；微小的浮点取整噪声（长度绝对差不超过 0.001mm）不会产生假事件。当前规则覆盖 `component_value`、`pin_connected_to`、`passive_between`、`nets_distinct`、`differential_pair`、`length_match`、`impedance` 和 `native_drc`。

新增历史六组的故障期望由人工标注文件维护，在线运行得到：正常版 40 条规则全部 PASS；故障版分别命中阻值变化、R2 缺失、SPI MOSI/MISO 互换、去耦/上拉变化、USB D− 长度/阻抗约束和 PCIe RX 误接/长度变化。原有四组仍保留并纳入十组回归套件。

复审还修正了标准 Agent benchmark 的第一题：原提示检查 SDA，但配套坏例删除的是 SCL，导致正确答案无法得分；现在提示与坏例一致检查 SCL。第二题明确写出 2.2kΩ–10kΩ 范围，测试 fixture 同步删除 R2 以覆盖真实负向路径。

## M3 Repair + Agent

**结论：PARTIAL / 核心修复 VERIFIED。** `02-resistor-regression` 的隔离副本完成过一次真实属性修复：R1 `47kΩ → 4.7kΩ`，保存、重开、重读后目标规则 PASS，源工程哈希不变，报告为 `VERIFIED_FIX`。计划哈希为 `c190a27bb23629baa4042a781d5b30dbb4431925c3f58e764bbdc21bf174408f`。该计划由测试流程自动取得哈希并执行，不应表述为用户逐项人工签批。

Agent 侧已具备 DeepSeek、Anthropic、OpenAI、Gemini、Mistral、Qwen 的协议适配、脱敏快照、JSON Schema 校验、目标存在性检查和确定性评分；本次没有使用付费外部 API，因此真实模型成绩仍是 `IN_PROGRESS`，不能用 mock 结果代替。

## M4 完整案例与集成

**结论：PARTIAL。** 十组（四组既有基线 + 六组历史案例）均能按 README 通过真实 EDA 重跑；`python -m pytest -ra` 的纯 Python 套件通过，在线集成测试在当前 Windows + EasyEDA Pro 环境通过。错误覆盖包括缺失器件、未知目标、非法规则、输出目录已存在、计划哈希变化和持久化失败阻断。

原理图 DRC 是每个变体的硬证据。高速板的 PCB 几何和网络长度已真实读回，但批量快照不自动执行详细 PCB DRC（报告为 `NOT_RUN`），阻抗仅为显式设计约束。因此 M4 不能宣称整板 DRC、场分析、EMC 或制造就绪。

## M4.5 功能强化（项目扩展）

**结论：VERIFIED（范围受限）。** 以历史提交 `1e2709d` 的六组规则/期望为设计依据，重新生成了六组原生 `.eprj3` good/bad 工程，避免恢复离线 JSON fixture。USB/PCIe 工程经 EasyEDA Pro typed API 导入原理图变更、保存真实 PCB 走线、端点过孔和板框；在线套件重新提取并验证长度差、端点配对、坏例变化和 sidecar 约束来源。

该阶段明确不包含：自动布线、阻抗场求解、板厂实测、生产 DRC 通过、云端发布成功。上述能力若未取得新鲜现场证据，必须保持 `NOT_TESTED` 或 `BLOCKED`。

## 复审后的下一步

1. 在已登录的全在线嘉立创 EDA 窗口中导入一个合并演示归档，并保存工程 UUID、文档清单、逐页回读和 DRC 结果。
2. 取得至少一个真实模型的现场 benchmark 记录，再把 M3/A05 从 `PARTIAL` 提升。
3. GitHub 已通过 API 正常提交并核对远端 commit `309226936354cf01dcabca5a825031b82706d55f` 与 Actions 成功；A11 已提升为 `VERIFIED`。
