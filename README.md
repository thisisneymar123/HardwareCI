# HardwareCI

#嘉立创EDA AI生态热身赛

[![Core CI](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml/badge.svg)](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml)

**把设计要求变成能重复运行的硬件测试。** HardwareCI 从嘉立创 EDA 专业版提取网表和原生检查结果。你用自然语言描述要求，Agent 提出规则，你确认后由程序判定。换一个工程版本，可以用同一组规则比较结果、定位差异、预览修复计划。

**为什么不能只看 DRC？** [案例 02 实测](docs/models.md#无需新增-api-key-的-agent-协作)：R1 从 4.7 kΩ 变成 47 kΩ，前后两版原理图 DRC 都通过。两条经确认的设计测试却从 2 项通过变成 2 项失败，差异只有一个阻值。此次只生成修复计划，没有写入工程。

原有十组 `examples` 回归必须使用本机已连接的嘉立创 EDA CLI，不会把预设 JSON 当成真实 EDA 结果。新增的 [8 层 Zynq DDR3 专项](docs/ddr3.md) 单独从上游获取 KiCad 原始 PCB 与网表，不计入嘉立创 EDA 或模型成绩。

## 交互工作台

在仓库根目录执行（Python 3.11+）：

```powershell
python -m pip install -e .
python -m hardwareci ui --open
```

Windows 安装后也可双击 [open_workbench.cmd](scripts/open_workbench.cmd)。工作台只监听本机。启动后可先看[案例 02 故障版](http://127.0.0.1:8765/#tab=design&case=02-resistor-regression&variant=bad)。仓库附带真实 EDA 归档，不等于刚刚运行过 EDA。

1. **在对话里提要求**：[接入 HardwareCI MCP](docs/mcp.md) 后，对 Codex 说「用 HardwareCI 检查公开案例 02：R1 必须是 4.7 kΩ，3V3 和 I2C_SDA 之间至少有一只 2.2–10 kΩ 的电阻」。候选会出现在工作台右上角的 MCP 审核队列，不必复制 JSON。自己的工程须先在工作台选定快照并确认分享范围。
2. 核对候选规则、当前版本和比较基线，点击「确认规则并运行」。判定与比较在本机执行，不消耗模型 token。
3. 查看每条规则的实测值和版本差异。满足条件时会生成修复计划。**确认规则不等于批准修复**，修改隔离副本需要另外核准具体计划。详见[设计测试流程](docs/workbench.md#设计测试)。

MCP 把判定和修复预览回传给发起请求的 Agent，不提供改板工具。无需单独配置模型密钥，Agent 会话本身仍可能计费。未接入 MCP 时，「设计测试」仍支持手动转交、手填器件值和导入规则文件。

**从 EDA 导入**：在专业版桌面端登录，点「打开工程 → 从嘉立创 EDA 导入」。搜索工程名，或粘贴专业版编辑器链接、工程 UUID。核对名称后点「导入工程」，选择目标，再点「开始检查」。无布局且能唯一确认完整原理图的目录工程也能做设计测试，不会计为 PCB DRC 通过。检查副本自动在本机建立，不创建云工程，不要求手动另存。详见[权限和模式说明](docs/workbench.md#从-eda-导入)。

**从本机导入**：直接拖入专业版导出的 `.epro2` 工程包、已关闭的 `.eprj2` 文件或含 `.eprj3` 的完整文件夹。`.epro2` 无需手动解压。刷新网页后可在「打开工程 → 最近导入」继续。

左侧筛选违规，中间定位走线，右侧核对实测值、规则和原始证据。高速网络按工程已有的差分对和等长组展开。支持多 PCB 批量检查、导出 JSON/CSV/PNG 和只读 HTML。**通用检查不等于通用修复**，也不把全网长度当作接收端时序。

详见[工作台与独立实板验收](docs/workbench.md)：H610 六层 DDR4 主板、ESP32-S31 和 RA6E2 多板工程。没有完整原理图时保留独立 PCB 结果，明确标记未知。

## 运行

要求：Windows、Python 3.11+、嘉立创 EDA 专业版和 `lceda-pro.exe`。先确认桥接：

```powershell
python -m pip install -e ".[dev]"
python -m hardwareci doctor --json
python -m hardwareci examples --out runs/online
Start-Process runs/online/index.html
python -m pytest -ra
```

也可以运行：

```powershell
./scripts/run_online_examples.ps1
```

每次输出目录必须是新目录。运行时会为每个工程创建隔离副本，重新提取网表和原生原理图 DRC，结束后确认 EDA session 已关闭。十组桌面端回归的 JSON/PNG 证据在 [`docs/evidence/online-six-20261221`](docs/evidence/online-six-20261221/)。上面的回归命令需要桌面端 CLI 和原生工程文件。六组演示已合并导入网页版，导入验证记录见 [M1–M4.5 复审](docs/milestones-audit.md)。

## 现有四组基线

| 场景 | 难度 | 关注点 | 故障版 | 正常版规则 |
|---|---:|---|---|---:|
| [01 I²C 上拉](examples/01-i2c-pullup/) | 1 | 引脚、阻值和上拉路径 | 移除 SCL 上拉 | 7 |
| [02 电阻回归](examples/02-resistor-regression/) | 2 | 阻值范围和变更 diff | 4.7kΩ → 47kΩ | 3 |
| [03 接口引脚](examples/03-interface-pinmap/) | 3 | 网络分离和引脚映射 | SDA 接到 IRQ | 4 |
| [04 ESP32-C3 扩展板](examples/04-esp32-c3-carrier/) | 4 | 双排针、I²C、供电和去耦 | SDA/SCL 互换 | 12 |

## 新增历史六组

| 场景 | 难度 | 关注点 | 故障版 | 正常版规则 |
|---|---:|---|---|---:|
| [01 单个电阻值](examples/scenarios/01-resistor-value/) | 1 | 1kΩ 属性回归 | 1kΩ → 10kΩ | 2 |
| [02 I²C 上拉遗漏](examples/scenarios/02-i2c-pullups/) | 2 | SDA/SCL 外部上拉 | 删除 R2，SCL 上拉缺失 | 8 |
| [03 SPI 引脚映射](examples/scenarios/03-spi-pinmap/) | 3 | MOSI/MISO pinmap | J1.3/J1.4 互换 | 6 |
| [04 电源与去耦](examples/scenarios/04-power-decoupling/) | 4 | 去耦和 RESET 上拉 | 100nF→10nF、10kΩ→100kΩ | 6 |
| [05 USB 2.0 高速差分](examples/scenarios/05-usb2-highspeed/) | 5 | 差分端点、长度和设计阻抗约束 | D− 过长、72Ω 约束 | 6 |
| [06 PCIe x1 载板](examples/scenarios/06-pcie-x1-carrier/) | 6 | TX/RX/REFCLK、真实走线和去耦 | U1.14 误接、RX− 过长 | 12 |

USB/PCIe 演示工程包含可在 EDA 里检查的 PCB 走线，长度由客户端 API 读回。阻抗规则读取 `hardwareci-constraints.json` 里的设计约束。此处的正常版通过列出的 HardwareCI 规则。单独复测时，USB/PCIe 的四个 PCB 变体均未通过原生 PCB DRC。

## 嘉立创原生高速板

[实测与复现](docs/native-pcb.md) · [脱敏结果](docs/evidence/native-pcb-20261223/summary.json)

| 作者工程 | 原生 PCB DRC | 本轮处理 |
|---|---:|---|
| [六层 H618，8 颗 DDR3L](https://github.com/xiangfeng681-lang/h618-devboard) | 19 → **0** | 只改本地副本的 19 段 SDC 线宽，重铺顶层，保存后独立重开；未改 DDR 走线或设计规则 |
| [USB 3.0 ReDriver](https://github.com/mnblzs/usb3-redriver-pi3eqx7502) | 19 | 18 个底层间距问题、1 个网表问题；不自动改线、不强制同步 |
| [四层 NanoPi M.2 转接板](https://github.com/AAAzhengdianmoney/nano-pi5-m2-wireless-card) | 0 | 实际信号为 SDIO，不算 PCIe 验证 |

```powershell
python -m hardwareci pcb-drc --reference h618 --out runs/h618
Start-Process runs/h618/audit/index.html
```

原板存在违规时退出码为 `1`，是检测结果，不是 CLI 崩溃。默认只生成报告和可审阅计划，不自动写板。原生 DRC 通过不等于信号完整性、DDR 训练、上电或生产验收通过。原始设计的许可与本工具分开，H618 为 **CC BY-NC-SA 4.0（非商用）**。不上传板文件。

## 开源实板专项：Zynq-7020 + 双颗 DDR3

安装 `python -m pip install -e ".[ddr3]"`，然后执行 `python -m hardwareci ddr3 --out runs/board-ddr3`。每次新建目录、联网下载固定提交并核对 SHA-256。打开输出的 `index.html` 可查看原始走线投影、各字节组和逐个信号的路径。

对照作者网表核验 313 个引脚和 29 个标称阻值；按两个接收端分别追踪时钟。8 个受控单故障、一次五故障组合和一次无故障顺序扰动均在解析后的独立副本上运行，不回写源板。原板存在需核实的内存料号和 6 项几何筛查提示。详见[方法和复现步骤](docs/ddr3.md)与[结果 JSON](docs/evidence/ddr3-dt01/summary.json)。本专项不代表原生 DRC、DDR 时序或硬件实测通过。

## 常用命令

```powershell
$project = (Get-Item "examples/04-esp32-c3-carrier/bad/*.eprj3").FullName
python -m hardwareci snapshot --project $project --out runs/board.json --preview runs/board.png
python -m hardwareci native-check --project $project --out runs/native-drc.json
python -m hardwareci check --project $project --rules examples/04-esp32-c3-carrier/rules.yaml --strict --out runs/board.html
$resistor = (Get-Item "examples/02-resistor-regression/bad/*.eprj3").FullName
python -m hardwareci repair plan --project $resistor --rules examples/02-resistor-regression/rules.yaml --out runs/plan.json
```

`repair plan` 只生成带哈希的审批计划；`repair apply` 和 [`repair pcb-apply`](docs/native-pcb.md) 只允许在新隔离副本内写入，并会重新提取、重检和记录 diff。后者只接受固定 H618 版本的 SDC 线宽计划，不是通用自动布线器。

## 项目介绍视频发布信息

**标题**：HardwareCI：让嘉立创 EDA 工程检查从“能连通”走向“符合设计意图”

**简介**：从一个原理图 DRC 没有报错的错误阻值出发，展示如何让 Agent 把设计要求变成候选规则，经用户确认后比较两版真实网表，定位 R1 变化并预览修复。另有经过独立重开的修复副本记录，以及 H618 的 19 处线宽修复对照。设计测试不替代阻抗、时序或量产验收。项目代码公开在 GitHub，结果以真实 EDA 运行证据为准。

**参赛话题**：#嘉立创EDA AI生态热身赛

仓库：[thisisneymar123/HardwareCI](https://github.com/thisisneymar123/HardwareCI)

参阅：[规则 schema](src/hardwareci/rules/rules.schema.json)、[在线设计说明](docs/design.md)、[验收表](docs/acceptance.md)、[标准 Agent 测试流程](docs/standard-agent-test.md)、[测试 Agent 交接说明](docs/test-agent-handoff.md)、[视频发布信息](docs/video-release.md)。
