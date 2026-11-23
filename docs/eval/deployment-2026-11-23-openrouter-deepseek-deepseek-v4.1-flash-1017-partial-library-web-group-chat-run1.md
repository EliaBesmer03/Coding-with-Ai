# P6 eval: deployment (2026-11-23)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x5

Inputs are the stored, approved P1-P5 showcase artefacts; no upstream agent runs. Verification runs in the real Docker sandbox (no internet, no published ports).

| Case | Stage | Phase | Run | Answered | Targets | Probes | Deviations | Mismatches | Image MB | Calls | Tokens (in + out) | Seconds |
|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|
| library-web | complete | needs_input | failed | no | 2 | 7 | 0 | 0 | 267 | 3 | 19,529 + 25,252 | 99.5 |
| group-chat | complete | in_review | passed | yes | 3 | 2 | 1 | 0 | 230 | 2 | 13,270 + 4,540 | 32.7 |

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
  - PRB-2 GET /login → [200] (REQ-1)
  - PRB-3 GET /books/register → [302, 303] (REQ-2, D-19)
  - PRB-4 GET /members/register → [302, 303] (REQ-3, D-19)
  - PRB-5 GET /loans/lend → [302, 303] (REQ-4, D-19)
  - PRB-6 GET /loans/own → [302, 303] (REQ-6, D-19)
  - PRB-7 GET /loans/overdue → [302, 303] (REQ-7, D-19)
- probe results:
  - PRB-1/initial: passed (302)
  - PRB-2/initial: passed (200)
  - PRB-3/initial: failed (200)
  - PRB-4/initial: failed (200)
  - PRB-5/initial: failed (200)
  - PRB-6/initial: failed (200)
  - PRB-7/initial: failed (200)
- stages:
  - validate:passed
  - image_build:passed
  - compose_config:passed
  - start:passed
  - readiness:passed
  - probe:failed
  - teardown:passed
- deviations: none
- matrix mismatches: none
- findings:
  - warning review-missing-schema-migration: D-16 requires schema migrations, but the deployment starts Gunicorn directly and neither the Dockerfile, compose file, nor README runs `alembic upgrade head` or another initialization step. On a fresh
  - warning review-missing-initial-librarian: The README tells a developer to run the stack and open `/`, but a fresh deployment has no documented librarian seed or initial librarian credentials. Only member registration is described, so libraria
  - warning review-persistence-not-verified: The healthcheck and probes only call `/` or `/login`; neither reads or writes SQLite. The Docker healthcheck accepts any HTTP status below 500, so a missing/unwritable `/data` volume or a failed migra
  - warning review-probe-only-checks-redirect: PRB-3 through PRB-7 only assert 302/303 for unauthenticated requests, which proves the login redirect rather than the acceptance criteria. They do not exercise login, book registration/catalogue rende
  - warning review-missing-return-probe: No probe targets `/loans/return` even though REQ-5 requires recording a return. The return flow, including making the book available again, is not smoke-tested.
  - warning review-timezone-not-configured: D-21 requires one library timezone, but the deployment sets no `TZ`/timezone and the README does not name the configured timezone. In a fresh container the default is UTC, so due dates can differ from
  - warning review-tls-cert-host-mismatch: The README creates a certificate with `CN=localhost` but tells the developer to open `https://127.0.0.1:8000/`. Current browsers will reject that name mismatch (and modern browsers require a SAN, not 
- diagnoses:
  - DG-C3AFFE7B-1 (code): The deployment itself built and started correctly: image_build, compose_config, start and readiness all passed (readiness: "/ answered 302"), and PRB-1 (302 to /login) and PRB-2 (200 login page) both passed. The five failing probes (PRB-3 through PRB-7) are exactly the routes that require an authent
- open questions:
  - The deployment itself built and started correctly: image_build, compose_config, start and readiness all passed (readiness: "/ answered 302"), and PRB-1 (302 to /login) and PRB-2 (200 login page) both passed. The five failing probes (PRB-3 through PRB-7) are exactly the routes that require an authenticated session (/books/register, /members/register, /loans/lend, /loans/own, /loans/overdue). Each of them returned HTTP 200 with an HTML document titled "Error" instead of the expected 302/303 redirect to /login. The probe expectations are sourced from REQ-2..REQ-7 and decision D-19, so redirecting unauthenticated requests is the designed behaviour; the deployment plan and container configuration (HTTPS on 8000, TLS secrets, /data volume) are consistent with the runtime contract and were exercised successfully by the two passing probes. The evidence therefore points at the generated application: the auth-guarded routes raise/handle an error and render an error page with status 200 rather than issuing a login redirect. The truncated output_tail prevents seeing the exact exception, but the pattern (only login-required routes affected, consistently 200 instead of 302/303) is not explained by network, Docker or plan problems. → Send DG-C3AFFE7B-1 to the code phase.

### group-chat

- targets:
  - compose node:ApplicationContainer
  - client node:Browser
  - external node:TranslationApiEndpoint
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
  - PRB-2 GET /api/groups → [401, 403, 302, 303] (D-16, node:ApplicationContainer)
- probe results:
  - PRB-1/initial: passed (200)
  - PRB-2/initial: passed (401)
  - PRB-1/after_restart: passed (200)
  - PRB-2/after_restart: passed (401)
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
- deviations:
  - tls-not-provided (node:ApplicationContainer): “Accept plain HTTP for the local deployment: TLS is out of scope for the demo.”
- matrix mismatches: none
- findings:
  - warning review-secure-cookie-requirement-not-reflected: D-16 mandates a signed Secure, HttpOnly, SameSite session cookie, but the only switch for it, GROUP_CHAT_SECURE_COOKIES (default "0" in src/group_chat/app.py), appears neither in deploy/.env.example, 
  - warning review-advertised-config-ignored-by-compose: GROUP_CHAT_DATABASE is presented as a configurable value in .env.example and in the README configuration table, but docker-compose.yml hardcodes "GROUP_CHAT_DATABASE": "/data/group_chat.sqlite3" and n
  - warning review-probe-only-shows-server-answers: The Dockerfile/compose healthcheck only issues GET / (the static UI page), so it verifies liveness but not the storage-backed behaviour of D-14/D-15: an unmounted, read-only or unwritable /data volume
  - warning review-readme-incomplete-configuration-guidance: The README tells the developer to 'fill in the values' but gives no guidance for TRANSLATION_API_URL, which compose requires via ${TRANSLATION_API_URL:?}; the only hint is the code default https://api
  - warning review-readme-backup-instructions-incomplete: The Data section says to back up by 'copying the volume's files while the application is stopped' without saying where the named volume lives or how to reach it (docker volume inspect / a helper conta
  - warning review-availability-handling-undocumented: Availability is carried entirely by `restart: unless-stopped` plus the healthcheck, and Docker does not restart containers that are merely unhealthy; because SSE subscriptions live only in the single 
  - warning external-not-exercised: node:TranslationApiEndpoint is not contacted during verification (no internet access); its integration is configured but untested here.
- diagnoses: none
- open questions: none
