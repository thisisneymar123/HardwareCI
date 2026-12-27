# 嘉立创 EDA 原生 PCB 复核

这组测试从作者的嘉立创 EDA 工程开始，不经过 KiCad 或 Altium 格式转换。目标有两个：能否准确报告真实 PCB 违规，以及能否在不修改原件和检查规则的情况下修复限定问题。检测出违规是有效结果。**当前只有指定版本的 H618 具备自动线宽修复策略。**

## 2026-12-23 实测

Windows，嘉立创 EDA 专业版 `4.1.128.eafc08c8`，真实桌面 CLI。正式复验时 `mode query` 返回 `HALF_OFFLINE`，这些都是本地隔离副本，不是网页版云端复验。未切换全局模式、未新建或覆盖云工程。[可公开的汇总证据](evidence/native-pcb-20261223/summary.json)只含结果和会话生命周期，不含工程、网表、账号和会话标识。

| 工程 | 铜层 | 器件 | 直线段 | 过孔 | 已接网引脚吻合 | 严格 PCB DRC | 飞线 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [H618 开发板](https://github.com/xiangfeng681-lang/h618-devboard/tree/2bf78f7e61c3030c3f64cfe739f35f61074f028e) | 6 | 260 | 10,751 | 1,168 | 1,642/1,642 | 19 | 0 |
| 同一 H618，修复副本重开 | 6 | 260 | 10,751 | 1,168 | 1,642/1,642 | 0 | 0 |
| [USB 3.0 ReDriver](https://github.com/mnblzs/usb3-redriver-pi3eqx7502/tree/38ad2b4db401fbfe71c8ba3b912dc9e5cb1f4b82) | 2 | 18 | 242 | 91 | 91/91 | 19 | 0 |
| [NanoPi M.2 E-Key](https://github.com/AAAzhengdianmoney/nano-pi5-m2-wireless-card/tree/c3ba00a48fce1e5f500ad9d40db70871fa6b5881) | 4 | 16 | 357 | 176 | 95/95 | 0 | 0 |

H618 是作者公开的非商用设计，许可为 [CC BY-NC-SA 4.0](https://github.com/xiangfeng681-lang/h618-devboard/blob/main/LICENSE)，并非无限制开源。USB 3.0 板为 [CERN-OHL-S-2.0](https://github.com/mnblzs/usb3-redriver-pi3eqx7502/blob/main/LICENSE)，M.2 板为 [MIT](https://github.com/AAAzhengdianmoney/nano-pi5-m2-wireless-card/blob/main/LICENSE)。各自许可只适用于各自设计；不得把本仓库的 MIT 许可套到第三方设计上。原件和派生板不随本仓库发布。

## 复现

```powershell
python -m pip install -e ".[dev]"
python -m hardwareci doctor --json
python -m hardwareci pcb-drc --reference h618 --out runs/h618
python -m hardwareci pcb-drc --reference usb3 --out runs/usb3
python -m hardwareci pcb-drc --reference m2 --out runs/m2
Start-Process runs/h618/audit/index.html
```

每条命令单独运行，输出目录必须全新。通过 HTTPS 获取固定提交的 LICENSE、README 与工程文件，逐项校验 SHA-256。`h618` 读取原生 `.eprj2`。`usb3` 和 `m2` 这两项固定基准在 `HALF_OFFLINE` 下保留官方 `ImportDocument` 本地目录导入流程，在 `ONLINE` 下使用与工作台相同的[本机展开流程](workbench.md#工程包校验)。两者均不新建云工程。

也可直接传入自己的专业版工程包，或指定已有的本地工程文件：

```powershell
python -m hardwareci pcb-drc --project "D:\designs\board.epro2" --out runs/board --view
Start-Process runs/board/audit/index.html

$p = (Get-Item "examples/scenarios/05-usb2-highspeed/good/*.eprj3").FullName
python -m hardwareci pcb-drc --project $p --out runs/usb2-good
Start-Process runs/usb2-good/index.html
```

直接传入 `.epro2` 时无需手动解压，两个模式均在输出目录内生成 `local-import/`、`import.json` 和 `audit/`。多块可检查的 PCB 须附加 `--pcb <PCB文档UUID>`，缺失或传入空白 PCB 的 UUID 时会拒绝检查。打开 `.eprj2` 前先关闭正在编辑的数据库。Windows 客户端在会话关闭后也可能暂时占用数据库文件，因此保留 `read-session` 与 `edit-session` 两类过程文件；交付时只用 `verified-copy`。不要提交运行目录，它含实际设计数据。

**归档回归：** 在上述专业版版本、`HALF_OFFLINE` 下，将同一份 USB 3.0 和 M.2 原包分别经 `--project` 本机展开、经固定基准的官方目录导入后，比较两条路径的原生结果。两块板的器件和布线统计、引脚核对、原理图与 PCB DRC 明细和飞线均逐项一致：USB 3.0 为 19 处违规，M.2 为 0 处。两次新建的检查会话均已关闭。

- `0`：原生 PCB 检查无违规，已执行的结构检查无阻断。仍可能有原理图警告或需要复核的属性。
- `1`：检查发现违规或明确不一致；原始 H618 和 USB 3.0 均预期返回 1。
- `2`：工具失败、证据不足或修复未通过。不能把这类结果当成通过。

主报告 `index.html` 提供线段、过孔和网络定位，`report.json` 记录读数，`native.json` 保存结构化原生回读，命中白名单时才有 `plan.json`。普通 `native-check` 仍负责原理图；默认 `examples` 不自动执行耗时的 PCB 详细检查。

## 多页核验

每页都要打开、等待就绪、激活并核对当前文档 UUID。所有页读取完后只执行一次全局一致性屏障，再把全图器件和逐页分配的 `(唯一 ID, 位号)` 按出现次数对账。多单元 IC 不能简单去重。图页错位、等待超时或器件变化都会阻断原理图结论；不会因独立的 PCB DRC 干净就宣告通过。

工作台可显示已读取图页数、PCB DRC 和引脚核对阶段。进度文件只在临时目录中存放阶段代号和计数，不能作为通过证据。新报告还会写入 `native_sha256`；核对历史报告时同时验证原始记录。不同机器和工程的完整提取耗时不能直接比较。

## 修复闭环

1. 先运行 H618 检查，逐项审阅 `audit/plan.json` 的对象、网络、原宽、新宽、坐标、锁定状态与 SHA-256。不要用脚本自动同意刚生成的计划。
2. 仅在所有者明确批准该完整哈希后执行。每次重新读取原件、重建计划并逐项比对，所有写操作仅针对新建的隔离副本。

```powershell
$p = (Get-Item "runs/h618/upstream/*.eprj2").FullName
$approved = Read-Host "请输入已审阅并获批准的完整计划 SHA-256"
python -m hardwareci repair pcb-apply --project $p --plan runs/h618/audit/plan.json --approve $approved --out runs/h618-fix
```

3. 查阅 `repair.json`、`before/report.json`、`after/report.json`。只有 `VERIFIED_FIX` 才是本策略的成功结果。可对 `verified-copy` 里的工程另跑一次 `pcb-drc`。本次还额外验证了交付副本。

项目规则 `50` 的顶层范围为 4–5.9 mil，默认 5.9 mil。批准的目标只有 SDC0（卡座）14 段 6 mil 和 SDC1（AP6255）5 段 10 mil。程序使用真实图元 ID 而非界面短号，调用 `pcb_PrimitiveLine.modify`，每次回读后再继续。**没有放宽检查规则，没有调整 DDR、时钟、过孔或器件位置。** 规则名不能证明实际阻抗。

最初的全板重铺方案虽将违规清零，却重算了内层 VCC_DRAM 铜面；该候选未交付。最终从原件复制，用 `pcb_PrimitivePour.rebuildCopperRegionsByLayer(1)` 只重铺顶层。除 19 项宽度和顶层派生铺铜外，复验覆盖的线段、过孔、层、网表、元件焊盘、规则、铺铜边界、非顶层填充与原理图一致。首轮还发现大 JSON 的中文字符在 CLI 传输边界破损，现按 ASCII 转义传输，并拒绝替换字符，不忽略元件属性。

本次额外交叉核验（非每次 CLI 默认步骤）：原生导出两套 Gerber，用 Gerbonara 1.6.3 解析比较；15 份 Gerber 中 14 份图元序列完全一致，仅顶层铜有差异。三个钻孔文件去除生成时间后相同，飞针文件字节一致。没有做实物飞针测试。

## 不应自动消除的问题

- H618 两页原理图有 2 个警告：`INCONPARTATTR`、`ATTRMATCHCODE`。1,642 个已接网引脚全部吻合，但 U2.A7（RFU）和 U15.30（NC）无同号焊盘。PCB 额外出现 108 个引脚键，其中 U11 的 4 个接地项单独列为复核，不记为全量一致。
- H618 原理图的 U1 库件名为 H616，作者以 H618 名义发布；本轮只对照原生工程，不验证代用料兼容性和实际装配。
- 8 颗 DDR3L 的 32 个 DQ、4 个 DM、8 个 DQS 和 2 个 CK 网络，逐网检查线段长度与原生总长，再追踪 72 条接收端平面路径。板上 4 组 DQS 和 1 组 CK 的差分对正负属性与网名相反；原理图终点的 CK/CK#、DQS/DQS# 与网名一致。**这是属性复核，不能据此直接交换信号。**
- 全网 CK 正负总长只差 0.056 mm，按接收端拆开，U10 平面路径差约 1.104 mm。DATAG1 的全网长度极差约 3.355 mm。多分支网络总长不能代替单接收端路径。图模型只在同层端头实际相交或接触圆形焊盘、通孔时连接；五处端头重叠按零附加长度计算。未含孔深、焊盘内部距离、封装与传播延时。以上不是 DDR 时序通过或失败的结论。
- USB 3.0 有 18 处底层 GND 铺铜与贴片焊盘间距违规，以及 1 条原生 `Import Changes` 网表错误。已接网引脚吻合不等于原生网表检查通过。不自动强制同步、不套用 H618 策略。
- M.2 板上是 SDIO，不能以接口外形推断 PCIe。USB 3.0 和 M.2 的原理图分别有 1、2 条警告。

## 旧高速案例

对独立工程和合并演示工程的本地副本分别复测。USB 2.0 正常版、故障版均有 14 条间距违规；PCIe 正常版 21 条间距和 7 条连接违规，故障版 46 条间距和 9 条连接违规。对应飞线为 0、0、5、6。飞线条数不等于未连接对象数。原有正常版仅代表指定设计意图规则通过，不是可生产的参考板。本轮不改动这些已用于对比的案例。

正式结果来自 `mode query → doctor → open --path <copy> --headless true → session list → invoke --code-file → session close --destroy`。明细读取 `pcb_Drc.check(true,false,true)` 的分组树，递归统计叶节点，必须与 `pcb_Drc.check(true,false,false)` 布尔门禁一致。保存成功不是落盘证明，需用独立会话重开已保存文件的字节副本。
