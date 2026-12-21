# 验收表

2026-12-21，功能增强版 0.2.0。下表把本版实测与旧版记录分开；未完成正式发布、视频或报名。

| ID | 目标 | 状态 | 本版证据 |
|---|---|---|---|
| A01 | 真实接入 | VERIFIED | [8 份快照及 EDA 原图](evidence/m45/)，客户端 4.1.126.e878aa07；保留版本、命令、会话 ID 和关闭结果。 |
| A02 | 提取完整性 | VERIFIED | 逐页取得唯一 ID，关联整张原理图的单次网表；校验索引、图页和器件归属。不支持跨多个原理图混合。 |
| A03 | 语义 diff | VERIFIED | 四组差异分别为 3、1、3、4 项。相同网络增减端点也可检出；单纯改名不重复报接线变化。 |
| A04 | 确定性检查 | VERIFIED | 正常版共 26 PASS。故障版 19 PASS、6 FAIL、1 UNKNOWN，各组精确结果由 [用例门禁](../src/hardwareci/examples.py) 校验。 |
| A05 | AI 工作流 | IN_PROGRESS | [历史真实 DeepSeek 候选](evidence/ai-case01-rules.json) 是 9 条，不是 11 条；在新版 01 正常版回放 9/9 通过。新版本同题联网验证待授权。 |
| A06 | 实际修复 | IN_PROGRESS | 当前 02 可生成精确的 47kΩ → 4.7kΩ 计划。新版不沿用旧版写入审批，不把正常版充当修复结果。 |
| A07 | 审批与重验 | IN_PROGRESS | 完整哈希、固定料号、过期规则、隔离路径、写入失败和精确 diff 均有[测试](../tests/test_regressions.py)。新版实际写入和重开待独立审批。 |
| A08 | 案例 | VERIFIED | [4 组 8 个独立工程](../examples/)，均包含预期行为、规则与原始图页。 |
| A09 | 错误处理 | VERIFIED | [回归测试](../tests/test_regressions.py)、[模型异常测试](../tests/test_agent.py)：超时、会话清理、歧义、缺页、空 DRC、非法候选及篡改计划。 |
| A10 | 原生 DRC | VERIFIED | 8 份原理图均为 0 fatalError、0 error、0 warn。格式校验每个文件有 1 条跨文件引用信息，不是 DRC 警告。 |
| A11 | 开源交付 | VERIFIED | [公开仓库](https://github.com/thisisneymar123/HardwareCI)、README、MIT 许可、CI、版本历史。 |
| A12 | 视频 | TODO | [演示脚本](demo-script.md) 不是录屏，未标记完成。 |
| P1 | 离线 HTML | VERIFIED | 真实原图、版本切换、故障位置、规则与变更；支持直接导出单项目报告。 |
| P1 | 多模型 | IN_PROGRESS | [6 个预设](models.md) 有离线协议测试，暂不宣称任何一家通过新版 4 题实测。 |

[历史案例记录](evidence/real-cases-20261221.json) 对应旧版，不能作为新版通过凭证。
旧 02 的库器件元数据与演示阻值含义不一致，故不再使用其修复产物。所有演示均不代表投产结论。
