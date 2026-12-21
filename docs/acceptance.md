# 验收表

本表描述当前在线版本 0.3.0。案例必须连接本机嘉立创 EDA Pro CLI，不能用预设快照冒充真实运行。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 在线 EDA 运行 | VERIFIED | `hardwareci doctor --json` 已验证 4.1.126.e878aa07；`hardwareci examples` 逐案打开真实工程并关闭 session；证据在 `docs/evidence/online/`。 |
| A02 | 由简单到复杂的案例 | VERIFIED | 4 组真实 `.eprj3`：I²C 上拉、电阻回归、接口引脚、ESP32-C3 扩展板。 |
| A03 | 确定性规则 | VERIFIED | 正常版共 26 条规则通过；故障版准确命中 4 组人工标注的失败/未知结果。 |
| A04 | 语义 diff | VERIFIED | 阻值、元件移除、引脚网络和网络端点变化均来自两次在线提取。 |
| A05 | 原生 DRC | VERIFIED | 每个变体都执行 `format validate` 和原生 `sch_Drc.check`，严格 DRC 结果必须 PASS。 |
| A06 | 安全修复 | VERIFIED | 计划哈希、精确 diff、隔离副本、保存后重读和审批校验保留。 |
| A07 | 模型工作流 | IN_PROGRESS | 六种在线协议适配器和结构化候选校验可用；厂商成绩必须在配置密钥后现场请求，不能预先宣称。 |
| A08 | CI | VERIFIED | GitHub Actions 运行纯 Python 单元测试；真实 EDA 案例在 Windows + EDA 环境运行。 |
| A09 | HTML 报告 | VERIFIED | 在线运行生成单文件报告，内嵌真实 EDA 导出的 PNG、规则状态和 diff。 |
| A10 | 开源交付 | VERIFIED | [公开仓库](https://github.com/thisisneymar123/HardwareCI)、MIT、README、规则 schema 和 CI。 |
| A11 | 比赛视频/发布信息 | VERIFIED | [视频发布信息](video-release.md) 已准备，并原样包含 `#嘉立创EDA AI生态热身赛`。 |

当前案例验证的是原理图网表和规则逻辑，不等同于 PCB 场分析、阻抗实测、EMC、制造或协议认证。
