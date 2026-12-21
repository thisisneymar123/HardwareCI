# 在线模型接入与同题测试

模型适配器只生成 HardwareCI DSL 候选，不能打开工程、执行 shell 或修改 EDA。模型请求使用本次在线提取的最小引脚/网络上下文，密钥不会写入仓库、日志或报告。

| 预设 | 参考接口 | 环境变量 |
|---|---|---|
| deepseek | [DeepSeek Anthropic-compatible API](https://api-docs.deepseek.com/guides/anthropic_api/) | `HARDWARECI_DEEPSEEK_*` |
| anthropic | [Anthropic Messages](https://platform.claude.com/docs/en/api/overview) | `HARDWARECI_ANTHROPIC_*` |
| openai | [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) | `HARDWARECI_OPENAI_*` |
| gemini | [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) | `HARDWARECI_GEMINI_*` |
| mistral | [Mistral Chat](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key) | `HARDWARECI_MISTRAL_*` |
| qwen | [阿里云百炼兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | `HARDWARECI_QWEN_*` |

每个厂商需要本地配置 `_API_KEY` 和 `_MODEL`；Qwen 还需要控制台分配的 `_WORKSPACE_HOST`。适配器禁止跟随重定向，也不接受任意 URL 覆盖。

要重复测试不同模型并保持输入完全一致，使用[标准 Agent 测试流程](standard-agent-test.md)：只提取一次在线证据，之后为每个模型复用同一个 `-Evidence` 目录。

## 在线请求

```powershell
python -m hardwareci agent rules `
  --prompt "检查 J1.1 是否连接 I2C_SDA" `
  --snapshot runs/online-*/evidence/01-good.json `
  --provider openai `
  --share-context `
  --out runs/model-candidate.json
```

同题测试必须在真实在线快照上执行：

```powershell
python -m hardwareci agent benchmark `
  --live `
  --provider deepseek `
  --provider openai `
  --out runs/model-online
```

每个指定厂商最多四次请求，不自动重试，可能按量计费。四题必须同时通过 schema、目标存在性、正常版 PASS 和故障版 FAIL，才会写入 `live_passed`。没有 API 密钥时命令明确报告 `NOT_CONFIGURED`，不生成厂商成绩。
