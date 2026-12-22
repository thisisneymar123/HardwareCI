# 02 I²C 上拉遗漏

Good 版有 SDA、SCL 两个 4.7kΩ 外部上拉。Bad 版删除 `R2`，因此 SCL 上拉失败，器件值规则对不存在的 R2 返回 `UNKNOWN`，不会伪造 PASS。
