# Case 03: Interface Pin Miswire

Good maps `J1.1=I2C_SDA` and `J1.2=I2C_SCL`. Bad is a real EDA copy in which
the SDA wire/label was removed and `J1.1` was connected to `I2C_WRONG` using the
Source wire and net-label APIs.

```powershell
hardwareci snapshot --project good/hardwareci-03-interface-pinmap-good.eprj3 --out runs/c03-good.json
hardwareci snapshot --project bad/hardwareci-03-interface-pinmap-bad.eprj3 --out runs/c03-bad.json
hardwareci check --snapshot runs/c03-bad.json --rules rules.yaml --out runs/c03-bad-check
hardwareci diff --base runs/c03-good.json --head runs/c03-bad.json --out runs/c03-diff
```

Expected: only `J1-SDA-PINMAP` fails; SCL and net-distinct rules remain PASS,
and the diff identifies the SDA pin/network change.
