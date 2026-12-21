# 验收表

状态只使用 `TODO`、`IN_PROGRESS`、`VERIFIED`、`BLOCKED`；没有证据不标记
`VERIFIED`。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 真实接入 | VERIFIED | 官方 CLI 读取原生 `.eprj3`，公开 smoke test 与本仓库案例均得到真实网表。 |
| A02 | 提取完整性 | VERIFIED | 按页打开、等待一致性；缺页/不完整覆盖返回 UNKNOWN，三套案例均为完整覆盖。 |
| A03 | 语义 diff | VERIFIED | 三套真实 good/bad diff 分别定位器件删除/网络端点、阻值变化、引脚网络变化；跨复制工程 UUID 仍按位号和页稳定匹配。 |
| A04 | 确定性规则 | VERIFIED | 三套案例规则和 AI 生成规则均由同一确定性引擎执行，good 全 PASS、bad 出现预期 FAIL/UNKNOWN。 |
| A05 | AI 真实接入 | VERIFIED | Anthropic-compatible DeepSeek `deepseek-v4-pro[1m]` 实际返回候选规则；候选经过 DSL 校验并在 case 01 上执行为 11/11 PASS。 |
| A06 | 真实修复 | VERIFIED | case 02 隔离副本中真实更新 R1 47k→4.7k，保存、重开、独立重读后目标规则 PASS，报告 `VERIFIED_FIX`。 |
| A07 | 安全与回归 | VERIFIED | apply 强制 plan_id、plan hash、base hash、全量重检；原工程前后哈希一致，diff 只有批准的 `COMPONENT_VALUE_CHANGED`。 |
| A08 | 三套案例 | VERIFIED | `examples/01-i2c-pullup`、`02-resistor-regression`、`03-interface-pinmap` 均保留 good/bad 原生 `.eprj3` 及规则。 |
| A09 | 错误处理 | IN_PROGRESS | CLI envelope、缺页/歧义、陈旧计划、非法 AI schema 有阻断路径；更多 API 超时负向集成仍待扩展。 |
| A10 | 原生检查 | VERIFIED | 原生 DRC 真实运行并记录结构化结果：0 fatal/error、13 warnings；warnings 未被静默当作全通过。 |
| A11 | 开源交付 | IN_PROGRESS | 公开 GitHub 仓库、中文 README、许可、验收表和案例已准备；本轮提交推送后改为 VERIFIED。 |
| A12 | 演示 | VERIFIED | `docs/demo-script.md` 给出真实输入、失败、修复、重开、重验命令及证据路径。 |
