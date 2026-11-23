# P4 eval: code generation (2026-11-06)

Models used (answers per model): gemini/gemini-3.6-flash x1, gemini/gemini-3-flash-preview x1

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| library-web | planner | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 1 | 0 | 2 | 39,447 + 14,897 | 104.4 |
| group-chat | setup | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 1 | 0 | 0 | 0 + 0 | 0.0 |

## Details

### library-web

- stage: planner
- failure: GateError('code plan remains invalid after one correction: unknown-design-ref: dependency refers to unknown design element use_case:UC-1')
- model calls: 2 (design-generation calls: 0)
- tokens: 39,447 + 14,897
- duration: 104.4 seconds
- class alignment: 0/0 (n/a)
- functional requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- class traces: 0/0 (n/a)
- files:
  - none
- dependencies:
  - none
- error findings:
  - run-failure (planner): GateError: code plan remains invalid after one correction: unknown-design-ref: dependency refers to unknown design element use_case:UC-1
- warning findings:
  - none

### group-chat

- stage: setup
- failure: StoreError('tests/phases/testing/eval/sources/group-chat is not empty; refusing to create a workspace there')
- model calls: 0 (design-generation calls: 0)
- tokens: 0 + 0
- duration: 0.0 seconds
- class alignment: 0/0 (n/a)
- functional requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- class traces: 0/0 (n/a)
- files:
  - none
- dependencies:
  - none
- error findings:
  - run-failure (setup): StoreError: tests/phases/testing/eval/sources/group-chat is not empty; refusing to create a workspace there
- warning findings:
  - none
