# Case 02: Resistor Value Regression

Good has real R1/R2 `4.7k` properties. Bad is a real EDA copy in which the
Source API changed R1's property to `47k` and persisted it before the session
closed.

```powershell
hardwareci snapshot --project good/hardwareci-02-resistor-regression-good.eprj3 --out runs/c02-good.json
hardwareci snapshot --project bad/hardwareci-02-resistor-regression-bad.eprj3 --out runs/c02-bad.json
hardwareci check --snapshot runs/c02-bad.json --rules rules.yaml --out runs/c02-bad-check
hardwareci diff --base runs/c02-good.json --head runs/c02-bad.json --out runs/c02-diff
hardwareci repair plan --snapshot runs/c02-bad.json --rules rules.yaml --out runs/c02-plan.json
```

Expected: bad fails R1 value and pull-up rules; diff contains one
`COMPONENT_VALUE_CHANGED`. The checked-in `repaired/` project is the actual
isolated output from the approved plan; it was reopened independently and both
rules returned PASS.
