# 在线模型接入与同题测试

模型可以回答问题和提出 HardwareCI DSL 候选，不能替你批准、执行检查或修改 EDA。模型请求与实际测试分开：工作台只将预览范围交给所选通道；本机程序针对已提取的快照判定。密钥不会写入项目、候选或报告。

| 预设 | 参考接口 | 环境变量 |
|---|---|---|
| deepseek | [DeepSeek Anthropic-compatible API](https://api-docs.deepseek.com/guides/anthropic_api/) | `HARDWARECI_DEEPSEEK_*` |
| anthropic | [Anthropic Messages](https://platform.claude.com/docs/en/api/overview) | `HARDWARECI_ANTHROPIC_*` |
| openai | [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) | `HARDWARECI_OPENAI_*` |
| gemini | [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) | `HARDWARECI_GEMINI_*` |
| mistral | [Mistral Chat](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key) | `HARDWARECI_MISTRAL_*` |
| qwen | [阿里云百炼兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | `HARDWARECI_QWEN_*` |

表中每个 API 适配器需要本地配置 `_API_KEY` 和 `_MODEL`；Qwen 还需要控制台分配的 `_WORKSPACE_HOST`。它们不会使用 Codex 登录，禁止跟随重定向，也不接受任意 URL 覆盖。仅配置后才出现在工作台的通道列表中。

要重复测试不同模型并保持输入完全一致，使用[标准 Agent 测试流程](standard-agent-test.md)：只提取一次在线证据，之后为每个模型复用同一个 `-Evidence` 目录。

## 无需新增 API Key 的 Agent 协作

**工作台直聊**：在[设计测试](workbench.md#设计测试)里选 Codex，使用本机 [Codex CLI 非交互调用](https://developers.openai.com/codex/noninteractive/)。不需要 MCP 或额外 API Key，但会使用 Codex 额度。发送时先核对 CLI 登录类型，只接受 ChatGPT 登录；不会自动改用另一个厂商。每条消息在独立临时目录以只读方式运行，从标准输入传入预览内容。延续上下文靠工作台附上最近最多三轮问答，而不是读取其他 Codex 会话。只在勾选摘要时额外取检查数据。候选仍要通过格式、目标和范围校验，等待人工确认。

**外部会话 [MCP](mcp.md)**：在 Codex 或其他支持 stdio MCP 的 Agent 会话里提出要求。工作台只分享获准范围，接收规则候选并等待人确认；本机检查器负责判定。工具只回传受限结果，不提供批准或写入工具。模型由会话提供，MCP 不是另一个模型厂商，也不把协议联调计作厂商接入或标准盲测成绩。

已登录的 Agent 会话也可接收工作台生成的请求，由用户转交 JSON 回答。此时 HardwareCI 不主动访问模型厂商，外部会话自身的用量由该服务决定。不要转交未获授权的设计信息。

公开案例 02 的 [实际请求、候选、审批指纹、两份判定、差异与只读计划](evidence/agent-handoff-20261227/run.json) 和 [确认后的规则](evidence/agent-handoff-20261227/rules.yaml) 可逐项复算：

```powershell
python -m pytest tests/test_intent.py -k public_handoff
```

候选由本次 OpenAI Codex 会话根据自然语言和最小目标清单生成，经人确认后使用 `/api/design` 在已归档的两份真实 EDA 快照上执行。两版原理图 DRC 均无违规；自定义规则正常版 2 PASS，故障版 2 FAIL，唯一语义变化为 R1 从 4.7k 变成 47k。该次授权只到修复预览，未执行写入。记录中的 `null` 表示具体后端版本、延迟或用量无法从转交取得，并非零耗时或零消耗。这不是六家厂商直连实测，也不是独立盲测。

## 在线请求

```powershell
$snapshot = "docs/evidence/online-six-20261221/evidence/01-i2c-pullup-good.json"
python -m hardwareci agent rules `
  --prompt "检查 J1.1 是否连接 I2C_SDA" `
  --snapshot $snapshot `
  --provider openai `
  --share-context `
  --out runs/model-candidate.json
```

该命令会访问指定厂商，可能产生费用。`--share-context` 只附加要求中点名的位号、器件类别、引脚号和网络名，不含实际取值、连线、项目路径及 BOM。省略时只发要求和规则格式。厂商、模型及可获得的用量等元数据保存在候选 `_ai` 中。该文件不能直接用于 `check` 或修复。

```powershell
python -m hardwareci agent review --snapshot $snapshot --candidate runs/model-candidate.json
# 核对目标和规则后，输入上一步显示的完整 review_sha256，不能只给前缀。
$approval = Read-Host "review_sha256"
python -m hardwareci agent review --snapshot $snapshot --candidate runs/model-candidate.json `
  --approve $approval --out runs/reviewed-v1.yaml
python -m hardwareci check --strict --snapshot $snapshot --rules runs/reviewed-v1.yaml --out runs/reviewed-v1
```

`review_sha256` 绑定该快照内容和规则，不能替代写入所需的 `plan_sha256`。审批不会触发第二次模型请求，批准后生成的 YAML 也能在其他兼容版本上复测。

同题测试必须在真实在线快照上执行：

```powershell
python -m hardwareci agent benchmark `
  --live `
  --provider deepseek `
  --provider openai `
  --out runs/model-online
```

每个指定厂商最多四次请求，不自动重试，可能按量计费。四题必须同时通过 schema、目标存在性、正常版 PASS 和故障版 FAIL，才会写入 `live_passed`。没有 API 密钥时命令明确报告 `NOT_CONFIGURED`，不生成厂商成绩。
