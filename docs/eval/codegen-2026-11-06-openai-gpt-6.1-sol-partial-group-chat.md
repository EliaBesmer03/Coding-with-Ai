# P4 eval: code generation (2026-11-06)

Models used (answers per model): openai/gpt-6.1-sol x10

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| group-chat | complete | 17 | 5 | 12/12 (100%) | 7/7 (100%) | 5/5 (100%) | 12/12 (100%) | 0 | 7 | 10 | 211,686 + 40,868 | 519.7 |

## Details

### group-chat

- stage: complete
- model calls: 10 (design-generation calls: 0)
- tokens: 211,686 + 40,868
- duration: 519.7 seconds
- class alignment: 12/12 (100%)
- functional requirement traces: 7/7 (100%)
- use-case traces: 5/5 (100%)
- class traces: 12/12 (100%)
- files:
  - `README.md`
  - `pyproject.toml`
  - `src/group_chat/__init__.py`
  - `src/group_chat/__main__.py`
  - `src/group_chat/app.py`
  - `src/group_chat/chat.css`
  - `src/group_chat/chat.js`
  - `src/group_chat/controller.py`
  - `src/group_chat/domain.py`
  - `src/group_chat/index.html`
  - `src/group_chat/message_stream.py`
  - `src/group_chat/repositories.py`
  - `src/group_chat/schema.sql`
  - `src/group_chat/session.py`
  - `src/group_chat/translation_http.py`
  - `src/group_chat/translation_port.py`
  - `src/group_chat/translation_service.py`
- dependencies:
  - `fastapi`
  - `httpx`
  - `itsdangerous`
  - `starlette`
  - `uvicorn`
- error findings:
  - none
- warning findings:
  - **immutable-history-replacement**: The immutability triggers do not cover SQLite replacement inserts. With recursive_triggers disabled by default, INSERT OR REPLACE using an existing message_id deletes the original without firing messages_reject_delete and inserts replacement content without firing messages_reject_update. A future conflict-handling insert could therefore silently overwrite retained originals despite these safeguards. (src/group_chat/schema.sql; messages_reject_update, messages_reject_delete; D-15)
  - **request-body-boundary**: The JSON body limit is checked only after request.body() has buffered the entire request. An oversized or chunked request can consume unbounded application memory before receiving the intended 413 response, risking availability of the single worker and its active SSE connections. The size boundary needs enforcement during body consumption. (src/group_chat/controller.py; ChatController.install_routes.body; D-14)
  - **terminal-stream-error-handling**: The EventSource error handler always reports that reconnection and history recovery are underway, even when the source has entered the terminal CLOSED state after a rejected session or another non-retryable response. No further readiness event or snapshot will occur in that state, leaving live delivery stopped indefinitely behind a misleading status without an actionable failure indication. (src/group_chat/chat.js; selectGroup / EventSource error handler; D-18)
  - dynamic-call (ChatController->Group.add_member): sequence join-group uses best-effort dynamic dispatch for ChatController -> Group.add_member
  - dynamic-call (ChatController->Group.require_member): sequence join-group uses best-effort dynamic dispatch for ChatController -> Group.require_member
  - dynamic-call (ChatController->Group.require_member): sequence read-group-messages uses best-effort dynamic dispatch for ChatController -> Group.require_member
  - dynamic-call (ChatController->Group.require_member): sequence send-message uses best-effort dynamic dispatch for ChatController -> Group.require_member
