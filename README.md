# CareOS AI

CareOS AI is a development healthcare operations platform built with React, TypeScript, FastAPI, SQLAlchemy, Alembic, and PostgreSQL. Use synthetic data only. This repository is not validated for clinical use and makes no compliance claim.

## Implemented foundation

- Email/password registration and login with Argon2 password hashing and expiring bearer tokens.
- Organization and membership creation for new users; pre-existing users receive a personal workspace during migration.
- Role-gated writes and organization-scoped patient and RPM observation queries.
- Synthetic patient directory and synthetic remote monitoring observation records.
- Operational patient/observation counts, with no predictive clinical model.
- Integration configuration records that clearly remain simulated.
- Explicit unavailable/simulated status APIs for voice, clinical knowledge, patient portal, and billing.
- React sign-in and authenticated workspace with patient directory and capability status.

External device, EHR, voice, knowledge, and payment providers are not connected. The clinical assistant does not provide clinical answers. RPM observations are manually submitted synthetic records; there is no device enrollment, alerting, or care-team escalation workflow. Patient portal identity separation, billing transactions, RAG ingestion/retrieval, voice sessions, production audit trails, and validated analytics remain unimplemented.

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

The backend tests use an in-memory SQLite database and cover authentication, tenant separation, patient creation, and simulated RPM observations. The production migration targets PostgreSQL. Do not use real patient information or credentials.

## Phase review

The initial audit and current implementation status are in [docs/implementation-report.md](docs/implementation-report.md). A pre-implementation source snapshot is in `docs/careos-preimplementation-20261231.zip`.
