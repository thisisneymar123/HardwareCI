# 实现设计

## 数据流

`EasyEDAAdapter` 只负责调用官方 CLI、打开隔离会话、逐页等待就绪并
读取 `JLCEDA` 网表。它不做“这个电路是否正确”的判断。网表进入
`ir.normalize` 后生成确定性 JSON：引脚编号始终是字符串，原始值和可解析
的 SI 数值同时保留，页覆盖不完整会留在 `coverage` 中。

规则引擎和 diff 引擎只接受这个 IR，不直接解析画布图片，也不执行 YAML
中的任意代码。失败、缺页、歧义和不支持的原生检查有不同状态，不能被
模型或默认值改成 PASS。

## CLI 约束

官方客户端的本机帮助写明 PowerShell 不捕获 stdout，因此适配器通过
`cmd.exe` 调用并解析 JSON envelope。`ok: true` 只表示调用代码执行了；
适配器还检查业务返回对象、页就绪状态和网表非空。

## 当前边界

真实 `set_component_value` API 的写入、保存重开和全量回归尚未接入。当前
repair 子命令只生成带工程 hash、前置条件和 approval 标志的 dry-run 计划。
