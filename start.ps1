$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "=== Starting CompliCheck Backend API & Orchestrator ===" -ForegroundColor Cyan
python run.py
