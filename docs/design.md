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

官方客户端的本机帮助写明 PowerShell 不捕获 stdout，因此适配器优先直接
调用已解析到的 Windows `.exe`（PATH shim 才回退到 `cmd.exe`）并解析 JSON
envelope。`ok: true` 只表示调用代码执行了；
适配器还检查业务返回对象、页就绪状态和网表非空。

## 当前边界

`set_component_value` 是当前唯一 allow-list 修复操作。`repair apply` 先检查
plan ID、plan hash 和源工程 hash，再复制到一个新目录；它通过 Source API
修改真实属性，调用 `save`、`waitForPersistReady` 和
`waitForAllDocsConsistent`，关闭后重新打开，独立提取网表，运行全量规则和
semantic diff。只有目标规则通过、没有新增阻断问题、变化严格落在批准范围
内才返回 `VERIFIED_FIX`。

AI provider 只生成 schema/DSL 校验后的规则候选。模型不接触 EDA 写 API，
也不能覆盖确定性规则结果。
