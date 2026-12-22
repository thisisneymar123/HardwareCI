# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `BULK` | **PASS** | error | 存在满足路径约束的无源器件 |
| `DECOUPLING` | **PASS** | error | 存在满足路径约束的无源器件 |
| `I2C-NETS-DISTINCT` | **PASS** | error | 两个锚点网络不同 |
| `IO0-SDA` | **PASS** | error | 引脚网络满足约束 |
| `IO1-SCL` | **PASS** | error | 引脚网络满足约束 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `SCL-PULLUP` | **PASS** | error | 存在满足路径约束的无源器件 |
| `SDA-PULLUP` | **PASS** | error | 存在满足路径约束的无源器件 |
| `SENSOR-GROUND` | **PASS** | error | 引脚网络满足约束 |
| `SENSOR-POWER` | **PASS** | error | 引脚网络满足约束 |
| `SENSOR-SCL` | **FAIL** | error | 引脚连接到错误网络 |
| `SENSOR-SDA` | **FAIL** | error | 引脚连接到错误网络 |
