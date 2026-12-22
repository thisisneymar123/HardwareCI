# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `I2C-NETS-DISTINCT` | **PASS** | error | 两个锚点网络不同 |
| `J1-SCL-PINMAP` | **PASS** | error | 引脚网络满足约束 |
| `J1-SDA-PINMAP` | **FAIL** | error | 引脚连接到错误网络 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
