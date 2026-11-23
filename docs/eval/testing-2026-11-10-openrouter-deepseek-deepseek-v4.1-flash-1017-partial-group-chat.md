# P5 eval: testing (2026-11-10)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x28

Inputs are the stored, approved P2 designs and committed P4 source fixtures. No requirements, design or code-generation agent is run by this evaluation.

| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| group-chat | needs_input | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | n/a | n/a | 0/0 | none | none | no | 1 | 28 | 480,861 + 395,187 | 2107.2 |

## Details

### group-chat

- stage: needs_input
- model calls: 28
- tokens: 480,861 + 395,187
- duration: 2107.2 seconds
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
  - private-api (tests/unit/test_models.py): test reaches private implementation attribute _Group__member_ids. Resolve this test-plan finding before generation.
