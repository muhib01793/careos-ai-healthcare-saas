# Phase 1 architecture and decisions

## Boundary

```text
React + TypeScript browser (Vite :5173)
       │ JSON REST /api/v1, bearer access token
       ▼
FastAPI (:8000) → API routes → SQLAlchemy → PostgreSQL (:5432)
                                      ▲
                               Alembic migrations
```

The browser never connects directly to PostgreSQL. The API validates input and owns persistence. Settings come from environment variables. Local Docker Compose runs only PostgreSQL; backend and frontend run as normal Windows processes for a fast edit/reload loop.

## Initial data model

Phase 1 has a `users` table with UUID primary key, normalized unique email, Argon2 password hash, active flag, and UTC creation timestamp. It deliberately has no organization foreign key yet. Phase 2 must add organizations and memberships, then enforce tenant scoping in every repository/service and test cross-tenant denial before patient data is introduced.

## Authentication lifecycle

Registration validates and normalizes email, hashes the password with Argon2, and persists the user. Login verifies the hash and issues a signed, expiring access token. `/auth/me` validates the token and reloads the active user. The token is kept in browser session storage for this starter. Production must use a reviewed session/refresh-token design, CSRF protections where cookies are used, rate limiting, account recovery, and audit events.

## Decisions and limitations

- PostgreSQL is the configured runtime database; SQLite is not silently substituted.
- SQLAlchemy models and Alembic migrations are separate from Pydantic request/response schemas.
- API routes are versioned under `/api/v1`.
- No patient/clinical data, AI, or tenant authorization is implemented in Phase 1.
- Local Compose credentials are development-only. `.env` is ignored by Git.
