# DT01 多层板 DDR3 压力测试

这是独立于十组嘉立创 EDA 演示和四题模型评测的实板源文件测试。上游 [juliancoy/zynqPCB](https://github.com/juliancoy/zynqPCB/tree/5cb7c703f831d22c567289728a168692498f59f9) 公开了制板照片、KiCad 设计和 [MIT 许可](https://github.com/juliancoy/zynqPCB/blob/5cb7c703f831d22c567289728a168692498f59f9/LICENSE)（Copyright 2021 Julian Loiacono）。作者将 DDR3 PS Memory 列为未测试。这里验证工具的检查能力，不认定原板正确。

## 复现

```powershell
python -m pip install -e ".[ddr3]"
python -m hardwareci ddr3 --out runs/board-ddr3
Start-Process runs/board-ddr3/index.html
```

每次使用新目录。程序仅从指定提交下载原始 PCB、导出网表、DDR3 图纸、README 和 LICENSE，逐项校验 SHA-256，不执行上游代码，不上传工程，不调用模型。输出中的 `source/` 仅为本次输入子集，分发设计资料时一并保留原许可。此解析器只覆盖该固定 KiCad 5 案例，不是通用格式转换器。

## 原板结果

数据见 [summary.json](evidence/ddr3-dt01/summary.json)。8 个铜层，299 个封装，U20 连接 U16、U15 两颗 x16 内存。读取范围为 32 个器件（U20、U15、U16、R46 至 R74）的焊盘；针对 DDR3 的 313 条引脚映射和 29 条电阻标称值与上游 `DFTBoard.net` 一致。并未从原理图重新生成网表，也不能由此排除原理图与 PCB 同时存在的设计错误。

U15、U16 的 Value 是 `MT41K256M16HA-125_E`，采购 MPN 是 `MT41K256M16TW-107`。对照上游 [DDR3.sch](https://github.com/juliancoy/zynqPCB/blob/5cb7c703f831d22c567289728a168692498f59f9/DDR3.sch#L67) 和 [BOM](https://github.com/juliancoy/zynqPCB/blob/5cb7c703f831d22c567289728a168692498f59f9/bom/bom_12092019.csv)，两处均保留这种差异。应核对实际装配料、封装及速度等级；字段差异本身不等于器件选错。

## 几何与证据

跟踪 71 条信号网络（8,612 条线段，169 个过孔），逐网核对 195 个端点。按层和过孔建图，沿 BGA 焊盘间的路径计算 XY 中心线长度。共享时钟、地址、控制线逐颗内存计算，不把支路总铜长当作到达任一负载的距离。只追踪控制器到内存，不据此证明到所有电阻的焊盘实际连通。

5 条网络有线段端点落在同网通孔焊盘内而非中心，按唯一落点连接图分量，不为该接触补长度。记录在 `snapshot.json → evidence.routes.*.via_contacts`。遇到缺失连接、环路、歧义或孤立过孔时返回 `UNKNOWN`，不取零代替。此方法不是几何 DRC，不检查不同网络之间的短路或参考平面。

默认团队筛查线是 `--pair-mm 0.5` 和 `--lane-mm 2.5`，不是厂商的限值。4 组 DQS 线差和 4 组 DQ/DM 对本组 DQS 均长偏差纳入规则引擎；两个时钟负载独立汇总。共 6 项超过筛查线：

| 类别 | 标记对象 | XY 偏差 |
|---|---|---:|
| DQS 正负线 | 字节组 3 | 0.833 mm |
| 数据或掩码相对 DQS 均长 | 组 1 DQ11、组 2 DQ16、组 3 DM3 | 4.595、2.830、3.087 mm |
| 时钟正负线 | U16、U15 | 1.508、1.521 mm |

上述偏差是复核线索，不是判废依据。没有封装飞行时间、过孔垂直延迟、分层传播速度、信号完整性仿真或实物读写结果。KiCad 与嘉立创 EDA 的原生 DRC 都未对这块板执行。

## 故障与对照

每次从原始解析结果重新深拷贝，在内存中修改焊盘、属性或走线，重新建图、执行检查和语义比较，不保存成新的 EDA 工程。预期诊断在 `src/hardwareci/ddr3.py` 的 `CASES` 中指定。只有相对原板出现预期变化才计分，基线告警不能拿来凑数。

| 场景 | 默认条件下的新诊断 |
|---|---|
| 交换 U16 的 DQ0 / DQ8；反接 DQS0 | 两个独立场景，分别指向相应的两个球位，FAIL |
| R51 端接从 VTT 改接地；R46 从 240 Ω 改为 24 Ω | 两个独立场景，分别指出错误引脚或阻值，FAIL |
| DQ0 或 DQS0_P 多绕 6 mm | 两个独立场景，分别触发字节组或差分线长规则，FAIL |
| 移除 DQ23 线段或 CK_P 过孔 | 两个独立场景，丢失可追踪路径，UNKNOWN，不称为确诊开路 |

另一次组合测试同时执行跨组交换、端接改接、阻值改错、移除线段和移除过孔，5 种目标响应均出现。仅反转线段存储顺序的无故障对照得到 0 条语义变化，判定不变。这只是有限的回归覆盖，不是泛化准确率或 AI 成绩。

## 结果解释

- `index.html`：多层走线投影及按网络筛选；`snapshot.json`、`rules.json` 和 `checks.json`：原板、规则与逐条判定。
- `summary.json`：来源、板级统计、内存料号、筛查与压力测试摘要。`variants/`：逐例差异与诊断。
- 退出码 0 代表专项复现与预期故障响应成功，不代表板子通过所有检查。筛查项是 warning；改变限值也会改变对注入故障的敏感性。1 表示阻断性规则不满足或实验未符合预期，2 表示输入、覆盖或执行异常。
- 联网回归测试：设置 `$env:HARDWARECI_RUN_DDR3='1'` 后运行 `python -m pytest tests/test_ddr3.py`。
