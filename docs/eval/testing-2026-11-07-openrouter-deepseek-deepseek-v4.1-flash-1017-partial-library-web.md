# P5 eval: testing (2026-11-07)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x17

Inputs are the stored, approved P2 designs and committed P4 source fixtures. No requirements, design or code-generation agent is run by this evaluation.

| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| library-web | needs_input | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | n/a | n/a | 0/0 | none | none | no | 1 | 17 | 387,350 + 157,348 | 550.6 |

## Details

### library-web

- stage: needs_input
- model calls: 17
- tokens: 387,350 + 157,348
- duration: 550.6 seconds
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
  - missing-test-trace (TST-6): test definition is missing required trace actor:Librarian. Resolve this test-plan finding before generation.
