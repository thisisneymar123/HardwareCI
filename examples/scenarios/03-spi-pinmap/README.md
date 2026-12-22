# 03 SPI 引脚映射

Good 版的 J1.3/J1.4 分别是 MOSI/MISO。Bad 版只在接口端互换两条数据线，规则引擎必须定位两条 pinmap 失败，而不把未变化的 CS/SCK 误报为变化。
