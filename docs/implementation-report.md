# CareOS AI implementation audit and phase report

Updated: 2026-12-31 (appointment and portal authorization increment)

## Initial audit

Before implementation, this repository contained a React/Vite sign-in screen, FastAPI authentication routes, a users-only SQLAlchemy model and Alembic migration, and four auth tests. No tenant, patient, RPM, portal, billing, RAG, voice, or EHR workflow existed. All repository files were untracked and there was no commit history. The initial state is preserved in `docs/careos-preimplementation-20261231.zip` (ignored by Git).

## Ten-phase status

The detailed remaining-work audit and sequencing are maintained in [project-completion-audit.md](project-completion-audit.md).

| Phase | Implemented | Verification and remaining work |
| --- | --- | --- |
| 1. Foundation | React/TypeScript/Vite, FastAPI, SQLAlchemy, Alembic, auth, local Python 3.13 runtime, fresh `.venv`, liveness and DB readiness endpoints. Non-development configuration rejects the built-in and example JWT secrets. | Direct readiness request against PostgreSQL 18.6 returns 200; backend tests pass. Structured request logging, broader production configuration hardening and deployment setup remain. |
| 2. Authentication, multi-tenancy and RBAC | Registration creates an organization/admin membership; legacy accounts are backfilled. Explicit organization selection uses a validated membership header. Existing-account membership management, role changes/removal and admin/clinician write guards are implemented. CORS permits current PATCH/DELETE operations and the tenant header from configured frontend origins. | Tenant selection, viewer denial, member changes, last-admin safeguard and CORS preflight tests pass. Email invitations, MFA and session revocation remain absent. |
| 3. Patient management | Tenant-scoped synthetic create, search, detail and edit with per-organization external ID uniqueness. The directory UI searches by name/reference and lets admins/clinicians update status, including archive. | API and isolation tests pass; frontend TypeScript and production build pass. Consent, assignment, reactivation policy and full patient timeline remain. Metadata audit events are recorded for core actions. |
| 4. Remote patient monitoring | Simulated device records, observations, configurable per-kind thresholds, alert creation, acknowledgement and an open-alert work queue. Observation and threshold values reject NaN and infinities; request validation responses omit submitted input values. | SQLite workflow and invalid-number tests pass. No real device adapter, telemetry ingestion, unit catalog, notification or escalation. |
| 5. AI/ML predictive analytics | Deterministic logistic-regression baseline trained on generated operations-only data, with held-out metrics, authenticated tenant-aggregate workload forecast APIs, and an analytics dashboard form. Outputs are labeled synthetic and non-clinical. | No clinical model or patient-risk prediction exists. Training runs in-process and is not persisted; retraining/version lifecycle and richer evaluation remain. This is not clinical decision support. |
| 6. AI voice agents | Provider protocol with a simulated adapter, persisted workflow status transitions, and tenant-scoped synthetic conversation/status history. UI can inspect history and advance simulated states. | Tests verify no calls are placed and history is isolated. No telephony, speech, patient consent workflow, provider credentials, real-provider adapter, or human escalation. |
| 7. Clinical assistant + RAG | Bounded organization-scoped text ingestion, tenant-scoped BM25 retrieval with ranked database citations, source update/delete, extractive default drafts, and an opt-in OpenAI-compatible provider adapter. Drafts are audited and pending clinician review. | Mocked provider transport and failure sanitization are tested. No provider credentials are configured or real connection verified. No embeddings, file-processing pipeline, clinical validation, or autonomous clinical recommendations. Synthetic content only. |
| 8. Care management + patient portal | Active portal links scope authenticated accounts to one patient; access can be revoked and reactivated for the same linked account. Added appointment requests, staff scheduling, status transitions, portal viewing/cancellation, audit events, and UI. | PostgreSQL revision `0008_appointments` is applied; the new table, two lookup indexes, three foreign keys, two check constraints, and zero rows were verified. SQLite tests cover lifecycle, invalid times, RBAC, cross-tenant access, and portal revocation. Onboarding/identity proofing, messaging, caregiver access, and consent workflow remain. |
| 9. Billing + EHR integration | Audited simulated invoice draft/issue/void lifecycle with tenant checks and role-gated UI. Added a simulated FHIR R4-shaped Patient/Observation export preview and admin-only Patient import-validation preview. | Tests verify export is tenant-scoped and import is validation-only; no records are imported and no external EHR is contacted. No immutable accounting ledger, payment processing, claims, real FHIR transport, terminology mapping, or reconciliation. |
| 10. Production readiness | Secret/build/backup ignore rules, recovery notes, metadata audit events, explicit simulation boundaries, and GitHub Actions checks for backend tests/dependencies, offline PostgreSQL migration SQL, and frontend type-check/build. | Not production ready: no security/privacy review, audit retention/export controls, observability, deployment, backup drills, compliance evidence, provider credentials or clinical validation. Hosted CI has not yet been observed for the newly added workflow. |

