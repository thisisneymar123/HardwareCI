# HardwareCI

[![Core CI](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml/badge.svg)](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml)

**全离线的硬件设计回归检查工具。** 它把原理图/PCB 设计意图写成确定性规则，检查器件值、引脚网络、无源路径、高速差分对、长度匹配和阻抗约束，并生成可审阅的语义差异报告。

本版本已经移除之前的半离线案例工程（`.eprj3`、EDA 会话、原生截图证据和旧的运行脚本）。当前案例只使用仓库内的脱敏 JSON IR fixture，不登录嘉立创 EDA，不访问网络，不接触用户工程。

## 运行

```powershell
python -m pip install -e ".[dev]"
python -m hardwareci examples --out runs/offline
Start-Process runs/offline/index.html
python -m pytest -ra
```

也可以运行：

```powershell
./scripts/run_offline_examples.ps1
```

每次输出目录必须是新目录。报告是单文件 HTML，包含正常版/故障版、规则状态、网络变化和高速约束的实际观测值。

## 场景阶梯

| 场景 | 难度 | 关注点 | 故障版 | 正常版规则 |
|---|---:|---|---|---:|
| [01 单个电阻](examples/01-resistor-value/) | 1 | 阻值解析和最小 diff | 1kΩ → 10kΩ | 1 |
| [02 I²C 上拉](examples/02-i2c-pullups/) | 2 | SDA/SCL 引脚、上拉路径、缺件 | 移除 SCL 上拉 | 7 |
| [03 SPI 映射](examples/03-spi-pinmap/) | 3 | 四条总线引脚和 MOSI/MISO 互换 | 两个引脚接反 | 5 |
| [04 电源去耦](examples/04-power-decoupling/) | 4 | 100nF、1µF 去耦和复位上拉 | 两个值错误 | 5 |
| [05 USB 2.0 高速](examples/05-usb2-highspeed/) | 5 | D+/D− 差分端点、长度差、90Ω 阻抗 | 长度和阻抗异常 | 5 |
| [06 PCIe x1 高速载板](examples/06-pcie-x1-carrier/) | 6 | TX/RX/REFCLK 三组差分对、长度、阻抗和去耦 | RX− 接错且长度超差 | 11 |

高速场景是离线约束演示：长度和阻抗数字是 fixture 中的设计约束，不是测量结果，不替代 PCB 场分析、阻抗仿真、EMC、制造审核或 PCIe/USB 认证。

## 命令

检查单个离线快照：

```powershell
python -m hardwareci check `
  --snapshot examples/06-pcie-x1-carrier/snapshot-bad.json `
  --rules examples/06-pcie-x1-carrier/rules.yaml `
  --strict --out runs/pcie-bad.html
```

比较正常版和故障版：

```powershell
python -m hardwareci diff `
  --base examples/06-pcie-x1-carrier/snapshot-good.json `
  --head examples/06-pcie-x1-carrier/snapshot-bad.json `
  --out runs/pcie-diff
```

离线模型回放：

```powershell
python -m hardwareci agent benchmark --out runs/model-replay
```

模型只能生成规则候选；所有候选仍由本地 schema、对象存在性、确定性规则引擎和正常/故障双样本复核。默认不产生 API 请求。

## 规则状态

- `PASS`：当前 fixture 满足约束。
- `FAIL`：确定观察到违反约束。
- `UNKNOWN`：数据缺失、对象不唯一或无法可靠判断。
- `ERROR`：规则或数据结构不可执行。

退出码 `0` 表示无阻断项，`1` 表示规则失败，`2` 表示数据不完整或执行错误。

## 仓库边界

保留的 `snapshot`、`check`、`diff` 和可选 EDA adapter 代码彼此分离。CI 只运行全离线 fixture，不会启动 EDA，不会读取本机路径，也不会上传数据。

仓库：[thisisneymar123/HardwareCI](https://github.com/thisisneymar123/HardwareCI)

参阅：[规则 schema](src/hardwareci/rules/rules.schema.json)、[模型说明](docs/models.md)、[设计说明](docs/design.md)、[验收表](docs/acceptance.md)。
