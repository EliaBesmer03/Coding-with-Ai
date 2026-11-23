# P4 eval: code generation (2026-11-07)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x13

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| todo-cli | complete | 7 | 0 | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) | 0 | 5 | 13 | 109,057 + 35,282 | 199.5 |

## Details

### todo-cli

- stage: complete
- model calls: 13 (design-generation calls: 0)
- tokens: 109,057 + 35,282
- duration: 199.5 seconds
- class alignment: 4/4 (100%)
- functional requirement traces: 4/4 (100%)
- use-case traces: 4/4 (100%)
- class traces: 4/4 (100%)
- files:
  - `README.md`
  - `pyproject.toml`
  - `src/todo_cli/__init__.py`
  - `src/todo_cli/cli.py`
  - `src/todo_cli/repository.py`
  - `src/todo_cli/service.py`
  - `src/todo_cli/task.py`
- dependencies:
  - none
- error findings:
  - none
- warning findings:
  - **boundary-error-handling**: run() only translates ValueError; any other expected failure from the loaded repository (e.g. malformed JSON in tasks.json, unreadable file, OSError on save) escapes as an uncaught exception with a traceback, so no terminal error message is printed and the exit status is not the designed error status. As the sole presentation layer, the controller should decide how these storage failures surface to the user rather than leaking stack traces. (src/todo_cli/cli.py; TodoController.run; class:TodoController)
  - **boundary-validation**: Reconstruction uses `bool(record.get('is_done', False))`, which coerces any truthy value, so a stored non-boolean such as the string "false" (or 0/"no"/any object) silently becomes is_done=True. This contradicts the design's requirement that reconstruction supply the actually stored completion state and would hide a done task from `todo list` after a restart. Require a boolean (or strictly parse known representations) and reject/flag other values rather than coercing with bool(). (src/todo_cli/repository.py; JsonTaskRepository.load; class:JsonTaskRepository)
  - **boundary-validation**: load() assumes the parsed JSON is a list of complete records without validating its shape: a non-list root makes `record['number']` raise TypeError, a record missing 'number' or 'title' raises KeyError, and a stored empty/whitespace title makes the Task constructor raise ValueError, aborting the entire load and disabling every command until the file is hand-repaired. Validate that the decoded value is a list and that each record has the required keys (and a valid number/title) before constructing Task, and raise a single clear repository-level error instead of leaking raw json/KeyError/TypeError/ValueError from mixed sources. (src/todo_cli/repository.py; JsonTaskRepository.load; class:JsonTaskRepository)
  - **error-classification**: The bare `except ValueError` wraps all four service calls, so a ValueError raised by anything other than the intended title/number validation (a bug or unexpected internal failure) is silently reclassified as a user validation error with message "Error: <exc>" and exit status 1. Without narrowing or distinguishing the validation errors, genuine defects become indistinguishable from invalid user input. (src/todo_cli/cli.py; TodoController.run; class:TodoController)
  - **persistence-durability**: save() serializes the whole collection directly into the target file with a single write_text, truncating the existing tasks.json first; an interruption or disk error mid-write leaves truncated or invalid JSON, so previously persisted tasks are lost and later load() fails, undermining NFR-1's guarantee that tasks survive restarts. Write the encoded content to a temporary file in the same directory and atomically replace the target (e.g. tempfile + os.replace) so a failed save leaves the prior file intact. (src/todo_cli/repository.py; JsonTaskRepository.save; class:JsonTaskRepository)
