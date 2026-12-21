# HardwareCI

[![Core CI](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml/badge.svg)](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml)

**接线没有短路，不等于接线正确。** 在 ESP32-C3 扩展板样例中，传感器的 SDA、SCL 被对调，
原生 DRC 没有报告违规。HardwareCI 把设计要求变成可重复执行的检查，
指出 J4.3、J4.4 各自接错了哪条网络，并列出相对正常版的端点变化。

面向嘉立创 EDA 专业版的原理图检查、语义比较和受控修复工具。
参赛方向：嘉立创 EDA AI 驱动硬件开发工具生态热身赛 · AI Agent 赛道。
**#嘉立创EDA AI生态热身赛**

## 第一次运行

在仓库根目录使用 Python 3.11+。以下命令不需要 EDA 登录或模型密钥：

```powershell
python -m pip install -e ".[dev]"
python -m hardwareci examples --offline --out runs/replay
Start-Process runs/replay/index.html
python -m pytest -ra
```

离线模式按工程哈希核对已记录的原生快照，再重新算规则和差异，**不是重新运行 EDA**。
每次案例运行需指定一个不存在的目录。也可以从 [Actions](https://github.com/thisisneymar123/HardwareCI/actions/workflows/core-ci.yml)
已成功的任务下载 `hardwareci-offline-report`，解压后打开 `replay/index.html`。

已有 Windows 专业版客户端及 `lceda-pro.exe` 时，真实提取、验证并导出原图：

```powershell
python -m hardwareci doctor --json
python -m hardwareci examples --out runs/native
Start-Process runs/native/index.html
```

| 原生样例 | 正常版 | 故障版必须命中 |
|---|---:|---|
| [01 I²C 上拉](examples/01-i2c-pullup/) | 7/7 | SCL 无合格上拉；R2 缺失，阻值未知 |
| [02 电阻](examples/02-resistor-regression/) | 3/3 | 47kΩ 不等于 4.7kΩ，且超出允许范围 |
| [03 接口](examples/03-interface-pinmap/) | 4/4 | J1.1 误接 IRQ；J1.2 保持不变 |
| [04 ESP32-C3](examples/04-esp32-c3-carrier/) | 12/12 | J4.3 和 J4.4 互换，供电、上拉和去耦检查通过 |

8 个输入均由 JLCEDA Pro 4.1.126.e878aa07 实测，原生原理图 DRC 为 0 致命、0 错误、0 警告。
每组都有独立的 `expected.json`，比较实际规则 ID、结果、退出码和预期变更，
不会把解析异常当作故障检出。原生输出在 [docs/evidence/m45](docs/evidence/m45/)。
示例使用自定义通用器件、演示焊盘和 EDA 图框，未做实物验证，不是生产文件。

## 日常检查

```powershell
$case = "examples/04-esp32-c3-carrier"
$project = (Get-Item "$case/bad/*.eprj3").FullName
python -m hardwareci snapshot --project $project --out runs/board.json --preview runs/board.png
python -m hardwareci native-check --project $project --out runs/native-drc.json
python -m hardwareci check --project $project --rules "$case/rules.yaml" --strict --out runs/board.html
python -m hardwareci check --snapshot runs/board.json --rules "$case/rules.yaml" --out runs/check
python -m hardwareci diff --base docs/evidence/m45/04-good.json --head runs/board.json --out runs/diff
```

- `check` 输出目录时生成 JSON、Markdown；输出 `.html` 时生成单文件报告。直接检查单页工程可带原图。
- 退出码：0 无阻断项，1 规则失败，2 数据不全或执行错误。故障版退出 1 或 2 是预期结果。
  `--strict` 将警告级规则也纳入阻断。原生 DRC 默认不忽略警告。
- 读取时复制索引和 sch / pcb / panel 目录，不直接打开原件。同一原理图跨页按器件唯一 ID 归属，
  多原理图、重复位号或网表缺页会阻断。单图 PNG 导出与写入限单页。
- [规则格式](src/hardwareci/rules/rules.schema.json) 支持阻容值、引脚映射、无源路径、
  网络分离和原生 DRC。只做结构检查，不推导时序、电气安全、EMC 或可制造性。

## 修复与模型

```powershell
$case = "examples/02-resistor-regression"
$project = (Get-Item "$case/bad/*.eprj3").FullName
python -m hardwareci repair plan --project $project --rules "$case/rules.yaml" --out runs/plan.json
Get-Content runs/plan.json
```

到这里不会写入。核对源工程、规则和精确差异后才可单独批准。旧版短计划 ID 不再有效。
仅允许带明确可变值标记的 HC_Resistor，固定料号、歧义目标或多项数值修改会被拒绝。
申请写入时输出必须是新目录，审计报告必须在两个工程目录之外。不要从计划自动读取审批参数。

```powershell
$approval = Read-Host "批准本次变更才输入完整 plan_sha256"
python -m hardwareci repair apply --project $project --rules "$case/rules.yaml" --plan runs/plan.json --approve $approval --output runs/fixed/board.eprj3 --report runs/repair.json
```

`python -m hardwareci agent benchmark --out runs/archive` 离线回放历史 DeepSeek 候选。
[模型接入与同题测试](docs/models.md) 将协议适配、离线回放与新版本真机调用分开记录。
模型没有工程写权限，不能给自己评分。参阅 [设计](docs/design.md)、[能力矩阵](docs/capabilities.md)、
[验收表](docs/acceptance.md) 和 [演示脚本](docs/demo-script.md)。
