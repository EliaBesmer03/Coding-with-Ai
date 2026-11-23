# P6 eval: deployment (2026-11-23)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x2

Inputs are the stored, approved P1-P5 showcase artefacts; no upstream agent runs. Verification runs in the real Docker sandbox (no internet, no published ports).

| Case | Stage | Phase | Run | Answered | Targets | Probes | Deviations | Mismatches | Image MB | Calls | Tokens (in + out) | Seconds |
|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|
| library-web | complete | in_review | passed | no | 2 | 7 | 0 | 0 | 267 | 2 | 14,198 + 23,371 | 101.3 |

## Details

### library-web

- targets:
  - compose node:ApplicationContainer
  - client node:Browser
- files:
  - deploy/.env.example
  - deploy/Dockerfile
  - deploy/Dockerfile.dockerignore
  - deploy/README.md
  - deploy/aise-deploy-plan.json
  - deploy/aise-deploy-report.json
  - deploy/docker-compose.yml
- probes (planned):
  - PRB-1 GET / → [200, 204, 301, 302, 303, 307, 308] (node:ApplicationContainer)
  - PRB-2 GET /login → [200] (REQ-1, D-18, component:WebUi)
  - PRB-3 GET /catalogue → [200, 302, 303, 401, 403] (REQ-2, D-19, component:WebUi)
  - PRB-4 GET /members/register → [200, 302, 303, 401, 403] (REQ-3, D-19, D-18)
  - PRB-5 GET /books/register → [200, 302, 303, 401, 403] (REQ-2, D-19, D-18)
  - PRB-6 GET /loans/own → [200, 302, 303, 401, 403] (REQ-6, D-19, D-21)
  - PRB-7 GET /loans/overdue → [200, 302, 303, 401, 403] (REQ-7, D-19, D-21)
- probe results:
  - PRB-1/initial: passed (302)
  - PRB-2/initial: passed (200)
  - PRB-3/initial: passed (200)
  - PRB-4/initial: passed (200)
  - PRB-5/initial: passed (200)
  - PRB-6/initial: passed (200)
  - PRB-7/initial: passed (200)
  - PRB-1/after_restart: passed (302)
  - PRB-2/after_restart: passed (200)
  - PRB-3/after_restart: passed (200)
  - PRB-4/after_restart: passed (200)
  - PRB-5/after_restart: passed (200)
  - PRB-6/after_restart: passed (200)
  - PRB-7/after_restart: passed (200)
- stages:
  - validate:passed
  - image_build:passed
  - compose_config:passed
  - start:passed
  - readiness:passed
  - probe:passed
  - restart:passed
  - readiness:passed
  - probe:passed
  - teardown:passed
- deviations: none
- matrix mismatches: none
- findings:
  - warning review-missing-migration-step: The deployment starts Gunicorn directly with no Alembic migration/initialization step. On a fresh `database-data` volume the SQLite file has no tables (including Flask-Session tables), so the README's
  - warning review-healthcheck-not-requirement-backed: The healthcheck only GETs `/` and treats any status <500 as healthy. It does not verify database connectivity or NFR-1 persistence and would pass on 404/401. Use a requirement-backed endpoint (e.g. `/
  - warning review-persistence-probe-missing: No probe verifies NFR-1's acceptance that books, members and loans survive a restart. The `repeat_after_restart` probes only re-fetch pages; they do not read persisted data. Add a probe that logs in a
  - warning review-probes-not-requirement-backed: These probes only GET pages and accept redirects/401/403; they do not exercise the acceptance criteria for login, registration, lending, return, own loans or overdue loans. Add requirement-backed prob
  - warning review-probe-coverage-gap: The plan has no probes for `/loans/lend` or `/loans/return`, so REQ-4 (lend) and REQ-5 (return) are not exercised. Add GET probes for those routes.
  - warning review-session-cookie-samesite-not-configured: D-19 requires Secure, HttpOnly, SameSite cookies. The deployment only sets `SESSION_COOKIE_SECURE` (default 1); `SESSION_COOKIE_SAMESITE` is not configured. This is better resolved in application code
  - warning review-cache-control-no-store-not-configured: D-20 requires `Cache-Control: no-store` on credential-bearing and authenticated responses. The deployment does not enforce it; this should be handled in application code (e.g. an `after_request` handl
- diagnoses: none
- open questions: none
