# HardwareCI

HardwareCI 是面向嘉立创 EDA 专业版的硬件持续集成工具：读取真实
`.eprj3` 工程，提取网表，执行确定性规则检查、语义 diff，并在隔离副本
中完成可审批、可回归验证的原理图修复。规则引擎只返回 `PASS`、`FAIL`、
`UNKNOWN` 或 `ERROR`，不会让 AI 自行宣布电路安全。

本项目参加「嘉立创 EDA AI 驱动硬件开发工具生态热身赛」AI Agent 赛道，
统一话题：**#嘉立创EDA AI生态热身赛**。

## 当前交付范围

当前版本已经完成从真实 EDA 读取到隔离副本修复的最小闭环：

- `hardwareci doctor`：探测本机 `lceda-pro` 桥接服务和版本。
- `hardwareci snapshot`：通过官方 CLI 打开真实 `.eprj3`，逐页提取 JLCEDA 网表。
- `hardwareci check`：执行器件值、引脚映射、无源路径、网络隔离等 YAML 规则。
- `hardwareci diff`：比较器件、阻值、引脚、网络和覆盖范围的语义变化。
- `hardwareci native-check`：记录 EDA 原生 DRC，并单独列出 error/warning。
- `hardwareci repair plan/apply`：生成审批绑定计划，只在隔离副本中修改真实属性，
  保存、重开、重提取并回归检查。
- `hardwareci agent rules`：调用真实模型生成结构化规则候选；模型不能直接修改工程。
- `examples/`：三套真实低压 `.eprj3` good/bad 案例及一套修复后工程。
- `scripts/run_examples.ps1`：在 Windows + 真实 EDA CLI 上复现全部案例。

## Quick start

```powershell
python -m pip install -e ".[dev]"
hardwareci doctor --json
hardwareci snapshot --project C:/path/to/Board.eprj3 --out runs/board.json
hardwareci check --snapshot runs/board.json --rules rules.yaml --out runs/check
hardwareci diff --base runs/good.json --head runs/bad.json --out runs/diff
hardwareci native-check --project C:/path/to/Board.eprj3 --out runs/native-drc.json

# Apply an approved value-only plan to a new directory. The output parent must
# not already exist, which prevents accidental overwrite of an existing copy.
hardwareci repair apply --project C:/path/to/bad.eprj3 --plan runs/plan.json \
  --rules rules.yaml --output runs/repaired/Board-fixed.eprj3 \
  --approve plan-xxxxxxxxxxxx --report runs/repaired/report.json
```

Windows 客户端文档说明 PowerShell 不直接捕获 stdout，因此适配器优先直接
调用已定位的 `.exe`，必要时回退到 `cmd.exe`；每个 CLI envelope 和业务返回
值都会被检查。

## Rule example

```yaml
schema_version: 1
rules:
  - id: R1-VALUE
    type: component_value
    severity: error
    component: R1
    component_kind: resistor
    value: {equals: 4700, unit: ohm}
  - id: SDA-PINMAP
    type: pin_connected_to
    component: U1
    pin: "8"
    net: I2C_SDA
```

## Evidence and limits

`docs/capabilities.md` 记录真实客户端探测、原生 DRC 和修复证据；当前实测
客户端为 `4.1.126`，桥接成功。案例只验证低压结构约束，不代表制造、EMC、
功能安全或人体接触安全。
