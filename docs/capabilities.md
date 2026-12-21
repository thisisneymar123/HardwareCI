# EDA 能力矩阵

客户端实测日期：2026-12-21（本机 Windows）。客户端帮助头显示
`JLCEDA Pro 4.1.126.e878aa07`；`doctor` 返回 `ok: true`、`connected: true`、
`bridgeVersion: 4.1.126.e878aa07`、`versionMatch: true`。适配器用 Python 直接执行原生程序并解析 stdout，不通过 shell。
[本版快照](evidence/m45/) 记录了单页原生案例；[旧版公开工程探测](evidence/cap-01-05-public-sample.json)
仅证明接口通路，并不意味着已经验证任意大型工程或全部分层设计。

| ID | 能力 | 状态 | 证据/限制 |
|---|---|---|---|
| CAP-01 | 打开 `.eprj3` | VERIFIED | 只读打开公开 `X86-PC-eprj3.eprj3`，得到 CLI session ID；随后用 `session close --destroy` 关闭。 |
| CAP-02 | 列出板卡、原理图、图页 | VERIFIED | `dmt_Project.getCurrentProjectInfo`、`dmt_Board.getAllBoardsInfo`、`dmt_Schematic.getAllSchematicPagesInfo`；样例有 35 页。 |
| CAP-03 | 打开并等待图页 | VERIFIED | `dmt_EditorControl.openDocument` + `waitForDocumentReady` 返回 tab ID 和 `true`。 |
| CAP-04 | 导出真实网表 | VERIFIED | `sch_Netlist.getNetlist('JLCEDA')` 返回 JSON 网表；样例第一页调用得到约 4.35 MB 的工程网表。 |
| CAP-05 | 读取器件/引脚/属性 | VERIFIED | `sch_PrimitiveComponent.getAll('part')` 与 `getAllPinsByPrimitiveId` 返回位号、值、器件 ID、字符串引脚号和网络名。 |
| CAP-06 | 原生原理图 DRC | VERIFIED | `sch_Drc.check(true,false,true)` 实测 8 个输入均无警告和错误。未知结构或空响应不算通过。 |
| CAP-07 | 修改属性 | IN_PROGRESS | 旧版证实 Source API 可写。新版换用自定义通用电阻和严格身份门禁，待独立审批复测。 |
| CAP-08 | 写入后保存、重开 | IN_PROGRESS | 旧版曾执行，当前版本只有审批拒绝及重验逻辑测试。 |
| CAP-09 | 新增无源器件/连线 | VERIFIED | 新建隔离低压工程，放置 R1/R2/J1 与四条源导线；重开网表确认 3 个器件及 3V3/SDA/SCL 端点。 |
| CAP-10 | PCB 同步 | NOT_TESTED | 本版本只验证原理图修复；未执行从原理图导入 PCB 变更。 |
| CAP-11 | headless/CI | VERIFIED | `open --headless true` 在上述只读 smoke test 中成功；登录/库缓存依赖仍需独立记录。 |
| CAP-12 | 导出图页 | VERIFIED | `sch_ManufactureData.getPngFile` 取得 8 张原始图页，HTML 内嵌可离线查看。 |

## 真实证据限制

本版使用自建原理图结构样例，原始 EDA 画框沿用客户端模板，电阻、电容、连接器均重新定义。
不包含个人硬件工程。多页仅限单一原理图；实际导出 PNG 和申请写入限单页。
这些检查不能证明整板可制造、信号完整性、EMC、功能安全或人体使用安全。
