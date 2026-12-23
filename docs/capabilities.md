# 能力矩阵

十组 `examples` 的入口是在线嘉立创 EDA Pro CLI。没有 EDA 桥接时，该命令会明确失败，不会退回到 fixture。`ddr3` 是独立下载原始 KiCad 文件的专项，不能替代上述在线验收。

| ID | 能力 | 状态 | 说明 |
|---|---|---|---|
| CAP-01 | 打开真实 `.eprj3` | VERIFIED | 通过 `open --headless true` 打开隔离副本，并记录 session ID。 |
| CAP-02 | 工程/图页覆盖 | VERIFIED | 逐页等待就绪，检查工程索引和实际页面 UUID 一致。 |
| CAP-03 | 真实网表 | VERIFIED | 从 `sch_Netlist.getNetlist('JLCEDA')` 提取位号、引脚和网络。 |
| CAP-04 | 器件属性 | VERIFIED | 在线读取阻值、器件类型、唯一 ID、封装和必要属性。 |
| CAP-05 | 原生原理图 DRC | VERIFIED | 每个案例执行 `sch_Drc.check`，结果结构化写入报告；演示工程的可接受 warning 会显式标注。 |
| CAP-06 | 格式校验 | VERIFIED | 每个原理图先执行 `format validate`，错误和警告均阻断案例。 |
| CAP-07 | 语义 diff | VERIFIED | 比较两次在线提取，识别器件移除、阻值变化、网络端点和引脚变化。 |
| CAP-08 | 审批修复 | VERIFIED | `repair apply` 限白名单电阻；`repair pcb-apply` 限单个固定版本原生板的 19 段 SDC 线宽。隔离副本保存、重开与回归检查，原件哈希不变。 |
| CAP-09 | HTML 报告 | VERIFIED | 内嵌本次在线运行导出的 PNG，不引用用户原始路径。 |
| CAP-10 | 在线模型候选 | IN_PROGRESS | DeepSeek、Anthropic、OpenAI、Gemini、Mistral、Qwen 协议适配器可配置；真实成绩需现场 API 请求。 |
| CAP-11 | PCB 几何读回 | VERIFIED | USB/PCIe 案例从真实 PCB API 读回网络长度；源工程保存了走线和板框。 |
| CAP-12 | [原生 PCB DRC](native-pcb.md) | VERIFIED | 独立 `pcb-drc` 调用严格布尔检查和分组详情，计数到叶子对象；已跑三块作者原生板、H618 修复副本及四个演示变体。普通批量快照仍为 `NOT_RUN`。 |
| CAP-13 | [DT01 DDR3 参考板](ddr3.md) | VERIFIED（限定） | 读取指定版本 KiCad 5 PCB 与导出网表，检查字节分组、端点、标称阻值及平面几何；未在嘉立创 EDA 导入、未做时序签核。 |
| CAP-14 | 原生 H618 DDR3L 路径 | VERIFIED | 46 个网络，72 条控制器到接收端的平面路径。5 个差分对正负字段待复核。 |
| CAP-15 | 阻抗、SI、时序或实板测试 | NOT_TESTED | 约束和几何读数不是 TDR、场求解或实物测试。 |
