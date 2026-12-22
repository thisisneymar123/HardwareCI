# HardwareCI check

- exit_code: `1`

| Rule | Status | Severity | Explanation |
|---|---|---|---|
| `NATIVE-DRC` | **PASS** | error | 原生 DRC 没有阻断性违规 |
| `R1-SDA-PULLUP` | **FAIL** | error | 没有足够的满足条件的无源器件 |
| `R1-VALUE` | **FAIL** | error | 器件值不满足约束 |
