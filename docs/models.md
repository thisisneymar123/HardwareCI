# 模型接入与同题测试

使用两个协议、六个预设。**预设不是已通过厂商数**。不预填可能下线的模型 ID。
按账号权限把模型名称及密钥配置到本地环境，不要把密钥写进代码、命令行参数或仓库。

| 参数 | 参考接口 | 环境变量前缀 |
|---|---|---|
| deepseek | [DeepSeek Messages](https://api-docs.deepseek.com/guides/anthropic_api/) | HARDWARECI_DEEPSEEK |
| anthropic | [Anthropic Messages](https://platform.claude.com/docs/en/api/overview) | HARDWARECI_ANTHROPIC |
| openai | [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) | HARDWARECI_OPENAI |
| gemini | [Google Gemini 兼容接口](https://ai.google.dev/gemini-api/docs/openai) | HARDWARECI_GEMINI |
| mistral | [Mistral Chat](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key) | HARDWARECI_MISTRAL |
| qwen | [阿里云百炼兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | HARDWARECI_QWEN |

各前缀加 `_API_KEY`、`_MODEL`。百炼还需配置 `HARDWARECI_QWEN_WORKSPACE_HOST`，
值为控制台分配的工作空间域名，不含协议或路径。Messages 也可读取已明确匹配服务地址的
`ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL`。不接受临时改目的地或跳转。

## 离线

```powershell
python -m hardwareci agent benchmark --out runs/archive
```

读取历史 [DeepSeek 候选](evidence/ai-case01-rules.json)，在新版 01 正常/故障快照上重新运行。
不会发请求，不计入新版本厂商数。六种适配器的单测均使用模拟响应。

## 可选真实请求

以下命令会发送提示和公开样例的位号、器件类别、引脚、网络，可能按量计费。
每个指定厂商最多四次请求，不自动重试；不配置就不调用。

```powershell
python -m hardwareci agent benchmark --live --provider deepseek --provider gemini --out runs/compare
```

任务、约束和顺序见 [benchmark.py](../src/hardwareci/agent/benchmark.py)。以同一代码版本和同一组工程执行。
模型只看到正常版的精简上下文；评分检查 JSON 结构、对象是否存在且唯一、要求是否相符，
以及正常版通过、故障版确实失败。四题全部符合且模型一致才计入 `live_passed`。
`matrix.json` 记录套题摘要、参数、模型、延时、可得用量和候选；不估算未知费用。
02 的修复仅生成计划，不等于 EDA 写入成功，不统计为实际修复通过率。

单独生成候选（一次真实请求）：

```powershell
python -m hardwareci agent rules --provider deepseek --prompt "检查 R1 等于 4700 欧姆" --snapshot docs/evidence/m45/02-good.json --out runs/candidate.json
```

此命令默认只发送提示，快照用于本地对象校验。仅在授权后加 `--share-context` 才发送精简引脚表。
人工审核规则后另行运行 `check`，不执行模型返回的代码、路径或修复命令。
