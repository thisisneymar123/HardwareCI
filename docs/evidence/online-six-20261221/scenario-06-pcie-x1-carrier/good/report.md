# HardwareCI check

- exit_code: `0`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `C1-DECOUPLING` | **PASS** | error | 存在满足路径约束的无源器件 |
| `C2-BULK` | **PASS** | error | 存在满足路径约束的无源器件 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `REFCLK-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `REFCLK-PAIR` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `REFCLK-SKEW` | **PASS** | error | 差分对长度差在约束内 |
| `RX-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `RX-PAIR` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `RX-SKEW` | **PASS** | error | 差分对长度差在约束内 |
| `TX-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `TX-PAIR` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `TX-SKEW` | **PASS** | error | 差分对长度差在约束内 |
