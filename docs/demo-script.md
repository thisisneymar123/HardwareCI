# 在线演示脚本（3–5 分钟）

1. 确认 EDA bridge：

   ```powershell
   python -m hardwareci doctor --json
   ```

2. 运行全部十组真实案例并打开报告：

   ```powershell
   python -m hardwareci examples --out runs/demo
   Start-Process runs/demo/index.html
   ```

3. 先看 `01-i2c-pullup`：现有基线的 SDA/SCL 上拉和缺失 R2。
4. 切到 `02-resistor-regression`：展示 R1 从 4.7kΩ 变成 47kΩ 的真实提取、diff 和审批计划。
5. 再看 `examples/scenarios/01-resistor-value` 至 `04-power-decoupling`：逐步展示属性、上拉、SPI pinmap 和去耦回归。
6. 看 `examples/scenarios/05-usb2-highspeed`：展示真实 PCB D+/D− 走线长度差和受追踪的设计阻抗约束。
7. 最后看 `examples/scenarios/06-pcie-x1-carrier`：展示 U1.14 RX_N 误接、三组差分网络和真实 RX_N 过长。
8. 强调报告中的客户端版本、session 关闭状态、网表来源和原理图 DRC；不要把它表述成 PCB 生产、阻抗实测或 EMC 认证。

视频发布时使用 [发布信息](video-release.md)，其中的参赛话题必须原样保留：`#嘉立创EDA AI生态热身赛`。
