# HardwareCI check

- exit_code: `0`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `I2C-NETS-DISTINCT` | **PASS** | error | 两个锚点网络不同 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `R1-VALUE` | **PASS** | error | 器件值满足约束 |
| `R2-VALUE` | **PASS** | error | 器件值满足约束 |
| `SCL-PINMAP` | **PASS** | error | 引脚网络满足约束 |
| `SCL-PULLUP` | **PASS** | error | 存在满足路径约束的无源器件 |
| `SDA-PINMAP` | **PASS** | error | 引脚网络满足约束 |
| `SDA-PULLUP` | **PASS** | error | 存在满足路径约束的无源器件 |
