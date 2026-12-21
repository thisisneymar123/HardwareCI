# 能力矩阵

当前仓库的案例入口是在线嘉立创 EDA Pro CLI。没有 EDA 桥接时，案例命令会明确失败，不会退回到 fixture。

| ID | 能力 | 状态 | 说明 |
|---|---|---|---|
| CAP-01 | 打开真实 `.eprj3` | VERIFIED | 通过 `open --headless true` 打开隔离副本，并记录 session ID。 |
| CAP-02 | 工程/图页覆盖 | VERIFIED | 逐页等待就绪，检查工程索引和实际页面 UUID 一致。 |
| CAP-03 | 真实网表 | VERIFIED | 从 `sch_Netlist.getNetlist('JLCEDA')` 提取位号、引脚和网络。 |
| CAP-04 | 器件属性 | VERIFIED | 在线读取阻值、器件类型、唯一 ID、封装和必要属性。 |
| CAP-05 | 原生 DRC | VERIFIED | 每个案例执行 `sch_Drc.check`，结果必须可结构化读取且无严格违规。 |
| CAP-06 | 格式校验 | VERIFIED | 每个原理图先执行 `format validate`，错误和警告均阻断案例。 |
| CAP-07 | 语义 diff | VERIFIED | 比较两次在线提取，识别器件移除、阻值变化、网络端点和引脚变化。 |
| CAP-08 | 审批修复 | VERIFIED | 仅允许白名单电阻值操作，写入隔离副本后保存、重读和重检。 |
| CAP-09 | HTML 报告 | VERIFIED | 内嵌本次在线运行导出的 PNG，不引用用户原始路径。 |
| CAP-10 | 在线模型候选 | IN_PROGRESS | DeepSeek、Anthropic、OpenAI、Gemini、Mistral、Qwen 协议适配器可配置；真实成绩需现场 API 请求。 |
| CAP-11 | PCB 信号完整性 | NOT_TESTED | 当前适配器没有把 PCB 场分析、阻抗实测或 EMC 结果冒充已验证能力。 |
