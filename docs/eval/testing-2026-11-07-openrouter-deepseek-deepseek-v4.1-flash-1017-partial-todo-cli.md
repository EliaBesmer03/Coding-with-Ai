# P5 eval: testing (2026-11-07)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x12

Inputs are the stored, approved P2 designs and committed P4 source fixtures. No requirements, design or code-generation agent is run by this evaluation.

| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| todo-cli | complete | 5 | 25 | 6/6 (100%) | 4/4 (100%) | 89.8% | 84.4% | 0/1 | RUN-1 | invalid, killed, killed, killed, killed | yes | 0 | 12 | 135,246 + 81,857 | 346.8 |

## Details

### todo-cli

- stage: complete
- model calls: 12
- tokens: 135,246 + 81,857
- duration: 346.8 seconds
- scenarios: 25
- requirement traces: 6/6 (100%)
- use-case traces: 4/4 (100%)
- line/branch coverage: 89.8% / 84.4%
- selected/full runs: 0/1; final full: RUN-1
- mutation outcomes: invalid, killed, killed, killed, killed
- controlled defect proof: yes
- test files:
  - `tests/integration/test_controller.py`
  - `tests/integration/test_repository.py`
  - `tests/integration/test_service.py`
  - `tests/system/test_cli_entrypoint.py`
  - `tests/unit/test_task.py`
- findings:
  - none
