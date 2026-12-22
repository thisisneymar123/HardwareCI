# 03 · 引脚错接

正常版 J1.1 接 I2C_SDA，J1.2 接 I2C_SCL。故障版只把 J1.1 接至 IRQ。
SDA 和 IRQ 的端点集合发生变化，不能归类为仅修改网络名称。J1.2 和网络分离检查仍通过。

从仓库根目录运行 `python -m hardwareci examples --out runs/online`，选择本案例查看真实 EDA 原图与差异。
