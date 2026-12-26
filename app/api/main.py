"""CompliCheck Backend API & Orchestrator Entrypoint."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import audit, auth, documents, knowledge_base, organizations, taxonomy
from app.config import settings
from app.database import check_database_health, init_db, session_scope
from app.integrations.seed_loader import seed_taxonomy_and_rules
from app.security.headers import SecurityHeadersMiddleware
from app.vectordb.embeddings import get_active_embedder_info

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("complicheck.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_production_security()
    init_db()
    with session_scope() as db:
        seed_taxonomy_and_rules(db)
    logger.info(
        "CompliCheck backend started (env=%s, db=%s)",
        settings.env,
        "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
    )
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Secure Backend, API & Document Management Service for CompliCheck. "
        "Supports Organization Registration, 5-Level Category/Domain/Document Taxonomy, "
        "Structured & Generic Uploads, AI Classification Confirmation, and Paragraph-Level Evaluation."
    ),
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Content-Disposition"],
)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
    req_id = getattr(request.state, "request_id", None) or response.headers.get("X-Request-ID", "-")
    logger.info(
        "request_id=%s method=%s path=%s status=%s duration_ms=%.2f",
        req_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", None) or f"REQ-{uuid.uuid4().hex[:12].upper()}"
    logger.exception("Unhandled error on request_id=%s path=%s", req_id, request.url.path)
    detail = "Internal server error"
    if settings.env.strip().lower() != "production":
        detail = f"Internal server error: {type(exc).__name__}"
    return JSONResponse(
        status_code=500,
        content={"detail": detail, "request_id": req_id},
        headers={"X-Request-ID": req_id},
    )


app.include_router(auth.router)
app.include_router(organizations.router)
app.include_router(taxonomy.router)
app.include_router(documents.router)
app.include_router(knowledge_base.router)
app.include_router(audit.router)


@app.get("/health", tags=["Health"])
def healthcheck():
    emb_model, emb_dim = get_active_embedder_info()
    db_ok, pgvector_ok, db_error = check_database_health()
    is_pg = settings.database_url.startswith("postgresql")
    backend_tag = "pgvector" if (is_pg and pgvector_ok) else ("postgres" if is_pg else "sqlite")
    if settings.ai_service_url:
        ai_mode = "external_http"
    elif settings.resolved_openai_api_key:
        ai_mode = f"openai_chatgpt:{settings.openai_model}"
    elif settings.resolved_gemini_api_key:
        ai_mode = f"gemini:{settings.gemini_model}"
    else:
        ai_mode = "builtin_rule_grounded_engine"
    payload = {
        "status": "healthy" if db_ok else "degraded",
        "environment": settings.env,
        "service": settings.app_name,
        "version": settings.app_version,
        "orchestrator": "ComplianceOrchestrator",
        "database_backend": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
        "database_connected": db_ok,
        "pgvector_enabled": pgvector_ok,
        "processor_adapter": "external_http" if settings.processor_service_url else "builtin_document_processor",
        "vector_db": f"{backend_tag}_{emb_model}_{emb_dim}d_bm25_rrf",
        "ai_adapter": ai_mode,
        "rules_dataset_present": Path(settings.rules_xlsx_path).exists(),
    }
    if not db_ok:
        payload["database_error"] = db_error
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.get("/ready", tags=["Health"])
def readiness_probe():
    db_ok, _, _ = check_database_health()
    if not db_ok:
        return JSONResponse(status_code=503, content={"ready": False})
    return {"ready": True}
