param([string]$OutputRoot = 'runs/examples')
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
$cases = @('01-i2c-pullup', '02-resistor-regression', '03-interface-pinmap')
$index = 1
foreach ($case in $cases) {
    $good = (Get-ChildItem "examples/$case/good" -Filter '*.eprj3').FullName
    $bad = (Get-ChildItem "examples/$case/bad" -Filter '*.eprj3').FullName
    $rules = "examples/$case/rules.yaml"
    $goodSnapshot = "$OutputRoot/case$index-good.json"
    $badSnapshot = "$OutputRoot/case$index-bad.json"
    python -m hardwareci snapshot --project $good --out $goodSnapshot
    python -m hardwareci snapshot --project $bad --out $badSnapshot
    python -m hardwareci check --snapshot $goodSnapshot --rules $rules --out "$OutputRoot/case$index-good-check"
    if ($LASTEXITCODE -ne 0) { throw "$case good case did not pass" }
    python -m hardwareci check --snapshot $badSnapshot --rules $rules --out "$OutputRoot/case$index-bad-check"
    if ($LASTEXITCODE -eq 0) { throw "$case bad case unexpectedly passed" }
    python -m hardwareci diff --base $goodSnapshot --head $badSnapshot --out "$OutputRoot/case$index-diff"
    $index++
}
Write-Output "Completed $($cases.Count) real EDA cases."
