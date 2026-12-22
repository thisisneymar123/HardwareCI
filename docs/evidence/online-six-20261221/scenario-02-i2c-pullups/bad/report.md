# HardwareCI check

- exit_code: `2`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `I2C-NETS-DISTINCT` | **PASS** | error | 两个锚点网络不同 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `R1-VALUE` | **PASS** | error | 器件值满足约束 |
| `R2-VALUE` | **UNKNOWN** | error | 位号不存在或不唯一 |
| `SCL-PINMAP` | **PASS** | error | 引脚网络满足约束 |
| `SCL-PULLUP` | **FAIL** | error | 没有足够的满足条件的无源器件 |
| `SDA-PINMAP` | **PASS** | error | 引脚网络满足约束 |
| `SDA-PULLUP` | **PASS** | error | 存在满足路径约束的无源器件 |
