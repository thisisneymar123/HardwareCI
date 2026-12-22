# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `J1-SPI-CS` | **PASS** | error | 引脚网络满足约束 |
| `J1-SPI-MISO` | **FAIL** | error | 引脚连接到错误网络 |
| `J1-SPI-MOSI` | **FAIL** | error | 引脚连接到错误网络 |
| `J1-SPI-SCK` | **PASS** | error | 引脚网络满足约束 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `SPI-DATA-DISTINCT` | **PASS** | error | 两个锚点网络不同 |
