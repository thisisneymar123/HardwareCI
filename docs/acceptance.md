# 验收表

本表描述全离线版本 0.2.0。旧的半离线 EDA 案例和原生截图证据已从工作树删除。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 全离线运行 | VERIFIED | `hardwareci examples` 只读取 `examples/*/snapshot-*.json`，无 EDA 会话、登录或网络。 |
| A02 | 由简单到复杂的案例 | VERIFIED | 6 组场景：单电阻、I²C、SPI、电源、USB2 高速、PCIe x1 高速载板。 |
| A03 | 确定性规则 | VERIFIED | 34 条正常版规则通过；故障版 10 FAIL、1 UNKNOWN，结果由 `src/hardwareci/examples.py` 精确门禁。 |
| A04 | 语义 diff | VERIFIED | 阻值、元件移除、引脚网络、网络端点、长度和阻抗属性均有可重放差异事件。 |
| A05 | 高速约束 | VERIFIED | `differential_pair`、`length_match`、`impedance` 规则覆盖 USB2 和 PCIe x1 fixture。 |
| A06 | 错误处理 | VERIFIED | 缺页/不完整覆盖、未知网络、缺失长度/阻抗、重复对象、非法规则和模型提示注入均有测试。 |
| A07 | 模型工作流 | IN_PROGRESS | 6 个协议适配器和离线归档回放可用；新版联网四题尚未得到用户授权，不能宣称厂商通过。 |
| A08 | 安全修复 | IN_PROGRESS | 计划哈希和精确 diff 逻辑保留；全离线版不对任何用户工程写入，不把 fixture 充当真实 EDA 修复。 |
| A09 | CI | VERIFIED | GitHub Actions 运行 `pytest`、6 组离线案例和模型归档回放。 |
| A10 | HTML 报告 | VERIFIED | 单文件报告含版本切换、规则状态、差异列表和离线 SVG 板图；无需本地服务器。 |
| A11 | 开源交付 | VERIFIED | [公开仓库](https://github.com/thisisneymar123/HardwareCI)、MIT、README、规则 schema 和 CI。 |
| A12 | 比赛视频/报名 | TODO | 尚未录屏，也没有代用户报名。 |

高速检查是设计意图约束，不是 PCB 实测、阻抗仿真、EMC、制造或协议认证结论。
