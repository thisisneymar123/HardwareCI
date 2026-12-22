# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `C1-DECOUPLING` | **PASS** | error | 存在满足路径约束的无源器件 |
| `C2-BULK` | **PASS** | error | 存在满足路径约束的无源器件 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `REFCLK-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `REFCLK-PAIR` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `REFCLK-SKEW` | **PASS** | error | 差分对长度差在约束内 |
| `RX-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `RX-PAIR` | **FAIL** | error | 差分对端点或网络配对错误 |
| `RX-SKEW` | **FAIL** | error | 差分对长度差超出约束 |
| `TX-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `TX-PAIR` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `TX-SKEW` | **PASS** | error | 差分对长度差在约束内 |
