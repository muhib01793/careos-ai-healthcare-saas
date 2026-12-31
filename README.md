# CareOS AI

CareOS AI is a development healthcare operations platform built with React, TypeScript, FastAPI, SQLAlchemy, Alembic, and PostgreSQL. Use synthetic data only. This repository is not validated for clinical use and makes no compliance claim.

## Implemented foundation

- Email/password registration and login with Argon2 password hashing and expiring bearer tokens.
- Organization and membership creation for new users; pre-existing users receive a personal workspace during migration.
- Explicit workspace selection, existing-account membership management and role-gated organization-scoped queries.
- Synthetic patient directory and synthetic remote monitoring observation records.
- Simulated device enrollment, configurable threshold rules, generated RPM alerts, and clinician acknowledgement.
- Tenant-scoped metadata audit events for patient, RPM, portal, workflow, knowledge, billing and mapping actions.
- A rule-based monitoring review queue based on open alerts; it is not a predictive model or diagnosis.
- Experimental synthetic RPM review-priority model trained and evaluated only on generated labels; it is not a patient-risk estimate, diagnosis, or clinical decision-support feature.
- Tenant-scoped BM25 retrieval over organization-managed sources with database-sourced citations. Draft generation defaults to a local extractive provider; an OpenAI-compatible provider can be explicitly configured. Every output is an unverified draft for clinician review and is not clinical guidance.
- Queued voice workflow requests that never place calls without a provider.
- Patient identity links that limit portal reads to one linked patient record.
- Simulated billing ledger entries and tenant-scoped EHR resource mappings.
- React sign-in and authenticated workspace with patient directory, module navigation, and simulated workflow controls.

External device, EHR, voice, and payment providers are not connected. The LLM provider is disabled by default. Analytics are operational counts and threshold alerts, not clinical predictions. RPM observations are manually submitted synthetic records. Voice requests are queued without calls; billing entries never charge; EHR mappings never synchronize. Patient portal access uses an existing authenticated CareOS account linked by an organization administrator or clinician. Email invitations, real device/voice/payment/EHR connections, verified LLM connectivity, clinical validation and production safeguards remain incomplete.

To opt into an OpenAI-compatible language-model adapter for synthetic source excerpts, set `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` in the ignored local `.env`. The URL must use HTTPS except for localhost in development/test. Never place a real patient record in the project or send it to a provider. Model output is always an unverified clinician-review draft; only source citations returned by tenant-scoped retrieval are included.

## Requirements and local setup (PowerShell)

Use Python 3.11+, Node.js 20.19+ or 22.12+, and Docker Compose v2 (or a local PostgreSQL 16 instance).

```powershell
Copy-Item .env.example .env
# Set SECRET_KEY in .env to a random value of at least 32 characters.
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
docker compose up -d db
alembic upgrade head
uvicorn app.main:app --app-dir backend --reload
```

In a second terminal:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:5173`. The API is at `http://localhost:8000`; API docs are at `/docs`.

## Verification

```powershell
python -m pytest
cd frontend
npm.cmd run build
```

The backend tests use an in-memory SQLite database and cover authentication, tenant separation, patient creation, RBAC, threshold alerts, retrieval citations, portal links, and simulated voice, billing and EHR workflows. PostgreSQL migration SQL generation is checked separately. Do not use real patient information or credentials.

## Phase review

The initial audit and current implementation status are in [docs/implementation-report.md](docs/implementation-report.md). A pre-implementation source snapshot is in `docs/careos-preimplementation-20261231.zip`.
