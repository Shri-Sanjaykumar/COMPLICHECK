# CompliCheck Backend, API & Document Management (Role 5 — Shri Sanjaykumar)

> **Folder:** `C:\Users\Priya\Downloads\complicheck\main\sanjay`  
> **Phase 1 Status:** Secure FastAPI backend implemented, seeded with Khushi's 4-category/12-domain taxonomy and 113 Master Compliance Rules, verified with 8/8 automated security & workflow tests.

## Quick Start
```powershell
cd C:\Users\Priya\Downloads\complicheck\main\sanjay
python run.py
```
- **API Base URL:** `http://127.0.0.1:8000`
- **Swagger / OpenAPI Docs (for Jagadish):** `http://127.0.0.1:8000/docs`
- **Healthcheck:** `http://127.0.0.1:8000/health`

## Run Tests
```powershell
cd C:\Users\Priya\Downloads\complicheck\main\sanjay
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
python -m pytest -v
```

## Documentation & Team Handover
- [API Handover for Jagadish (Frontend)](docs/API_HANDOVER_FOR_JAGADISH.md)
- [Integration Contracts for Ved, Kathan & Ayush](docs/INTEGRATION_CONTRACTS_VED_KATHAN_AYUSH.md)
- [Security Controls & Setup Guide](docs/SECURITY_AND_SETUP.md)
