<#
.SYNOPSIS
Starts (or creates) a PostgreSQL 16 container using Podman or Docker, waits until it is ready,
and seeds the `retail_demo` database with all 5 demo tables & rows.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File sql-analyst\scripts\setup_postgres_container.ps1
#>

param(
    [string]$ContainerName = "pg-retail",
    [string]$Password = "123456",
    [string]$Database = "retail_demo",
    [int]$Port = 5432
)

$ErrorActionPreference = "Stop"

# Pick Podman if available, else Docker
$runtime = $null
if (Get-Command podman -ErrorAction SilentlyContinue) {
    $runtime = "podman"
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    $runtime = "docker"
} else {
    Write-Error "Neither 'podman' nor 'docker' was found on PATH."
    exit 1
}

Write-Host "Using container runtime: $runtime" -ForegroundColor Cyan

$existing = & $runtime ps -a --format "{{.Names}}" | Where-Object { $_ -eq $ContainerName }
if ($existing) {
    $running = & $runtime ps --format "{{.Names}}" | Where-Object { $_ -eq $ContainerName }
    if ($running) {
        Write-Host "[OK] Container '$ContainerName' is already running." -ForegroundColor Green
    } else {
        Write-Host "[START] Starting existing container '$ContainerName'..." -ForegroundColor Yellow
        & $runtime start $ContainerName | Out-Null
    }
} else {
    Write-Host "[CREATE] Creating PostgreSQL 16 container '$ContainerName' on port $Port..." -ForegroundColor Cyan
    & $runtime run -d `
        --name $ContainerName `
        -e "POSTGRES_PASSWORD=$Password" `
        -e "POSTGRES_DB=$Database" `
        -p "${Port}:5432" `
        docker.io/library/postgres:16 | Out-Null
}

Write-Host "Waiting for PostgreSQL inside '$ContainerName' to accept connections..."
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    & $runtime exec $ContainerName pg_isready -U postgres *> $null
    if ($LASTEXITCODE -eq 0) {
        $ready = $true
        break
    }
    Start-Sleep -Seconds 1
}

if (-not $ready) {
    Write-Error "PostgreSQL container '$ContainerName' did not become ready in time."
    exit 1
}
Write-Host "[OK] PostgreSQL is ready." -ForegroundColor Green

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$sqlAnalystDir = Split-Path -Parent $scriptDir
$workspaceRoot = Split-Path -Parent $sqlAnalystDir

$venvPython = Join-Path $workspaceRoot "venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    $venvPython = "python"
}

$pgUrl = "postgresql+psycopg2://postgres:${Password}@localhost:${Port}/${Database}"
Write-Host "Seeding database via scripts/seed_postgres.py..." -ForegroundColor Cyan
& $venvPython (Join-Path $scriptDir "seed_postgres.py") --url $pgUrl
