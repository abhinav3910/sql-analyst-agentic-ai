<#
.SYNOPSIS
Builds the SQL Analyst image and runs the full stack (PostgreSQL 16 + SQL Analyst UI)
in Podman or Docker. Works even if podman-compose / docker compose is not installed.

.EXAMPLE
# Run full stack (Postgres container + SQL Analyst container on http://localhost:8000)
powershell -ExecutionPolicy Bypass -File sql-analyst\scripts\run_container_app.ps1

# Or connect the app container to your existing local Windows/pgAdmin PostgreSQL on port 5432:
powershell -ExecutionPolicy Bypass -File sql-analyst\scripts\run_container_app.ps1 -UseHostPostgres

# Stop and remove the containers:
powershell -ExecutionPolicy Bypass -File sql-analyst\scripts\run_container_app.ps1 -Down
#>

param(
    [switch]$UseHostPostgres,
    [switch]$Down,
    [string]$Password = "123456",
    [string]$Database = "retail_demo",
    [int]$AppPort = 8000,
    [int]$PgPort = 5432
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$sqlAnalystDir = Split-Path -Parent $scriptDir

$runtime = $null
if (Get-Command podman -ErrorAction SilentlyContinue) {
    $runtime = "podman"
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    $runtime = "docker"
} else {
    Write-Error "Neither 'podman' nor 'docker' was found on PATH."
    exit 1
}

$networkName = "sql-analyst-net"
$pgContainer = "pg-retail"
$appContainer = "sql-analyst-app"
$imageName = "sql-analyst:v1"

if ($Down) {
    Write-Host "Stopping and removing containers using $runtime..." -ForegroundColor Yellow
    & $runtime rm -f $appContainer $pgContainer 2>$null | Out-Null
    Write-Host "[OK] Containers removed." -ForegroundColor Green
    exit 0
}

Write-Host "Using container runtime: $runtime" -ForegroundColor Cyan

# Ensure shared bridge network exists
$netExists = & $runtime network ls --format "{{.Name}}" | Where-Object { $_ -eq $networkName }
if (-not $netExists) {
    & $runtime network create $networkName | Out-Null
}

# Build SQL Analyst image
Write-Host "[BUILD] Building image '$imageName' from $sqlAnalystDir..." -ForegroundColor Cyan
& $runtime build -t $imageName $sqlAnalystDir

$hostAlias = if ($runtime -eq "podman") { "host.containers.internal" } else { "host.docker.internal" }

if ($UseHostPostgres) {
    $dbUrl = "postgresql+psycopg2://postgres:${Password}@${hostAlias}:${PgPort}/${Database}"
    Write-Host "[INFO] Connecting container to host PostgreSQL via $hostAlias`:$PgPort" -ForegroundColor Cyan
} else {
    # Start or reuse PostgreSQL container on the shared network
    $pgExists = & $runtime ps -a --format "{{.Names}}" | Where-Object { $_ -eq $pgContainer }
    if ($pgExists) {
        $pgRunning = & $runtime ps --format "{{.Names}}" | Where-Object { $_ -eq $pgContainer }
        if (-not $pgRunning) {
            Write-Host "[START] Starting existing '$pgContainer'..." -ForegroundColor Yellow
            & $runtime start $pgContainer | Out-Null
        } else {
            Write-Host "[OK] '$pgContainer' already running." -ForegroundColor Green
        }
        # Ensure it's attached to the network
        & $runtime network connect $networkName $pgContainer 2>$null | Out-Null
    } else {
        Write-Host "[CREATE] Starting PostgreSQL 16 container '$pgContainer'..." -ForegroundColor Cyan
        & $runtime run -d `
            --name $pgContainer `
            --network $networkName `
            -e "POSTGRES_PASSWORD=$Password" `
            -e "POSTGRES_DB=$Database" `
            -p "${PgPort}:5432" `
            docker.io/library/postgres:16 | Out-Null
    }

    $dbUrl = "postgresql+psycopg2://postgres:${Password}@${pgContainer}:5432/${Database}"
}

# Replace existing app container cleanly
$appExists = & $runtime ps -a --format "{{.Names}}" | Where-Object { $_ -eq $appContainer }
if ($appExists) {
    & $runtime rm -f $appContainer | Out-Null
}

$envFile = Join-Path $sqlAnalystDir ".env"
$dataDir = Join-Path $sqlAnalystDir "data"
$sampleDir = Join-Path $sqlAnalystDir "sample_data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null

$runArgs = @(
    "run", "-d",
    "--name", $appContainer,
    "--network", $networkName,
    "-p", "${AppPort}:8000"
)

if (Test-Path $envFile) {
    $runArgs += @("--env-file", $envFile)
}
if ($runtime -eq "docker") {
    $runArgs += @("--add-host", "host.docker.internal:host-gateway")
}

$runArgs += @(
    "-e", "DATABASE_URL=$dbUrl",
    "-e", "OLLAMA_BASE_URL=http://${hostAlias}:11434",
    "-e", "AUTO_SEED_DEMO=true",
    "-v", "${dataDir}:/app/data",
    "-v", "${sampleDir}:/app/sample_data",
    $imageName
)

Write-Host "[RUN] Starting '$appContainer' on http://localhost:$AppPort..." -ForegroundColor Cyan
& $runtime @runArgs | Out-Null

Write-Host ""
Write-Host "SQL Analyst is starting in $runtime!" -ForegroundColor Green
Write-Host "  UI URL      : http://localhost:$AppPort"
Write-Host "  Database    : $dbUrl"
Write-Host "  Check logs  : $runtime logs -f $appContainer"
Write-Host "  Stop stack  : powershell -ExecutionPolicy Bypass -File sql-analyst\scripts\run_container_app.ps1 -Down"
