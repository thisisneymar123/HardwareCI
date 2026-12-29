<p align="center">
  <img src="docs/images/mark.svg" width="58" height="58" alt="">
</p>
<h1 align="center">HardwareCI</h1>
<p align="center"><strong>嘉立创 EDA 设计测试与版本对比</strong></p>
<p align="center">
  <a href="https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml"><img src="https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml/badge.svg" alt="Core CI"></a>
  <a href="https://github.com/thisisneymar123/HardwareCI/releases/tag/v0.4.0"><img src="https://img.shields.io/badge/Windows_x64-v0.4.0-04785a" alt="Windows x64 v0.4.0"></a>
</p>
<p align="center">
  <a href="https://github.com/thisisneymar123/HardwareCI/releases/download/v0.4.0/HardwareCI-v0.4.0-windows-x64.zip"><strong>下载 Windows 免安装包</strong></a><br>
  <a href="docs/install.md">安装</a> ·
  <a href="docs/workbench.md">界面图解</a> ·
  <a href="docs/mcp.md">接入 MCP</a> ·
  <a href="docs/native-pcb.md">高速板</a>
</p>

**电路连对了，电阻填错了，能查出来吗？**<br>
案例 02 把 R1 从 4.7 kΩ 改成了 47 kΩ。原理图 DRC 仍然通过，HardwareCI 却能指出两条不满足的要求：阻值不对，SDA 的上拉也超出了设计范围。

