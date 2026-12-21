# 验收表

状态只使用 `TODO`、`IN_PROGRESS`、`VERIFIED`、`BLOCKED`；没有证据不标记
`VERIFIED`。

| ID | 目标 | 状态 | 证据 |
|---|---|---|---|
| A01 | 真实接入 | IN_PROGRESS | `docs/capabilities.md` CAP-01/04/05；使用公开只读 smoke test。 |
| A02 | 提取完整性 | IN_PROGRESS | IR 保存页数与 unresolved；负向单元测试覆盖 incomplete -> UNKNOWN。 |
| A03 | 语义 diff | IN_PROGRESS | `tests/test_core.py` 覆盖格式噪声、值变化和引脚变化；未接真实三案例。 |
| A04 | 确定性规则 | IN_PROGRESS | 已实现四类结构规则；真实 EDA 规则案例待建。 |
| A05 | AI 真实接入 | TODO | 尚未配置获授权的模型 provider。 |
| A06 | 真实修复 | BLOCKED | 当前只生成 dry-run 计划；CAP-07/08 尚未获安全测试条件。 |
| A07 | 安全与回归 | IN_PROGRESS | 计划带 base hash，源项目不写入；全量回归待真实修复实现。 |
| A08 | 三套案例 | TODO | 尚未创建用户批准的原创低压 `.eprj3` good/bad 工程。 |
| A09 | 错误处理 | IN_PROGRESS | CLI envelope、缺页、歧义和无效规则有单元/代码路径。 |
| A10 | 原生检查 | TODO | 尚未查询并实测 ERC/DRC API。 |
| A11 | 开源交付 | IN_PROGRESS | 中文 README、许可、验收表和连续 Git 记录待提交。 |
| A12 | 演示 | TODO | 真实修复闭环完成后再录制。 |
