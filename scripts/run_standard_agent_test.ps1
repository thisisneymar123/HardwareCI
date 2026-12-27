[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Provider,
    [string]$Model,
    [string]$Evidence,
    [string]$Output,
    [int]$Timeout = 60
)

$ErrorActionPreference = "Stop"

# The EDA extraction is deliberately separate from the model run. Reusing the
# same Evidence directory makes every model answer the identical four questions.
$root = (Get-Location).Path
if (-not $Output) {
    $Output = Join-Path $root ("runs/agent-standard-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
if (Test-Path -LiteralPath $Output) {
    throw "Output directory already exists: $Output"
}

if ($Evidence) {
    $evidenceRoot = (Resolve-Path -LiteralPath $Evidence).Path
} else {
    $evidenceRoot = Join-Path $root ("runs/online-standard-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
    & python -m hardwareci examples --out $evidenceRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Online EDA evidence generation failed with exit code $LASTEXITCODE"
    }
}

$requiredEvidence = Join-Path $evidenceRoot "evidence/01-i2c-pullup-good.json"
$legacyEvidence = Join-Path $evidenceRoot "evidence/01-good.json"
if (-not (Test-Path -LiteralPath $requiredEvidence) -and -not (Test-Path -LiteralPath $legacyEvidence)) {
    throw "Evidence directory is not a HardwareCI online run: $evidenceRoot"
}

$modelVariable = "HARDWARECI_{0}_MODEL" -f $Provider.ToUpperInvariant()
$previousModel = [Environment]::GetEnvironmentVariable($modelVariable, "Process")
$benchmarkCode = 2
$started = (Get-Date).ToUniversalTime()

try {
    if ($PSBoundParameters.ContainsKey("Model")) {
        [Environment]::SetEnvironmentVariable($modelVariable, $Model, "Process")
    }

    & python -m hardwareci agent benchmark `
        --live `
        --input $evidenceRoot `
        --provider $Provider `
        --out $Output `
        --timeout $Timeout
    $benchmarkCode = $LASTEXITCODE

    $matrixPath = Join-Path $Output "matrix.json"
    if (-not (Test-Path -LiteralPath $matrixPath)) {
        throw "Benchmark did not produce matrix.json"
    }

    $matrix = Get-Content -LiteralPath $matrixPath -Raw | ConvertFrom-Json
    $entry = $matrix.providers.PSObject.Properties[$Provider].Value
    $summary = [ordered]@{
        standard = $matrix.standard
        provider = $Provider
        model = if ($entry) { ($entry.cases | ForEach-Object { $_.model } | Where-Object { $_ } | Select-Object -First 1) } else { $null }
        evidence = $evidenceRoot
        suite_sha256 = $matrix.suite_sha256
        status = if ($entry) { $entry.status } else { "NOT_RUN" }
        schema = if ($entry -and $null -ne $entry.schema) { $entry.schema } else { 0 }
        targets = if ($entry -and $null -ne $entry.targets) { $entry.targets } else { 0 }
        semantic = if ($entry -and $null -ne $entry.semantic) { $entry.semantic } else { 0 }
        latency_ms = if ($entry) { @($entry.cases | ForEach-Object { $_.latency_ms } | Where-Object { $null -ne $_ }) } else { @() }
        usage = if ($entry) { @($entry.cases | ForEach-Object { $_.usage } | Where-Object { $null -ne $_ }) } else { @() }
        live_passed = @($matrix.live_passed)
        benchmark_exit_code = $benchmarkCode
        started_at = $started.ToString("o")
        finished_at = (Get-Date).ToUniversalTime().ToString("o")
    }
    $summary | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $Output "standard-summary.json") -Encoding UTF8
    Write-Host ("Standard test: {0} / {1}; output: {2}" -f $Provider, $summary.status, (Resolve-Path $Output).Path)
} finally {
    if ($null -eq $previousModel) {
        [Environment]::SetEnvironmentVariable($modelVariable, $null, "Process")
    } else {
        [Environment]::SetEnvironmentVariable($modelVariable, $previousModel, "Process")
    }
}

exit $benchmarkCode
