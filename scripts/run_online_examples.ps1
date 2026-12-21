$ErrorActionPreference = "Stop"
$out = Join-Path (Get-Location) ("runs/online-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
python -m hardwareci examples --out $out
Start-Process (Join-Path $out "index.html")
