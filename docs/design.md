# 实现设计

## 在线数据流

`examples/*/*.eprj3` 是真实嘉立创 EDA 工程。运行器先执行 `format validate`，再把工程复制到临时目录，通过 `lceda-pro` 打开 headless session，等待文档一致后读取真实 JLCEDA 网表和原生原理图 DRC。session 关闭、工程哈希、客户端版本和命令证据都写入本次报告。

`rules.yaml` 只表达设计意图；规则引擎不猜网络、不让模型给自己评分。正常版和故障版都必须重新从 EDA 提取，之后才做规则检查和语义 diff。

## 高速案例边界

`examples/scenarios/05-usb2-highspeed` 和 `06-pcie-x1-carrier` 还包含真实 PCB 走线、端点过孔和板框。适配器通过 `pcb_Net.getAllNets()` 读回长度并换算为毫米；USB/PCIe 的阻抗值来自同目录公开的 `hardwareci-constraints.json` 设计约束，报告会标注 `design_constraint`，不是板厂阻抗测试。批量快照把 PCB DRC 记录为 `NOT_RUN`，避免把未完成的 PCB 规则检查宣传成通过。

## Diff

器件按 `refdes + page_id` 匹配，网络端点从组件引脚重新推导。端点集合相同而名称变化才报告 `NET_RENAMED`；器件值、器件移除和引脚网络变化分别报告独立事件。工程绝对路径不会进入比较键。

## 修复边界

修复先生成带 `plan_sha256` 的计划。只有明确标记为通用电阻、值可变、位号唯一且旧值匹配时，才允许复制到新目录并通过 EDA API 修改。保存后必须等待持久化、重新读取属性、重新提取快照并检查精确 diff；任何前置条件不符都会阻断。

## AI 边界

模型只生成规则候选。候选先过 JSON Schema，再检查位号、引脚和网络在本次在线快照中存在且唯一；确定性引擎负责最终 PASS/FAIL/UNKNOWN。模型不能打开工程、执行 shell 或修改 EDA。

## 运行边界

真实 EDA 集成需要 Windows、本机嘉立创 EDA Pro 和可用 CLI bridge。GitHub Actions 只运行不依赖桌面客户端的 Python 单元测试；它不会把单元 fixture 宣称成 EDA 集成结果。
