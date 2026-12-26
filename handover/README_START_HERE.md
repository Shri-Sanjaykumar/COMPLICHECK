# CompliCheck Frontend Integration Kit (Docker PostgreSQL & Local SQLite)

This bundle contains everything needed to run the CompliCheck Backend cleanly and integrate your **React + Vite + Tailwind CSS** frontend against a real live backend URL (`http://127.0.0.1:8000` default, or `http://127.0.0.1:8010` when connecting to the Docker stack running alongside other host containers).

---

## Step 1 — Start the Backend (Choose Either Option)

### Option A — Production Docker + PostgreSQL (`pgvector`) + Live Tesseract OCR (Recommended)
```powershell
git clone https://github.com/Shri-Sanjaykumar/COMPLICHECK.git
cd COMPLICHECK
.\start_docker.ps1
```
- Automatically creates `.env.docker` with secure random secrets, starts `pgvector/pgvector:pg16`, runs Alembic migrations (`0001`–`0003`), seeds all 19 tables + `pgvector` embeddings, and enables live OCR for scanned PDFs.
- Prints your active Swagger & Base URL (default `http://127.0.0.1:8000`, or set `BACKEND_HOST_PORT=8010` in `.env.docker` if port `8000` is busy).

### Option B — Standalone Local Python Server (SQLite)
```bash
git clone https://github.com/Shri-Sanjaykumar/COMPLICHECK.git
cd COMPLICHECK
pip install -r requirements.txt
python run.py
```

Verify the running backend in your browser:
- **Healthcheck (DB + Vector DB + AI status):** `<BASE_URL>/health`
- **Readiness Probe:** `<BASE_URL>/ready`
- **Swagger UI:** `<BASE_URL>/docs`
- **ReDoc UI:** `<BASE_URL>/redoc`

> Note: Startup automatically initializes all **19 database tables**, seeds all 4 industry categories, 12 compliance domains, 36 regulatory sources, and 113 compliance rules from `data/Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx`, and builds the hybrid vector + BM25 index.

---

## Step 2 — Connect Your React + Vite App

1. Copy `frontend.env` into your React project root as `.env` (or `.env.local`):
   ```env
   VITE_API_BASE_URL=http://127.0.0.1:8000
   ```
   *(If connecting to the Docker backend running on port `8010`, set `VITE_API_BASE_URL=http://127.0.0.1:8010`. Ensure your Vite dev server runs on `http://localhost:5173` or `http://127.0.0.1:5173`, both allowed by backend CORS.)*
2. Drop `complicheckClient.ts` into `src/api/complicheckClient.ts` in your React project and import its typed methods (`registerUser`, `loginUser`, `registerOrganization`, `getDocumentHierarchy`, `uploadDocument`, `orchestrateDocument`, `getDocumentStatus`, `getDocumentEvaluation`, `traceEvaluationFinding`, `searchRulesVector`, etc. — covering all **40** backend endpoints).
3. Import `CompliCheck_Backend_Postman_Collection.json` into Postman / Thunder Client to inspect live payloads before wiring UI components.

---

## Bundle Contents
1. `README_START_HERE.md` — Setup, Docker/SQLite modes & verification checklist
2. `frontend.env` — Ready-to-use Vite environment variable (`VITE_API_BASE_URL`)
3. `complicheckClient.ts` — Ready-to-drop typed Fetch client covering 40/40 REST endpoints
4. `API_HANDOVER_GUIDE.md` — Endpoint-by-endpoint guide with sample request/response JSON
5. `openapi.json` — OpenAPI 3.1 schema (40 endpoints)
6. `CompliCheck_Backend_Postman_Collection.json` — Postman v2.1 collection
7. `CompliCheck_Backend_Architecture.pdf` — System architecture & 19-table database reference
