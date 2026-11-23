# P6 eval: deployment (2026-11-23)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x2

Inputs are the stored, approved P1-P5 showcase artefacts; no upstream agent runs. Verification runs in the real Docker sandbox (no internet, no published ports).

| Case | Stage | Phase | Run | Answered | Targets | Probes | Deviations | Mismatches | Image MB | Calls | Tokens (in + out) | Seconds |
|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|
| todo-cli | complete | in_review | passed | no | 1 | 7 | 0 | 0 | - | 2 | 8,202 + 6,967 | 51.0 |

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
  - PRB-2 run.sh list → exit 0, prints 'No open tasks' (REQ-2, D-8, component:Storage)
  - PRB-3 run.sh add Buy milk → exit 0, prints '1' (REQ-1, D-9, component:TaskApplication)
  - PRB-4 run.sh list → exit 0, prints 'Buy milk' (REQ-2, NFR-1, D-8, component:Storage)
  - PRB-5 run.sh done 1 → exit 0 (REQ-3, D-8, component:TaskApplication)
  - PRB-6 run.sh list → exit 0, prints 'No open tasks' (REQ-3, REQ-2, D-9)
  - PRB-7 run.sh delete 1 → exit 0 (REQ-4, D-9, component:TaskApplication)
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
  - warning review-console-entrypoint-not-installed: install.sh only creates .venv and run.sh imports the CLI through PYTHONPATH; neither installs the package nor creates the `todo` console entry point required by D-7/D-10 and the runtime contract. A de
  - warning review-readme-config-noop: The Run section tells the developer to copy config.env.example to config.env and fill in values, but the example contains no settings and the Configuration section correctly says no environment variab
  - warning review-probe-state-isolation: The probes assume an empty task store and depend on shared state across separate invocations (PRB-3 expects number 1, PRB-4 depends on PRB-3, PRB-6 depends on PRB-5), but no isolated HOME/XDG director
  - warning review-missing-negative-validation-probe: No probe covers the REQ-1 acceptance that an empty or whitespace-only title is rejected with an error and nothing is stored. PRB-3 only exercises the success path, so the validation requirement is not
  - warning review-missing-unknown-number-probe: No probe verifies that unknown task numbers for `done` and `delete` print an error and leave state unchanged, even though this is an explicit acceptance criterion in REQ-3 and REQ-4.
  - warning review-delete-probe-not-verifying-permanence: PRB-7 only checks the exit status of `delete 1`. It does not inspect the stored file or run a follow-up command to confirm permanent removal, and because task 1 was already marked done, a later `list`
  - warning review-python-version-fallback: install.sh silently falls back to `python3 -m venv` when python3.12 is unavailable, although the README and design require Python 3.12. This can create an unsupported interpreter environment and produ
- diagnoses: none
- open questions: none
