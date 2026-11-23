# P6 eval: deployment (2026-11-23)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x6

Inputs are the stored, approved P1-P5 showcase artefacts; no upstream agent runs. Verification runs in the real Docker sandbox (no internet, no published ports).

| Case | Stage | Phase | Run | Answered | Targets | Probes | Deviations | Mismatches | Image MB | Calls | Tokens (in + out) | Seconds |
|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|
| todo-cli | complete | in_review | passed | no | 1 | 7 | 0 | 0 | - | 2 | 8,266 + 8,209 | 54.5 |
| library-web | complete | in_review | passed | no | 2 | 6 | 0 | 0 | 267 | 2 | 13,915 + 5,319 | 41.3 |
| group-chat | complete | in_review | passed | yes | 3 | 3 | 1 | 0 | 230 | 2 | 13,635 + 11,268 | 68.1 |

## Details

### todo-cli

- targets:
  - host node:TodoRuntime
- files:
  - deploy/README.md
  - deploy/aise-deploy-plan.json
  - deploy/aise-deploy-report.json
  - deploy/config.env.example
  - deploy/install.sh
  - deploy/run.sh
- probes (planned):
  - PRB-1 run.sh --help → exit 0 (node:TodoRuntime)
  - PRB-2 run.sh add Buy milk → exit 0 (REQ-1, D-8)
  - PRB-3 run.sh add Walk dog → exit 0 (REQ-1, D-9)
  - PRB-4 run.sh list → exit 0, prints 'Buy milk' (REQ-2, NFR-1)
  - PRB-5 run.sh done 1 → exit 0 (REQ-3, D-9)
  - PRB-6 run.sh delete 2 → exit 0 (REQ-4, D-9)
  - PRB-7 run.sh list → exit 0, prints 'No open tasks' (REQ-2, REQ-3, REQ-4, NFR-1)
- probe results:
  - PRB-1/initial: passed (0)
  - PRB-2/initial: passed (0)
  - PRB-3/initial: passed (0)
  - PRB-4/initial: passed (0)
  - PRB-5/initial: passed (0)
  - PRB-6/initial: passed (0)
  - PRB-7/initial: passed (0)
- stages:
  - validate:passed
  - host_install:passed
  - probe:passed
  - teardown:passed
- deviations: none
- matrix mismatches: none
- findings:
  - warning review-console-entrypoint-not-installed: install.sh only creates .venv and never installs the package or exposes the `todo` console entry point required by D-7/D-10; run.sh bypasses the entry point with PYTHONPATH and `python -c`. A develope
  - warning review-readme-misleading-config-step: README's Run block instructs copying config.env.example and 'fill in the values', but the example contains no settings, no environment variables are required, and run.sh ignores every KEY=VALUE line. 
  - warning review-python-version-fallback: install.sh falls back to `python3 -m venv` when `python3.12` is unavailable, so it can create a venv with a different Python version even though the prerequisite and runtime contract require 3.12. It 
  - warning review-probe-acceptance-coverage: Probes cover only happy paths and often set stdout_contains to null. There is no probe that an empty or whitespace-only title is rejected with nothing stored (REQ-1), that unknown done/delete numbers 
  - warning review-probe-state-isolation: The sequential probes assume an empty task file in the real `~/.todo-cli/tasks.json` (e.g. `done 1`, `delete 2`, final 'No open tasks'). With pre-existing tasks they can mutate user data and fail; the
- diagnoses: none
- open questions: none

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
  - PRB-2 GET /login → [200] (D-18, REQ-1, component:WebUi)
  - PRB-3 GET /catalogue → [200, 302, 303, 401, 403] (D-19, REQ-2, component:WebUi)
  - PRB-4 GET /members/register → [200, 302, 303, 401, 403] (D-19, REQ-3, component:WebUi)
  - PRB-5 GET /loans/overdue → [200, 302, 303, 401, 403] (D-19, REQ-7, component:ApplicationService)
  - PRB-6 GET /loans/own → [200, 302, 303, 401, 403] (D-19, REQ-6, component:WebUi)
