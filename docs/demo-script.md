# M0 demo script

1. Run `hardwareci doctor --json` and show the actual client version/bridge.
2. Run `hardwareci snapshot --project <isolated>.eprj3 --out runs/good.json`.
3. Run `hardwareci check --snapshot runs/good.json --rules rules.yaml --out runs/check`.
4. Run `hardwareci diff --base runs/good.json --head runs/bad.json --out runs/diff`.
5. Explain that repair currently stops at `DRY_RUN_ONLY`; do not show a fake EDA
   edit or call an incomplete result `VERIFIED_FIX`.
