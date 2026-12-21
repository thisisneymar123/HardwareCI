# 能力矩阵

当前仓库的回归入口是全离线 fixture。它不要求安装嘉立创 EDA、不启动 EDA、不读取用户工程。

| ID | 能力 | 状态 | 说明 |
|---|---|---|---|
| CAP-01 | 离线 IR 读取 | VERIFIED | 对 `schema_version=1`、覆盖范围、位号、引脚和网络做结构校验。 |
| CAP-02 | 器件值约束 | VERIFIED | 阻值/电容值解析为 SI，单位不明确或类型不匹配返回 UNKNOWN。 |
| CAP-03 | 接口映射 | VERIFIED | `pin_connected_to`、`nets_distinct` 覆盖 I²C、SPI、USB 和 PCIe 端点。 |
| CAP-04 | 无源路径 | VERIFIED | `passive_between` 覆盖 I²C 上拉、电源去耦和复位上拉。 |
| CAP-05 | 高速差分对 | VERIFIED | `differential_pair` 验证 P/N 端点和每条网络的端点数量。 |
| CAP-06 | 长度匹配 | VERIFIED | `length_match` 验证长度字段、最大 skew 和可选长度上下限。 |
| CAP-07 | 阻抗约束 | VERIFIED | `impedance` 验证两条网络的目标值与容差。 |
| CAP-08 | 语义 diff | VERIFIED | 识别网络改名、端点变化、器件变化以及长度/阻抗属性变化。 |
| CAP-09 | HTML 报告 | VERIFIED | 单文件、无外部请求，内嵌离线 SVG 图和规则详情。 |
| CAP-10 | 模型候选 | VERIFIED | 六种协议适配器、对象校验、离线归档回放和模拟故障测试。 |
| CAP-11 | 原生 EDA 读取 | NOT PART OF OFFLINE GATE | 适配器代码仍保留为可选集成，但当前案例、CI 和报告不依赖它。 |
| CAP-12 | PCB 制造/信号完整性 | NOT TESTED | 离线规则不能替代布局、场分析、EMC、热和制造审核。 |
