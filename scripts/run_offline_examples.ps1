param([string]$OutputRoot = "runs/offline-$(Get-Date -Format yyyyMMdd-HHmmss)")
$ErrorActionPreference = "Stop"
python -m hardwareci examples --out $OutputRoot
if ($LASTEXITCODE -ne 0) { throw "offline scenario gate failed" }
Start-Process (Resolve-Path (Join-Path $OutputRoot "index.html"))
