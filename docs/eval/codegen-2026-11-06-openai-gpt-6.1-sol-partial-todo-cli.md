# P4 eval: code generation (2026-11-06)

Models used (answers per model): openai/gpt-6.1-sol x13

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| todo-cli | repair | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 13 | 0 | 13 | 115,498 + 8,443 | 102.1 |

## Details

### todo-cli

- stage: repair
- failure: GateError("generated code remains invalid after one repair pass: operation-missing (src/todo_cli/domain.py): approved design operation has no source definition; trace-dangling (src/todo_cli/domain.py): trace tag points to unknown id or design address operation:Task.__init__; trace-tag (src/todo_cli/domain.py): invalid trace tag at line 8: @trace tag has invalid ids ['dependency:TodoController->Task'] (expected REQ-n, UC-n or diagram:Element)")
- model calls: 13 (design-generation calls: 0)
- tokens: 115,498 + 8,443
- duration: 102.1 seconds
- class alignment: 0/0 (n/a)
- functional requirement traces: 0/0 (n/a)
- use-case traces: 0/0 (n/a)
- class traces: 0/0 (n/a)
- files:
  - none
- dependencies:
  - none
- error findings:
  - operation-missing (src/todo_cli/domain.py): approved design operation has no source definition
  - relation-missing (dependency): approved dependency relation is not represented in source
  - attribute-visibility (src/todo_cli/storage.py): expected private, found protected
  - relation-missing (dependency): approved dependency relation is not represented in source
  - attribute-visibility (src/todo_cli/application.py): expected private, found protected
  - relation-missing (dependency): approved dependency relation is not represented in source
  - trace-interaction (src/todo_cli/application.py): interaction method is missing trace ids ['REQ-2', 'REQ-3', 'REQ-4', 'UC-2', 'UC-3', 'UC-4']
  - trace-interaction (src/todo_cli/application.py): interaction method is missing trace ids ['REQ-1', 'REQ-2', 'REQ-3', 'UC-1', 'UC-2', 'UC-3']
  - trace-interaction (src/todo_cli/application.py): interaction method is missing trace ids ['REQ-1', 'REQ-3', 'REQ-4', 'UC-1', 'UC-3', 'UC-4']
  - trace-interaction (src/todo_cli/application.py): interaction method is missing trace ids ['REQ-1', 'REQ-2', 'REQ-4', 'UC-1', 'UC-2', 'UC-4']
  - attribute-visibility (src/todo_cli/controller.py): expected private, found protected
  - relation-missing (dependency): approved dependency relation is not represented in source
  - run-failure (repair): GateError: generated code remains invalid after one repair pass: operation-missing (src/todo_cli/domain.py): approved design operation has no source definition; trace-dangling (src/todo_cli/domain.py): trace tag points to unknown id or design address operation:Task.__init__; trace-tag (src/todo_cli/domain.py): invalid trace tag at line 8: @trace tag has invalid ids ['dependency:TodoController->Task'] (expected REQ-n, UC-n or diagram:Element)
- warning findings:
  - none
