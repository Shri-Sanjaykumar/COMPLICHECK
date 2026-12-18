$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "=== Starting CompliCheck Backend API (Role 5 - Sanjay) ===" -ForegroundColor Cyan
python run.py