[![案例 02 的实际结果：工作台在原理图上标出 R1，右侧列出两条失败的设计规则](docs/images/result-r1.png)](docs/workbench.md#第一次打开)

## 交互工作台

**第一次试用，不需要安装 Python、登录 EDA 或提供 API Key。**

1. 下载 [Windows x64 ZIP](https://github.com/thisisneymar123/HardwareCI/releases/download/v0.4.0/HardwareCI-v0.4.0-windows-x64.zip)，全部解压后双击 `HardwareCI.cmd`。保留启动窗口。
2. 点「使用指南 → 试用 R1 示例」，保持检查**故障版**、对照**正常版**。点「预览 3 条规则」。
3. 核对后点「确认规则并运行」。正常版 3 条通过，故障版 1 条通过、2 条失败。「修复预览」只展示计划，不改工程。

这里用的是[真实 EDA 归档](docs/evidence/online-six-20261221/)，不是在新电脑上又运行了一遍 EDA。**换机器只传原始 ZIP**，不要发送旧机器的工程、`runs` 或 MCP 配置。

| 我要做什么 | 从这里开始 | 需要什么 |
| :--- | :--- | :--- |
| 检查自己的工程 | [打开工程](docs/workbench.md#打开自己的板) → 从嘉立创 EDA 导入，或选择 `.epro2` | 专业版桌面端已登录、CLI 可用 |
| 核对电阻或电容 | 设计测试 → 器件值 → 填写目标值 | 已提取的快照，不用 AI |
| 在工作台提问、写规则 | [设计测试 → AI 对话](docs/workbench.md#设计测试) → Codex · 工作台直聊 | 本机 Codex CLI 已用 ChatGPT 登录 |
| 从外部 Agent 发起测试 | [连接 MCP](docs/mcp.md) → 在会话里提要求 → 工作台审核 | 支持 MCP 的 AI 客户端 |
| 看板子哪里违规 | PCB 检查 → 选择违规 → 定位走线 | 原生 PCB 检查报告 |
| 换机器或从源码运行 | [安装、启动与常见问题](docs/install.md) | 免安装包或 Python 3.11+ |

### 让 AI 写规则

选中案例 02 故障版，在「设计测试 → AI 对话」选择「Codex · 工作台直聊」。点「填入示例」，或直接输入：

> R1 必须为 4.7 kΩ，3V3 和 I2C_SDA 之间至少有一只 2.2 至 10 kΩ 的电阻。

展开「发送范围」，核对后点「发送给 Codex」。可以在原处继续追问，**不需要复制粘贴，也不必注册 MCP**。直聊使用本机 Codex 的 ChatGPT 登录额度，不需要另填 API Key。[配置与费用](docs/install.md#接入-ai可选)

[![工作台直聊：公开案例 02 的示例问题与发送范围，尚未发送](docs/images/ask-ai.png)](docs/workbench.md#设计测试)

AI 提出候选，你确认后由本机程序判定。[这两条要求的运行记录](docs/models.md#无需新增-api-key-的-agent-协作)是正常版 2 条通过、故障版 2 条失败。上面的内置示例多了一条原理图 DRC，所以总数是 3。**审核规则不等于授权修复。**

自己的工程先选择快照。想问检查结果，点「解读检查」后再核对发送范围；默认不附测量值，不上传工程文件。没有 Codex 也能用[其他模型、MCP、手动转交或本机规则](docs/workbench.md#设计测试)。

## 十组公开案例

每组有一对正常版和故障版。第一列是**工作台和 MCP 的统一编号**，可直接说“检查公开案例 09”。扩展案例的文件夹保留原来的 01 至 06 编号。

| 编号 | 原生工程 | 故障版改动 | 规则数 |
| :---: | :--- | :--- | ---: |
| 01 | [I²C 上拉](examples/01-i2c-pullup/) | 移除 SCL 上拉 | 7 |
| 02 | [电阻值回归](examples/02-resistor-regression/) | R1 从 4.7 kΩ 变成 47 kΩ | 3 |
| 03 | [接口引脚](examples/03-interface-pinmap/) | SDA 接到 IRQ | 4 |
| 04 | [ESP32-C3 扩展板](examples/04-esp32-c3-carrier/) | SDA、SCL 互换 | 12 |
| 05 | [单个电阻值](examples/scenarios/01-resistor-value/) | 1 kΩ 变成 10 kΩ | 2 |
| 06 | [I²C 上拉缺失](examples/scenarios/02-i2c-pullups/) | 删除 R2，SCL 上拉缺失 | 8 |
| 07 | [SPI 引脚映射](examples/scenarios/03-spi-pinmap/) | J1.3、J1.4 互换 | 6 |
| 08 | [电源与去耦](examples/scenarios/04-power-decoupling/) | 100 nF 变成 10 nF，10 kΩ 变成 100 kΩ | 6 |
| 09 | [USB 2.0 高速差分](examples/scenarios/05-usb2-highspeed/) | D− 过长、72 Ω 约束 | 6 |
| 10 | [PCIe x1 载板](examples/scenarios/06-pcie-x1-carrier/) | U1.14 误接、RX− 过长 | 12 |

USB、PCIe 案例的长度从客户端读回，阻抗读取 `hardwareci-constraints.json` 中的设计约束，并非实测阻抗。两组正常版通过了列出的设计规则，但四个 PCB 变体的原生 PCB DRC 均未通过。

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

更多原生工程：[H610 六层 DDR4 主板、ESP32-S31 与 RA6E2 多板工程](docs/workbench.md#独立实板验收)。引脚身份、网表覆盖或规则证据不足时会标为未知，不算通过。

<details>
<summary><strong>独立专项：8 层 Zynq-7020 与双颗 DDR3（KiCad）</strong></summary>

安装 `python -m pip install -e ".[ddr3]"`，然后执行 `python -m hardwareci ddr3 --out runs/board-ddr3`。每次新建目录、联网下载固定提交并核对 SHA-256。打开输出的 `index.html` 可查看原始走线投影、各字节组和逐个信号的路径。

对照作者网表核验 313 个引脚和 29 个标称阻值；按两个接收端分别追踪时钟。8 个受控单故障、一次五故障组合和一次无故障顺序扰动均在解析后的独立副本上运行，不回写源板。原板存在需核实的内存料号和 6 项几何筛查提示。详见[方法和复现步骤](docs/ddr3.md)与[结果 JSON](docs/evidence/ddr3-dt01/summary.json)。本专项不代表原生 DRC、DDR 时序或硬件实测通过。

</details>

## 开发与复现

<details>
<summary><strong>连接 EDA 重跑 10 组原生案例</strong></summary>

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

</details>

<details>
<summary><strong>单板提取、原生检查、严格模式与修复预览</strong></summary>

```powershell
$project = (Get-Item "examples/04-esp32-c3-carrier/bad/*.eprj3").FullName
python -m hardwareci snapshot --project $project --out runs/board.json --preview runs/board.png
python -m hardwareci native-check --project $project --out runs/native-drc.json
python -m hardwareci check --project $project --rules examples/04-esp32-c3-carrier/rules.yaml --strict --out runs/board.html
$resistor = (Get-Item "examples/02-resistor-regression/bad/*.eprj3").FullName
python -m hardwareci repair plan --project $resistor --rules examples/02-resistor-regression/rules.yaml --out runs/plan.json
```

`repair plan` 只生成带哈希的审批计划；`repair apply` 和 [`repair pcb-apply`](docs/native-pcb.md) 只允许在新隔离副本内写入，并会重新提取、重检和记录 diff。后者只接受固定 H618 版本的 SDC 线宽计划，不是通用自动布线器。

</details>

[规则格式](src/hardwareci/rules/rules.schema.json) · [模型接入](docs/models.md) · [标准 Agent 测试](docs/standard-agent-test.md) · [交接说明](docs/test-agent-handoff.md) · [验收证据](docs/acceptance.md)

## 参赛信息

#嘉立创EDA AI生态热身赛

<details>
<summary>项目介绍视频发布信息</summary>

**标题**：HardwareCI：让嘉立创 EDA 工程检查从“能连通”走向“符合设计意图”

**简介**：从一个原理图 DRC 没有报错的错误阻值出发，展示如何让 Agent 把设计要求变成候选规则，经用户确认后比较两版真实网表，定位 R1 变化并预览修复。另有经过独立重开的修复副本记录，以及 H618 的 19 处线宽修复对照。设计测试不替代阻抗、时序或量产验收。项目代码公开在 GitHub，结果以真实 EDA 运行证据为准。

**参赛话题**：#嘉立创EDA AI生态热身赛

仓库：[thisisneymar123/HardwareCI](https://github.com/thisisneymar123/HardwareCI)

[在线设计说明](docs/design.md) · [视频发布信息](docs/video-release.md)

</details>
