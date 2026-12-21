# HardwareCI 3-5 分钟真实演示

以下命令在 Windows + JLCEDA Pro 4.1.126 上已经跑过。路径可替换为
`examples/` 下的相对路径。

1. 探测真实 CLI：

   ```powershell
   hardwareci doctor --json
   ```

2. 展示 case 01 的真实 good/bad 原理图网表和规则结果：

   ```powershell
   hardwareci snapshot --project examples/01-i2c-pullup/good/hardwareci-01-i2c-pullup-good.eprj3 --out runs/case01-good.json
   hardwareci snapshot --project examples/01-i2c-pullup/bad/hardwareci-01-i2c-pullup-bad.eprj3 --out runs/case01-bad.json
   hardwareci check --snapshot runs/case01-good.json --rules examples/01-i2c-pullup/rules.yaml --out runs/case01-good-check
   hardwareci check --snapshot runs/case01-bad.json --rules examples/01-i2c-pullup/rules.yaml --out runs/case01-bad-check
   hardwareci diff --base runs/case01-good.json --head runs/case01-bad.json --out runs/case01-diff
   ```

   Good 工程为 6/6 PASS；bad 工程因 R2 删除而出现 R2/SCL 失败或未知，
   diff 会指出器件删除和网络端点变化。

3. 展示真实原生 DRC：

   ```powershell
   hardwareci native-check --project examples/01-i2c-pullup/good/hardwareci-01-i2c-pullup-good.eprj3 --out runs/native-drc.json
   ```

   结果中 error 为 0，但默认图框会产生 warning；warning 不被静默包装成
   “整板通过”。

4. 展示安全修复闭环：

   ```powershell
   hardwareci snapshot --project examples/02-resistor-regression/bad/hardwareci-02-resistor-regression-bad.eprj3 --out runs/case02-bad.json
   hardwareci repair plan --snapshot runs/case02-bad.json --rules examples/02-resistor-regression/rules.yaml --out runs/case02-plan.json
   hardwareci repair apply --project examples/02-resistor-regression/bad/hardwareci-02-resistor-regression-bad.eprj3 --plan runs/case02-plan.json --rules examples/02-resistor-regression/rules.yaml --output runs/case02-repaired/hardwareci-02-fixed.eprj3 --approve <plan_id> --report runs/case02-repaired/report.json
   ```

   `repair apply` 只在新目录中执行，要求 plan ID、plan hash 和源工程 hash
   同时匹配。它保存、等待持久化、关闭并重开，再独立提取网表和规则；成功
   状态只能是 `VERIFIED_FIX`。

5. 展示 AI 只生成候选、不绕过规则：

   ```powershell
   hardwareci agent rules --prompt "Generate exact HardwareCI DSL rules for the I2C pull-up intent." --snapshot runs/case01-good.json --out runs/ai-rules.json
   hardwareci check --snapshot runs/case01-good.json --rules runs/ai-rules.json --out runs/ai-check
   ```

   模型输出先过 schema/DSL 校验，再由同一个确定性引擎运行；模型不能
   宣布电路安全，也没有 EDA 写权限。
