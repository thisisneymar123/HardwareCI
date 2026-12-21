# 模型接入与同题测试

模型适配器只生成 HardwareCI DSL 候选，不能打开工程、执行 shell 或修改快照。核心回归默认完全离线。

| 预设 | 参考接口 | 环境变量 |
|---|---|---|
| deepseek | [DeepSeek Anthropic-compatible API](https://api-docs.deepseek.com/guides/anthropic_api/) | `HARDWARECI_DEEPSEEK_*` |
| anthropic | [Anthropic Messages](https://platform.claude.com/docs/en/api/overview) | `HARDWARECI_ANTHROPIC_*` |
| openai | [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) | `HARDWARECI_OPENAI_*` |
| gemini | [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) | `HARDWARECI_GEMINI_*` |
| mistral | [Mistral Chat](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key) | `HARDWARECI_MISTRAL_*` |
| qwen | [阿里云百炼兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | `HARDWARECI_QWEN_*` |

每个厂商需要本地配置 `_API_KEY` 和 `_MODEL`；Qwen 还需要控制台分配的 `_WORKSPACE_HOST`。密钥不会写入仓库、日志或报告。适配器禁止跟随重定向，也不接受任意 URL 覆盖。

## 离线回放

```powershell
python -m hardwareci agent benchmark --out runs/model-replay
```

它读取 `docs/evidence/ai-case01-rules.json` 中已经归档的候选，把候选重新放到当前 `02-i2c-pullups` 离线快照上。不会联网，也不计入新版本厂商成绩。

## 可选真实请求

```powershell
python -m hardwareci agent benchmark --live --provider deepseek --provider gemini --out runs/compare
```

每个指定厂商最多四次请求，不自动重试，可能按量计费。只发送当前仓库自建 fixture 的最小引脚、网络和约束上下文；没有 `--share-context` 的单次候选命令默认只发送用户提示。四题必须同时通过 schema、目标存在性、正常版 PASS、故障版 FAIL，才会写入 `live_passed`。不把预设数量当成已通过厂商数。
