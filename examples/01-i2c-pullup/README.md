# Case 01: I2C Pull-up Missing

Good has `R1=4.7k` between `3V3` and `I2C_SDA`, `R2=4.7k` between `3V3`
and `I2C_SCL`, and `J1.1/J1.2` on SDA/SCL. Bad is a real EDA copy in which
`R2` and its wires were removed with `SCH_SourcePrimitiveComponent.remove`.

```powershell
hardwareci snapshot --project good/hardwareci-01-i2c-pullup-good.eprj3 --out runs/c01-good.json
hardwareci snapshot --project bad/hardwareci-01-i2c-pullup-bad.eprj3 --out runs/c01-bad.json
hardwareci check --snapshot runs/c01-good.json --rules rules.yaml --out runs/c01-good-check
hardwareci check --snapshot runs/c01-bad.json --rules rules.yaml --out runs/c01-bad-check
hardwareci diff --base runs/c01-good.json --head runs/c01-bad.json --out runs/c01-diff
```

Expected: good 6/6 PASS; bad has R2/SCL failures or unknown and the diff
contains component removal plus pin/net endpoint changes.
