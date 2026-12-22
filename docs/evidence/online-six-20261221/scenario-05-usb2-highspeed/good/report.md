# HardwareCI check

- exit_code: `0`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `USB-DIFF` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `USB-GROUND` | **PASS** | error | 引脚网络满足约束 |
| `USB-IMPEDANCE` | **PASS** | error | 差分对阻抗在容差内 |
| `USB-SKEW` | **PASS** | error | 差分对长度差在约束内 |
| `USB-VBUS` | **PASS** | error | 引脚网络满足约束 |
