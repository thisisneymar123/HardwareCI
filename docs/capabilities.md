# EDA 能力矩阵

客户端实测日期：2026-12-21（本机 Windows）。客户端帮助头显示
`JLCEDA Pro 4.1.126.e878aa07`；`doctor` 返回 `ok: true`、`connected: true`、
`bridgeVersion: 4.1.126.e878aa07`、`versionMatch: true`。PowerShell 直接调用
无法捕获 stdout，改用 `cmd.exe /d /c` 后得到 JSON。

脱敏证据保存在 `docs/evidence/cap-01-05-public-sample.json`。最后一次适配器
运行产生了 1,097 个器件、35/35 个已加载图页，并确认 CLI 创建的 headless
会话状态为 `closed`。

| ID | 能力 | 状态 | 证据/限制 |
|---|---|---|---|
| CAP-01 | 打开 `.eprj3` | VERIFIED | 只读打开公开 `X86-PC-eprj3.eprj3`，得到 CLI session ID；随后用 `session close --destroy` 关闭。 |
| CAP-02 | 列出板卡、原理图、图页 | VERIFIED | `dmt_Project.getCurrentProjectInfo`、`dmt_Board.getAllBoardsInfo`、`dmt_Schematic.getAllSchematicPagesInfo`；样例有 35 页。 |
| CAP-03 | 打开并等待图页 | VERIFIED | `dmt_EditorControl.openDocument` + `waitForDocumentReady` 返回 tab ID 和 `true`。 |
| CAP-04 | 导出真实网表 | VERIFIED | `sch_Netlist.getNetlist('JLCEDA')` 返回 JSON 网表；样例第一页调用得到约 4.35 MB 的工程网表。 |
| CAP-05 | 读取器件/引脚/属性 | VERIFIED | `sch_PrimitiveComponent.getAll('part')` 与 `getAllPinsByPrimitiveId` 返回位号、值、器件 ID、字符串引脚号和网络名。 |
| CAP-06 | 原生 ERC/DRC | NOT_TESTED | 尚未在安全测试工程中查询实际 DRC API 和结构化结果。 |
| CAP-07 | 修改已有电阻属性 | BLOCKED | 当前 `mode query` 为 `ONLINE`；未获准创建/上传独立测试工程，不触碰用户工程。 |
| CAP-08 | 保存、重开、持久化 | BLOCKED | 依赖 CAP-07 的隔离副本闭环。 |
| CAP-09 | 新增无源器件/连线 | NOT_TESTED | 不属于 M0 阻塞项。 |
| CAP-10 | PCB 同步 | NOT_TESTED | 不属于当前 M0。 |
| CAP-11 | headless/CI | VERIFIED | `open --headless true` 在上述只读 smoke test 中成功；登录/库缓存依赖仍需独立记录。 |
| CAP-12 | 截图/局部图 | NOT_TESTED | 不属于当前 M0。 |

## 真实证据限制

smoke test 使用的是公开的 X86-PC 示例工程，仅用于验证 CLI/API 通路，既
不是本项目原创小型低压工程，也没有被复制进 HardwareCI 仓库。正式 P0
验收仍需用户批准一个隔离的原创低压测试工程。
