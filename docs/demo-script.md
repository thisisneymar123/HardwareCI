# 演示脚本（待录制）

1. 打开 ESP32-C3 故障版。说明约定 J4.3 为 SDA、J4.4 为 SCL。
2. 运行原生 DRC，显示零违规。运行规则，显示相反的实际接线和两条 FAIL。
3. 在 HTML 报告切换正常版、故障版，放大真实图页，复核网络端点变化。
4. 打开案例 02，展示阻值变化、受影响的两条规则和完整审批哈希。
   未批准时停在计划；只有获批并完成真实重开重验后才演示成功写入。
5. 回放已归档的模型候选。说明实际接入的版本和本次是否联网，避免把预设数当作成绩。

```powershell
python -m hardwareci doctor --json
python -m hardwareci examples --out runs/demo
Start-Process runs/demo/index.html
Get-Content runs/demo/02-resistor-regression/plan.json
python -m hardwareci agent benchmark --out runs/model-demo
```

只录制公开样例。不要显示账号、密钥、私人文件路径或其他 EDA 标签页。
