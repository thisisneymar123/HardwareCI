# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `USB-DIFF` | **PASS** | error | 差分对正负端点和网络数量满足约束 |
| `USB-GROUND` | **PASS** | error | 引脚网络满足约束 |
| `USB-IMPEDANCE` | **FAIL** | error | 差分对阻抗超出容差 |
| `USB-SKEW` | **FAIL** | error | 差分对长度差超出约束 |
| `USB-VBUS` | **PASS** | error | 引脚网络满足约束 |
