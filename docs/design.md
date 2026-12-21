# 实现设计

## 数据流

`examples/*/snapshot-{good,bad}.json` 是脱敏的 HardwareCI IR。运行器只读取这些文件，加载同目录的 `rules.yaml`，再交给规则引擎和 diff 引擎。没有 EDA session、文件复制、网络请求或用户路径。

快照必须有完整覆盖、唯一位号、唯一引脚号和可追溯的 `source.mode=offline`。缺数据不补猜，返回 `UNKNOWN` 或退出码 2。

## 高速规则

- `differential_pair`：声明 P/N 网络和每个端点，验证两条网络分别落在正确的器件引脚上。
- `length_match`：读取 fixture 中的 `length_mm`，计算两条线的 skew，并检查上下限。
- `impedance`：读取两条网络的 `impedance_ohm`，检查目标值和容差。

这些数字代表设计约束，不是仪器测量值，也不等于 USB/PCIe 认证或 SI sign-off。

## Diff

器件按 `refdes + page_id` 匹配，网络端点从组件引脚重新推导。端点集合相同而名称变化才报告 `NET_RENAMED`；走线长度、阻抗或 pair 元数据变化报告 `NET_PROPERTY_CHANGED`。工程副本路径不会进入语义比较。

## AI 边界

模型只生成规则候选。候选先过 JSON Schema，再检查位号、引脚和网络在离线快照中存在且唯一；同一确定性引擎分别跑正常/故障样本。模型不能覆盖 FAIL/UNKNOWN，也没有写工程的 API。

## 旧集成边界

仓库仍保留可选的 EasyEDA adapter，以便未来用户明确需要时单独验证真实 EDA；但它不再是案例、CI 或默认命令的一部分。半离线工程文件、原生截图和 EDA 回归脚本已删除。
