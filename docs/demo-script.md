# 全离线演示脚本（3–5 分钟）

所有演示都使用仓库内的公开 fixture，不显示账号、密钥、本机路径或私人工程。

1. 运行全部场景并打开报告：

   ```powershell
   python -m hardwareci examples --out runs/demo
   Start-Process runs/demo/index.html
   ```

2. 先看 `01-resistor-value`：正常版 PASS，故障版显示 `R1 1kΩ → 10kΩ`。
3. 切到 `02-i2c-pullups`：说明 R2 被移除，J1.2 仍然接在 SCL，所以是“上拉缺失”而不是“引脚错接”。
4. 切到 `05-usb2-highspeed`：正常版的 D+/D− 长度差和 90Ω 阻抗通过，故障版报告两个高速约束失败。
5. 切到 `06-pcie-x1-carrier`：展示三组 TX/RX/REFCLK 差分对。故障版的 RX− 接到 RX+，同时长度变长，报告 `RX-PAIR` 和 `RX-SKEW`。
6. 运行归档模型回放：

   ```powershell
   python -m hardwareci agent benchmark --out runs/model-replay
   ```

   强调这是离线回放，不是本次联网调用，也不能据此宣称模型厂商成绩。

高速场景是结构约束演示，不要表述为已通过 PCB 生产、信号完整性、EMC 或协议认证。
