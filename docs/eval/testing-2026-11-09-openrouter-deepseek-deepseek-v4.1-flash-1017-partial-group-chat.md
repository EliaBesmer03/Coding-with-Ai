# P5 eval: testing (2026-11-09)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x1

Inputs are the stored, approved P2 designs and committed P4 source fixtures. No requirements, design or code-generation agent is run by this evaluation.

| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| group-chat | planner | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | n/a | n/a | 0/0 | none | none | no | 0 | 1 | 54,970 + 28,568 | 236.5 |

## Details

### group-chat

- stage: planner
- failure: 1 validation error for TestScenario target_file Value error, path must stay under tests/ [type=value_error, input_value='src/group_chat/controller.py', input_type=str] For further information visit https://errors.pydantic.dev/2.14/v/value_error
- model calls: 1
- tokens: 54,970 + 28,568
- duration: 236.5 seconds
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