- probe results:
  - PRB-1/initial: passed (302)
  - PRB-2/initial: passed (200)
  - PRB-3/initial: passed (200)
  - PRB-4/initial: passed (200)
  - PRB-5/initial: passed (200)
  - PRB-6/initial: passed (200)
  - PRB-1/after_restart: passed (302)
  - PRB-2/after_restart: passed (200)
  - PRB-3/after_restart: passed (200)
  - PRB-4/after_restart: passed (200)
  - PRB-5/after_restart: passed (200)
  - PRB-6/after_restart: passed (200)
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
  - warning review-persistence-probe-not-requirement-backed: NFR-1's acceptance criterion is that books, members and loans are still present after a restart, but every probe only asserts an HTTP status (<500) on a GET path with repeat_after_restart. Nothing see
  - warning review-schema-migration-step-missing: D-16 mandates schema migrations and alembic is installed as a dependency, but neither the Dockerfile CMD, the compose service, nor the README runs `alembic upgrade head` (runtime.scripts is empty). On
  - warning review-readme-misleading-external-access: The README states that 'an external client only needs HTTPS access to the published port', but docker-compose.yml publishes the port as 127.0.0.1:8000, so no remote client can reach it. Either bind 0.
  - warning review-probe-coverage-gap: Functional requirements with dedicated routes are not probed: /books/register (REQ-2), /loans/lend (REQ-4) and /loans/return (REQ-5). The circulation endpoints are the ones D-17/D-21 invariants hang o
  - warning review-probe-only-shows-server-answers: PRB-3 to PRB-6 accept 302/303/401/403 as success, so they pass even when the page renders no catalogue, no own loans and no overdue loans — they only prove that a login gate exists. For a requirement-
  - warning review-configuration-not-documented: The Deployment Configuration table lists only SECRET_KEY, while the notes assume the reader knows about DATABASE_URL (default sqlite:////data/library.db) and SESSION_COOKIE_SECURE. A developer who has
  - warning review-timezone-not-configurable: D-21 requires 'one library timezone' to be configured and used for due-date computation, but the deployment sets no TZ/APP_TIMEZONE variable and the README only refers to 'the configured library timez
- diagnoses: none
- open questions: none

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
  - PRB-2 GET / → [200] (CON-2, REQ-1, component:ChatUi)
  - PRB-3 GET /api/groups → [302, 303, 307, 401, 403] (D-16, REQ-2, component:ChatApplication)
- probe results:
  - PRB-1/initial: passed (200)
  - PRB-2/initial: passed (200)
  - PRB-3/initial: passed (401)
  - PRB-1/after_restart: passed (200)
  - PRB-2/after_restart: passed (200)
  - PRB-3/after_restart: passed (401)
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
  - warning review-healthcheck-accepts-client-errors: The healthcheck treats every HTTP status below 500 as healthy, so a missing `/` route (404) or an auth error (401/403) still marks the container healthy and prevents restart/remediation. It should req
  - warning review-restart-probes-do-not-verify-persistence: Both restart probes repeat only `GET /` and unauthenticated `GET /api/groups`; neither writes through signup/group/message nor reads data after restart, so D-15/REQ-6 persistence on `storage-data` is 
  - warning review-probes-overclaim-requirement-coverage: PRB-2 cites REQ-1 (sign-up) but only asserts `GET /` returns 200, and PRB-3 cites REQ-2 (create group) but only checks that unauthenticated `GET /api/groups` is rejected. Neither exercises the cited a
  - warning review-missing-live-delivery-probe: No probe exercises the authenticated SSE subscription or a live message round trip, so NFR-1/REQ-4 and D-17/D-18 real-time delivery are unverified by the deployment plan. Add an SSE/auth probe if the 
  - warning review-readme-missing-translation-https: The README/config table requires TRANSLATION_API_URL but does not state that it must be an HTTPS provider endpoint, as required by CON-1/D-19. A developer could configure `http://...`; document the sc
  - warning review-localhost-binding-blocks-containerized-browser: Compose publishes only `127.0.0.1:8000`. The Browser node is described as including Docker-provided Selenium Chrome/Firefox containers, which cannot reach the host loopback from their own container. D
  - warning external-not-exercised: node:TranslationApiEndpoint is not contacted during verification (no internet access); its integration is configured but untested here.
- diagnoses: none
- open questions: none
