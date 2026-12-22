# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `C1-DECOUPLING` | **FAIL** | error | 没有足够的满足条件的无源器件 |
| `C2-BULK` | **PASS** | error | 存在满足路径约束的无源器件 |
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `RESET-PULLUP` | **FAIL** | error | 没有足够的满足条件的无源器件 |
| `U1-GROUND` | **PASS** | error | 引脚网络满足约束 |
| `U1-POWER` | **PASS** | error | 引脚网络满足约束 |
