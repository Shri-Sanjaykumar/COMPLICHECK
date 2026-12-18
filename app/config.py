"""Application configuration with secure defaults."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COMPLICHECK_",
        env_file=str(BASE_DIR / ".env"),
        extra="ignore",
    )

    env: str = "development"
    app_name: str = "CompliCheck Backend API (Document & Compliance Management)"
    app_version: str = "1.0.0-phase1"
    host: str = "127.0.0.1"
    port: int = 8000

    jwt_secret: str = "dev-only-change-before-production-complicheck-secret-key-2026"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    database_url: str = f"sqlite:///{(BASE_DIR / 'complicheck_main.db').as_posix()}"
    storage_dir: str = str(BASE_DIR / "storage" / "documents")
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:3000,http://localhost:3000"
    max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB

    rules_xlsx_path: str = str(
        BASE_DIR / "data" / "Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx"
    )
    processor_service_url: str = ""
    ai_service_url: str = ""

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        os.makedirs(self.storage_dir, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
