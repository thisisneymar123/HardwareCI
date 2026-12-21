param([string]$OutputRoot = "runs/examples-$(Get-Date -Format yyyyMMdd-HHmmss)", [switch]$Offline)
$ErrorActionPreference = 'Stop'
$arguments = @('examples', '--out', $OutputRoot)
if ($Offline) { $arguments += '--offline' }
python -m hardwareci @arguments
exit $LASTEXITCODE
