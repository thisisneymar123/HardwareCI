# HardwareCI

#嘉立创EDA AI生态热身赛

[![Core CI](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml/badge.svg)](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml)

**在线硬件设计回归检查工具。** HardwareCI 直接连接嘉立创 EDA 专业版，读取真实 `.eprj3` 工程、导出网表、执行原生 DRC，并把设计意图写成可审阅的确定性规则和语义差异报告。

旧的离线 fixture、离线回放和离线案例已删除。案例运行必须使用本机已连接的嘉立创 EDA CLI；程序不会把预设 JSON 当成真实 EDA 结果。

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

每次输出目录必须是新目录。运行时会为每个工程创建隔离副本，重新提取网表和原生原理图 DRC，结束后确认 EDA session 已关闭。已验证的十组在线 JSON/PNG 证据在 [`docs/evidence/online-six-20261221`](docs/evidence/online-six-20261221/)。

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

这些工程是可由嘉立创 EDA 打开的演示工程，不是生产板。USB/PCIe 工程包含真实 EasyEDA PCB 走线，长度由在线 PCB API 读回；阻抗数值来自公开的设计约束 sidecar，并明确标为约束检查，不是 TDR 或板厂实测。它们不替代阻抗、串扰、EMC、PCIe/USB 认证或制造审核。

## 常用命令

```powershell
$project = (Get-Item "examples/04-esp32-c3-carrier/bad/*.eprj3").FullName
python -m hardwareci snapshot --project $project --out runs/board.json --preview runs/board.png
python -m hardwareci native-check --project $project --out runs/native-drc.json
python -m hardwareci check --project $project --rules examples/04-esp32-c3-carrier/rules.yaml --strict --out runs/board.html
python -m hardwareci repair plan --project $project --rules examples/02-resistor-regression/rules.yaml --out runs/plan.json
```

`repair plan` 只生成带哈希的审批计划；`repair apply` 只允许在新隔离副本内写入，并会重新提取、重检和记录 diff。

## 项目介绍视频发布信息

**标题**：HardwareCI：让嘉立创 EDA 工程检查从“能连通”走向“符合设计意图”

**简介**：HardwareCI 连接真实嘉立创 EDA 工程，自动读取网表、执行原生原理图 DRC，检查四组基线和六组历史案例，并展示故障定位、语义 diff 和审批绑定的安全修复计划。USB/PCIe 案例还读回真实 PCB 走线长度；阻抗只按设计约束检查。项目代码公开在 GitHub，结果以真实 EDA 运行证据为准。

**参赛话题**：#嘉立创EDA AI生态热身赛

仓库：[thisisneymar123/HardwareCI](https://github.com/thisisneymar123/HardwareCI)

参阅：[规则 schema](src/hardwareci/rules/rules.schema.json)、[在线设计说明](docs/design.md)、[验收表](docs/acceptance.md)、[标准 Agent 测试流程](docs/standard-agent-test.md)、[测试 Agent 交接说明](docs/test-agent-handoff.md)、[视频发布信息](docs/video-release.md)。
