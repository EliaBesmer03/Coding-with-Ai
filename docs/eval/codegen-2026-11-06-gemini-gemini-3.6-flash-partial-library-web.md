# P4 eval: code generation (2026-11-06)

Models used (answers per model): gemini/gemini-3.6-flash x2

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| library-web | planner | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 1 | 0 | 2 | 39,936 + 13,398 | 127.4 |

## Details

### library-web

- stage: planner
- failure: GateError('code plan remains invalid after one correction: dependency-justification: gunicorn>=21.2.0 must cite a known component or decision')
- model calls: 2 (design-generation calls: 0)
- tokens: 39,936 + 13,398
- duration: 127.4 seconds
- class alignment: 0/0 (n/a)
- functional requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- class traces: 0/0 (n/a)
- files:
  - none
- dependencies:
  - none
- error findings:
  - run-failure (planner): GateError: code plan remains invalid after one correction: dependency-justification: gunicorn>=21.2.0 must cite a known component or decision
- warning findings:
  - none