## Verification

- `frontend/npm.cmd run build`: passed (TypeScript and Vite production build).
- `.venv/Scripts/python.exe -m pip check`: no broken requirements.
- `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`: 42 passed after clinical-assistant provider coverage was added (one upstream Starlette/httpx deprecation warning).
- `.venv/Scripts/alembic.exe upgrade head --sql`: PostgreSQL SQL generation passed through `0005_membership_unique`.
- PostgreSQL Windows services `postgresql-x64-14` and `postgresql-x64-18` are both running. Their configs specify ports 5433 and 5432 respectively; PostgreSQL 18 owns the app's port 5432.
- The local `.env` now supplies the working database URL and remains ignored by Git; its credential is not recorded here.
- Pre-migration read-only inspection confirmed PostgreSQL 18.6, database/user `careos`, no application tables, and no `alembic_version` table.
- `.venv/Scripts/alembic.exe upgrade head` completed migrations `0001_users` through `0005_membership_unique` on the dedicated empty CareOS database.
- Post-migration read-only inspection confirmed revision `0005_membership_unique`, all 16 expected tables, all 16 primary keys, all 9 expected unique constraints, all 21 named migration indexes, and all 22 foreign keys. No unexpected user-schema tables were found.
- A later read-only row-count check confirmed all 15 application tables are empty; no data was changed.
- The application SQLAlchemy engine successfully queried `current_database()`, `current_user`, and PostgreSQL version after migration.
- `GET /health/ready` against the configured PostgreSQL database returned `200 {"status":"ready","database":"connected"}`.
- Backend tests after readiness and CORS changes: 17 passed (SQLite-isolated tests; healthy/unavailable readiness and tenant-header PATCH/DELETE preflights covered).
- Patient directory search and role-gated status update UI: frontend TypeScript check and Vite production build passed.
- Configuration tests verify production rejects built-in/example secrets while development defaults remain available; these remain part of the 24 passing backend tests.
- RPM tests reject NaN/infinite measurements and thresholds; validation responses omit the submitted values, included in the 24 passing backend tests.
- Synthetic workload logistic regression evaluates on 400 held-out generated records (accuracy 0.8400, precision 0.8753, recall 0.9433, Brier score 0.1090). Forecast APIs verify input validation, current-organization aggregates and the non-clinical contract; included in 28 passing backend tests.
- Frontend TypeScript check and production build passed with the workload model report and forecast control integrated into AI analytics.
- Voice workflow provider dispatch and status/history APIs are explicitly simulated; tests cover no-call behavior, legal status transitions, terminal state, and cross-tenant denial.
- Additive migration `0006_voice_events` applied to PostgreSQL `careos`; revision is `0006_voice_events`, the expected index and two foreign keys exist, and the new table has zero rows.
- Frontend TypeScript check and production build passed with synthetic voice status/history controls.
- Care-plan/task routes, linked-patient portal reads, and role/tenant checks pass in SQLite tests; frontend TypeScript check and production build passed with care-management workflows.
- Migration `0007_care_plans_tasks` was applied after confirming PostgreSQL `careos` at `0006_voice_events` with no pre-existing care tables. Revision `0007_care_plans_tasks` is verified; expected columns/indexes/foreign keys exist and both new tables have zero rows.
- Post-migration `GET /health/ready`: HTTP 200, `{"status":"ready","database":"connected"}`. Backend suite: 30 passed; frontend TypeScript and production build passed.
- Simulated invoice draft/issue/void routes verify admin-only mutations, tenant isolation, balance totals, and that payment processing remains disabled; frontend TypeScript/build passed. Backend suite now has 31 passing tests.
- Simulated FHIR preview tests verify tenant-scoped Patient/Observation export, bounded Patient import validation, no persistence, no external synchronization, and cross-tenant denial. Backend suite now has 32 passing tests; `frontend/npm.cmd run build` passed TypeScript and Vite production build.
- Current EHR preview increment requires no database migration; PostgreSQL remains at verified revision `0007_care_plans_tasks`.
- Added `.github/workflows/ci.yml`. Its backend dependency check, 32-test suite, PostgreSQL offline migration SQL generation through `0007_care_plans_tasks`, and frontend TypeScript/Vite build all passed in the local environment. The GitHub-hosted workflow result is pending push-triggered execution.
- Added an API isolation matrix for patient reads/writes and RPM creation, knowledge listing/mutation/retrieval, care-plan/task listing and mutation, invoice listing/mutation, and linked-patient portal access despite a forged organization header. The full suite now has 33 passing tests.
- Added and applied `0008_appointments` after confirming PostgreSQL target `localhost:5432/careos`, user `careos`, current revision `0007_care_plans_tasks`, and no pre-existing appointments table. Verified revision `0008_appointments`, appointment table, both indexes, three foreign keys, two check constraints, and zero appointment rows. No existing rows or tables were dropped or reset.
- Appointment API/UI checks cover future timezone-aware input, duration bounds, staff scheduling, portal requests, staff transitions, linked-patient cancellation, cross-tenant denial, role denial, and audit writes. Portal access revoke/reactivate is tenant-scoped and tested. Full backend suite: 35 passed; frontend production build and dependency check passed; readiness endpoint returned HTTP 200.
- Clinical assistant provider selection defaults to local extractive mode; an optional OpenAI-compatible adapter uses tenant-retrieved source excerpts only. Mocked transport tests verify request scoping and review prompt, provider failures return sanitized 503 responses, and no-source requests produce no external request. No real provider call or credentials were used. Full backend suite: 42 passed; frontend production build and dependency check passed.
- `alembic check` remains blocked only by pre-existing model/schema differences on uniqueness for `users.email` and `organizations.slug` (plus the related `ix_users_email` uniqueness mismatch). The check is read-only and did not change schema; the new appointment table was not listed as drift.
- Clinical assistant retrieval uses tenant-scoped BM25 ranking; citations come from database retrieval, and draft output is always clinician-review-only. The OpenAI-compatible adapter is optional and unverified; no provider is configured in this environment.
- The previous unusable `.venv` was preserved as ignored `.venv.broken-20261231`; Python 3.13.13 and the working `.venv` are local and ignored.
- No database migration was needed for the in-process synthetic workload model. The voice history feature required and applied the additive migration `0006_voice_events`.
- GitHub `main` was verified at `76f69115d0a05c749cd2c632bd207cdc58e1ed00` before this workload-model increment.

## Service boundaries

All generated patient and device examples must be synthetic. Device, voice, RAG model, billing and EHR external providers are not connected. Threshold alerts are operational rules, not diagnoses. Knowledge retrieval returns source excerpts and requires clinician review. Ledger and mapping records do not cause external financial or clinical actions. Do not use this system for real patient care until database migrations, security, privacy, vendor integrations and clinical validation are completed.
