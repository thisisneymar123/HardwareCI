# 01 · SCL 上拉缺失

正常版 R1 和 R2 分别从 SDA、SCL 接到 3V3，均为 4.7kΩ。故障版只移除 R2 及其导线。
J1.2 仍在 SCL，不能把上拉缺失误判为引脚错接。SCL-PULLUP 明确失败，
R2-VALUE 因没有该器件返回 UNKNOWN，故障版退出码 2。

从仓库根目录运行 `python -m hardwareci examples --out runs/online`，选择本案例查看真实 EDA 原图与差异。
