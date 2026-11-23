# P5 eval: testing (2026-11-08)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x19

Inputs are the stored, approved P2 designs and committed P4 source fixtures. No requirements, design or code-generation agent is run by this evaluation.

| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| library-web | reviewer | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | n/a | n/a | 0/0 | none | none | no | 0 | 20 | 382,212 + 152,118 | 1327.5 |

## Details

### library-web

- stage: reviewer
- failure: ModelUnavailableError("no model available for role 'reasoning': openrouter/deepseek/deepseek-v4.1-flash-1017 (Timeout: litellm.Timeout: model call exceeded 600s)")
- model calls: 20
- tokens: 382,212 + 152,118
- duration: 1327.5 seconds
- scenarios: 0
- requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- line/branch coverage: n/a / n/a
- selected/full runs: 0/0; final full: none
- mutation outcomes: none
- controlled defect proof: no
- test files:
  - none
- findings:
  - none
