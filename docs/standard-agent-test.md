# 标准 Agent 测试流程

这套流程把 EDA 数据和模型测试分开：先提取一次真实在线 EDA 证据，再让每个模型在同一份四题测试集上回答。换模型时不要重新提取 EDA，直接复用 `-Evidence`。

标准 `hardwareci-agent-v2` 保留原四题与判分条件。脚本会调用指定厂商，可能产生费用。启动前须确认这四题、目标与数据分享范围。每题只发要求、规则格式及点名目标，不发已知答案、真实接线或整份快照。仅当候选与预先限定的规则语义完全相符时才对两份快照运行；不执行修复。用 `standard` 和 `suite_sha256` 一起比对，指纹覆盖系统提示、题目、期望和八份输入内容。与旧版输入口径不同，不混算。

## 先生成固定测试集

在 Windows、嘉立创 EDA 专业版和 Python 3.11+ 环境中运行：

```powershell
python -m hardwareci doctor --json

$online = "runs/online-standard-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python -m hardwareci examples --out $online
```

这个目录中的 `evidence/01-i2c-pullup-good.json` 到 `04-esp32-c3-carrier-bad.json`（前四组各两份）是本轮固定输入。旧四组导出的短文件名仍可读取，但不能用旧文件补新批次的缺项。不要在同一轮测试中修改或覆盖它。

## 测试一个模型

先在当前 PowerShell 会话配置密钥。密钥不要写入仓库：

```powershell
$env:HARDWARECI_OPENAI_API_KEY = Read-Host "API key" -MaskInput  # PowerShell 7.1+
$env:HARDWARECI_OPENAI_MODEL = "模型名称"
```

然后运行固定测试：

```powershell
.\scripts\run_standard_agent_test.ps1 `
  -Provider openai `
  -Model $env:HARDWARECI_OPENAI_MODEL `
  -Evidence $online
```

脚本会在 `runs/agent-standard-*` 中写入：

- `matrix.json`：四道题的完整逐题结果、延迟和用量
- `standard-summary.json`：便于横向比较的摘要

换模型时只改变 `HARDWARECI_<PROVIDER>_MODEL`，继续使用同一个 `$online` 目录：

```powershell
$env:HARDWARECI_OPENAI_MODEL = "另一个模型名称"
.\scripts\run_standard_agent_test.ps1 -Provider openai -Evidence $online
```

## 通过标准

一个模型只有在以下条件全部满足时才算通过：

```text
schema   = 4
targets  = 4
semantic = 4
status   = PASS
```

含义是：输出合法规则、引用真实器件/引脚/网络、正常版全部通过、故障版全部失败。`NOT_CONFIGURED` 表示本机没有配置密钥或模型名，不代表模型能力失败。

当前固定四题覆盖：I²C 上拉路径、电阻值与路径、接口引脚映射、ESP32-C3 载板双引脚映射。每个模型最多产生四次在线请求，不自动重试。

## 多模型比较

对每个模型重复执行脚本，并保持 `$online` 不变。比较 `standard-summary.json` 中的 `status`、`semantic`、`latency_ms` 和 `usage`。要看稳定性，建议同一模型重复三轮；三轮都使用同一份 `$online`。

目前 CLI 直接支持 `deepseek`、`anthropic`、`openai`、`gemini`、`mistral`、`qwen`。API 中转站需要先增加一个明确命名的适配器，例如 `relay_openai`，再用同一流程测试；不要通过任意环境变量覆盖官方 endpoint。
