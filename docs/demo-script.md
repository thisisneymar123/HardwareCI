# 在线演示脚本（3–5 分钟）

1. 确认 EDA bridge：

   ```powershell
   python -m hardwareci doctor --json
   ```

2. 运行四组真实案例并打开报告：

   ```powershell
   python -m hardwareci examples --out runs/demo
   Start-Process runs/demo/index.html
   ```

3. 先看 `01-i2c-pullup`：正常版 7 条规则通过，故障版显示 R2 缺失和 SCL 上拉失败。
4. 切到 `02-resistor-regression`：展示 R1 从 4.7kΩ 变成 47kΩ 的真实提取、diff 和审批计划。
5. 切到 `03-interface-pinmap`：展示 J1.1 从 SDA 接到 IRQ，J1.2 保持不变。
6. 最后看 `04-esp32-c3-carrier`：展示双排针、I²C、供电、去耦和传感器端口错接。
7. 强调报告中的客户端版本、session 关闭状态、网表来源和原生 DRC 结果；不要把它表述成 PCB 生产或 EMC 认证。

视频发布时使用 [发布信息](video-release.md)，其中的参赛话题必须原样保留：`#嘉立创EDA AI生态热身赛`。
