# 验收表

本表对应 `HardwareCI_AGENT_GUIDE.md` 的 A01–A11，当前包版本以仓库 `0.2.0` 为准。案例必须连接本机嘉立创 EDA Pro CLI，不能用预设快照冒充真实运行。M1–M4.5 复审见 [`milestones-audit.md`](milestones-audit.md)。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 真实接入 | VERIFIED | `doctor` 识别 EasyEDA Pro 4.1.126；十组工程逐案 headless 打开、提取、关闭 session；证据在 [`docs/evidence/online-six-20261221`](evidence/online-six-20261221/)。 |
| A02 | 提取完整性 | VERIFIED | 工程索引与图页 UUID 对账，完整网表覆盖、唯一位号、物理引脚和格式校验失败即阻断；缺失目标不会 PASS。 |
| A03 | 语义 diff | VERIFIED | 在线 diff 定位阻值、器件移除、SPI/PCIe 引脚、网络端点、USB/PCIe 长度和阻抗约束变化；浮点取整噪声有容差。 |
| A04 | 确定性规则 | VERIFIED | 8 类规则可重复执行；正常版 10 组共 66 条规则 PASS，故障版按人工 `expected.json` 命中 FAIL/UNKNOWN。 |
| A05 | AI 真实接入 | IN_PROGRESS | 六种厂商协议适配和结构化候选校验可用；本轮未发起付费模型请求，不能宣称真实模型成绩。 |
| A06 | 真实修复 | VERIFIED | 真实 EDA 隔离副本完成 R1 `47kΩ → 4.7kΩ`，保存重开重读后 PASS；源哈希不变，计划哈希见 `docs/milestones-audit.md`。 |
| A07 | 安全与回归 | VERIFIED | 修复默认 dry-run、计划哈希/前置条件/目标白名单检查；纯 Python 40 项通过，在线十组集成通过，原工程不写入。 |
| A08 | 三套案例 | VERIFIED | 保留原有四组，并新增历史六组 good/bad 原生 `.eprj3`；在线报告记录真实网表、规则结果和差异。 |
| A09 | 错误处理 | VERIFIED | 非法规则、重复位号、缺页、目标不存在、输出目录已存在、计划过期、CLI/持久化失败均阻断或返回 UNKNOWN/ERROR。 |
| A10 | 原生检查 | PARTIAL | 每个变体运行原生原理图 DRC；高速板 PCB 几何/长度真实读回，但批量详细 PCB DRC 保持 `NOT_RUN`，阻抗为设计约束而非实测。 |
| A11 | 开源交付 | VERIFIED | MIT、中文 README、验收表、标准 Agent 流程和视频发布信息已同步到公开仓库；远端 `main` 为 `309226936354cf01dcabca5a825031b82706d55f`，对应 Actions 已成功。 |

## 重要边界

USB/PCIe 工程是真实 EasyEDA PCB 走线演示，但不保证阻抗、串扰、EMC、制造、协议认证或人体/电气安全。`hardwareci-constraints.json` 只代表可追踪设计约束，不能替代 TDR 或板厂报告。
