# EDA 能力矩阵

客户端实测日期：2026-12-21（本机 Windows）。客户端帮助头显示
`JLCEDA Pro 4.1.126.e878aa07`；`doctor` 返回 `ok: true`、`connected: true`、
`bridgeVersion: 4.1.126.e878aa07`、`versionMatch: true`。PowerShell 直接调用
无法捕获 stdout，改用 `cmd.exe /d /c` 后得到 JSON。

脱敏证据保存在 `docs/evidence/`。公开 X86-PC smoke test 产生了 1,097 个
器件、35/35 个已加载图页；本仓库另有 HardwareCI 自建低压小工程的三套
good/bad 原生案例、DRC 结果、修复重开报告和模型规则候选。所有会话均由
CLI 创建并在证据中确认关闭。

| ID | 能力 | 状态 | 证据/限制 |
|---|---|---|---|
| CAP-01 | 打开 `.eprj3` | VERIFIED | 只读打开公开 `X86-PC-eprj3.eprj3`，得到 CLI session ID；随后用 `session close --destroy` 关闭。 |
| CAP-02 | 列出板卡、原理图、图页 | VERIFIED | `dmt_Project.getCurrentProjectInfo`、`dmt_Board.getAllBoardsInfo`、`dmt_Schematic.getAllSchematicPagesInfo`；样例有 35 页。 |
| CAP-03 | 打开并等待图页 | VERIFIED | `dmt_EditorControl.openDocument` + `waitForDocumentReady` 返回 tab ID 和 `true`。 |
| CAP-04 | 导出真实网表 | VERIFIED | `sch_Netlist.getNetlist('JLCEDA')` 返回 JSON 网表；样例第一页调用得到约 4.35 MB 的工程网表。 |
| CAP-05 | 读取器件/引脚/属性 | VERIFIED | `sch_PrimitiveComponent.getAll('part')` 与 `getAllPinsByPrimitiveId` 返回位号、值、器件 ID、字符串引脚号和网络名。 |
| CAP-06 | 原生 ERC/DRC | VERIFIED | `sch_Drc.check(true,false,true)` 在 HardwareCI 低压工程的两页上返回结构化结果；0 error、13 warn。warnings 由规则显式区分，不能宣传为制造安全。 |
| CAP-07 | 修改已有电阻属性 | VERIFIED | 隔离副本中用 `sch_SourcePrimitiveComponent.update` 将 R1 从 47k 改为 4.7k，`get` 重读确认。 |
| CAP-08 | 保存、重开、持久化 | VERIFIED | `SCH_Document.save`、`waitForPersistReady`、`waitForAllDocsConsistent` 后关闭会话，再由独立 snapshot 会话重开，值仍为 4.7k。 |
| CAP-09 | 新增无源器件/连线 | VERIFIED | 新建隔离低压工程，放置 R1/R2/J1 与四条源导线；重开网表确认 3 个器件及 3V3/SDA/SCL 端点。 |
| CAP-10 | PCB 同步 | NOT_TESTED | 本版本只验证原理图修复；未执行从原理图导入 PCB 变更。 |
| CAP-11 | headless/CI | VERIFIED | `open --headless true` 在上述只读 smoke test 中成功；登录/库缓存依赖仍需独立记录。 |
| CAP-12 | 截图/局部图 | NOT_TESTED | 当前交付用网表和 DRC 证据；尚未接入截图导出。 |

## 真实证据限制

公开 smoke test 仍仅用于验证 CLI/API 通路。三套低压案例由本次运行在本机
新建并复制到 `examples/`，不含用户原有工程；它们只覆盖低压结构约束，不能
证明整板可制造、信号完整性、EMC、功能安全或人体使用安全。
