# P4 eval: code generation (2026-11-06)

Models used (answers per model): gemini/gemini-3-flash-preview x2

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| todo-cli | planner | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 1 | 0 | 2 | 19,565 + 17,020 | 76.5 |

## Details

### todo-cli

- stage: planner
- failure: GateError('code plan remains invalid after one correction: class-coverage: class:JsonTaskRepository must be assigned to exactly one planned Python file (found 0); class-coverage: class:Task must be assigned to exactly one planned Python file (found 0); class-coverage: class:TaskService must be assigned to exactly one planned Python file (found 0); class-coverage: class:TodoController must be assigned to exactly one planned Python file (found 0); unknown-design-ref: planned file refers to unknown design element TaskService; unknown-design-ref: planned file refers to unknown design element TodoController; unknown-design-ref: planned file refers to unknown design element Task; unknown-design-ref: planned file refers to unknown design element JsonTaskRepository')
- model calls: 2 (design-generation calls: 0)
- tokens: 19,565 + 17,020
- duration: 76.5 seconds
- class alignment: 0/0 (n/a)
- functional requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- class traces: 0/0 (n/a)
- files:
  - none
- dependencies:
  - none
- error findings:
  - run-failure (planner): GateError: code plan remains invalid after one correction: class-coverage: class:JsonTaskRepository must be assigned to exactly one planned Python file (found 0); class-coverage: class:Task must be assigned to exactly one planned Python file (found 0); class-coverage: class:TaskService must be assigned to exactly one planned Python file (found 0); class-coverage: class:TodoController must be assigned to exactly one planned Python file (found 0); unknown-design-ref: planned file refers to unknown design element TaskService; unknown-design-ref: planned file refers to unknown design element TodoController; unknown-design-ref: planned file refers to unknown design element Task; unknown-design-ref: planned file refers to unknown design element JsonTaskRepository
- warning findings:
  - none
