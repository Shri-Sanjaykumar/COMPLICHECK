"""CompliCheck Backend API & Orchestrator Entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import audit, auth, documents, knowledge_base, organizations, taxonomy
from app.config import settings
from app.database import init_db, session_scope
from app.integrations.seed_loader import seed_taxonomy_and_rules
from app.security.headers import SecurityHeadersMiddleware
from app.vectordb.embeddings import get_active_embedder_info


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with session_scope() as db:
        seed_taxonomy_and_rules(db)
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
    allow_headers=["Authorization", "Content-Type"],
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
    backend_tag = "pgvector" if settings.database_url.startswith("postgresql") else "sqlite"
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version,
        "orchestrator": "ComplianceOrchestrator",
        "database_backend": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
        "processor_adapter": "external_http" if settings.processor_service_url else "builtin_document_processor",
        "vector_db": f"{backend_tag}_{emb_model}_{emb_dim}d_bm25_rrf",
        "ai_adapter": "external_http" if settings.ai_service_url else "builtin_rule_grounded_engine",
        "rules_dataset_present": Path(settings.rules_xlsx_path).exists(),
    }
