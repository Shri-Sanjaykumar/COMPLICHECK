<#
.SYNOPSIS
  Start CompliCheck PostgreSQL (pgvector) + Backend API via Docker Compose.
  Automatically provisions a secure local .env.docker on first run if absent.
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$envDocker = Join-Path $PSScriptRoot ".env.docker"
$envExample = Join-Path $PSScriptRoot ".env.docker.example"

if (-not (Test-Path $envDocker)) {
    Write-Host "[CompliCheck] Generating .env.docker with cryptographic random secrets..." -ForegroundColor Cyan
    $jwtSecret = python -c "import secrets; print(secrets.token_hex(32))"
    $pgPass = python -c "import secrets; print(secrets.token_hex(16))"
    $content = Get-Content $envExample -Raw
    $content = $content.Replace("change_this_postgres_password", $pgPass)
    $content = $content.Replace("generate_at_least_32_random_characters_before_running", $jwtSecret)
    Set-Content -Path $envDocker -Value $content -Encoding UTF8
}

docker compose --env-file $envDocker up -d --build
if ($LASTEXITCODE -ne 0) {
    throw "docker compose up failed with exit code $LASTEXITCODE"
}

$portLine = (Get-Content $envDocker | Where-Object { $_ -match "^BACKEND_HOST_PORT=" } | Select-Object -First 1)
$apiPort = if ($portLine) { ($portLine -split "=", 2)[1].Trim() } else { "8000" }
docker compose --env-file $envDocker ps
Write-Host "`nBackend API : http://127.0.0.1:$apiPort" -ForegroundColor Green
Write-Host "Swagger UI  : http://127.0.0.1:$apiPort/docs" -ForegroundColor Green
Write-Host "Healthcheck : http://127.0.0.1:$apiPort/health" -ForegroundColor Green
