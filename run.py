"""One-command startup for CompliCheck Backend API (Role 5 - Shri Sanjaykumar)."""

from __future__ import annotations

import uvicorn

from app.config import settings

if __name__ == "__main__":
    print(f"Starting {settings.app_name} ({settings.app_version})")
    print(f"API Base URL : http://{settings.host}:{settings.port}")
    print(f"Swagger Docs : http://{settings.host}:{settings.port}/docs")
    print(f"Healthcheck  : http://{settings.host}:{settings.port}/health")
    uvicorn.run("app.api.main:app", host=settings.host, port=settings.port, reload=False)
