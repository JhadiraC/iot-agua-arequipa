<#
.SYNOPSIS
  Ejecuta de forma reproducible los 3 escenarios de carga del curso (5, 50 y 200 nodos ESP32)
  con Locust en ventanas cortas (45s por defecto) para cuidar la cuota gratuita de Firestore.

.EXAMPLE
  .\load-tests\run_scenarios.ps1 -TargetUrl "http://127.0.0.1:8080" -ApiKey "tu-api-key"
#>

param(
    [Parameter(Mandatory = $false)]
    [string]$TargetUrl = "http://127.0.0.1:8080",

    [Parameter(Mandatory = $false)]
    [string]$ApiKey = $env:IOT_API_KEY,

    [Parameter(Mandatory = $false)]
    [string]$Duration = "45s"
)

if (-not $ApiKey) {
    Write-Error "Debes pasar -ApiKey o definir la variable de entorno IOT_API_KEY."
    exit 1
}

$env:IOT_API_KEY = $ApiKey
$resultsDir = Join-Path $PSScriptRoot "results"
New-Item -ItemType Directory -Force -Path $resultsDir | Out-Null

$locustExe = Join-Path (Split-Path $PSScriptRoot -Parent) "backend\.venv\Scripts\locust.exe"
if (-not (Test-Path $locustExe)) {
    $locustExe = "locust"
}

$scenarios = @(
    @{ Name = "run_5";   Users = 5;   Rate = 5  },
    @{ Name = "run_50";  Users = 50;  Rate = 10 },
    @{ Name = "run_200"; Users = 200; Rate = 25 }
)

foreach ($sc in $scenarios) {
    $prefix = Join-Path $resultsDir $sc.Name
    Write-Host "`n=== Escenario $($sc.Name): $($sc.Users) nodos concurrentes durante $Duration ===" -ForegroundColor Cyan
    & $locustExe -f (Join-Path $PSScriptRoot "locustfile.py") `
        --headless `
        -u $sc.Users `
        -r $sc.Rate `
        -t $Duration `
        --host $TargetUrl `
        --csv $prefix
}

Write-Host "`nResultados exportados en: $resultsDir" -ForegroundColor Green
