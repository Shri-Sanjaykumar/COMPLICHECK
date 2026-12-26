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
    log_level: str = "INFO"
    trusted_proxy_headers: bool = True

    jwt_secret: str = "dev-only-change-before-production-complicheck-secret-key-2026"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    database_url: str = f"sqlite:///{(BASE_DIR / 'complicheck_main.db').as_posix()}"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800
    storage_dir: str = str(BASE_DIR / "storage" / "documents")
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:3000,http://localhost:3000"
    max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB

    rules_xlsx_path: str = str(
        BASE_DIR / "data" / "Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx"
    )
    processor_service_url: str = ""
    ai_service_url: str = ""

    # Optional Live OpenAI / ChatGPT, Gemini & Neural Embedding configuration (never hardcoded)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    embedder_mode: str = "auto"  # auto | openai | hybrid | sentence_transformer

    @property
    def resolved_openai_api_key(self) -> str:
        return (self.openai_api_key or os.environ.get("OPENAI_API_KEY", "")).strip()

    @property
    def resolved_gemini_api_key(self) -> str:
        return (self.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()

    @property
    def resolved_embedder_mode(self) -> str:
        raw = (os.environ.get("COMPLICHECK_EMBEDDER_MODE") or self.embedder_mode or "auto").strip().lower()
        if raw == "auto":
            return "openai" if self.resolved_openai_api_key else "hybrid"
        return raw

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_production_security(self) -> None:
        """Fail fast in production when JWT secret is missing, short, or uses a placeholder."""
        if self.env.strip().lower() != "production":
            return
        secret = (self.jwt_secret or "").strip()
        bad_markers = ("dev-only", "replace-with", "changeme", "change-me", "secret-key-2026")
        if len(secret) < 32 or any(marker in secret.lower() for marker in bad_markers):
            raise RuntimeError(
                "Refusing to start in production with an insecure COMPLICHECK_JWT_SECRET. "
                "Provide a unique random secret of at least 32 characters."
            )

    def ensure_dirs(self) -> None:
        os.makedirs(self.storage_dir, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
