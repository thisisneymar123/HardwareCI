# 04 · ESP32-C3 传感器扩展板

J1 参照 [Espressif ESP32-C3-DevKitM-1 排针表](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c3/esp32-c3-devkitm-1/user_guide.html#header-block)，
J2 是同名网络直通排针。本演示只模拟 J1 接口，不含开发板内部电路。
选择 IO0 为 SDA、IO1 为 SCL 是本项目的设计约定，不是芯片固定功能。

J4 的 1 至 4 脚依次为 3V3、GND、I2C_SDA、I2C_SCL。故障版只交换 3、4 脚。
两条网络仍然分离；R1/R2 上拉、C1 的 100nF 和 C2 的 1µF 都不变。
预期 12 项中 10 项通过、2 项失败。测试的是网表约束，不含布局、电源完整性或总线时序。

从仓库根目录运行 `python -m hardwareci examples --out runs/online`，选择本案例查看真实 EDA 原图与差异。
