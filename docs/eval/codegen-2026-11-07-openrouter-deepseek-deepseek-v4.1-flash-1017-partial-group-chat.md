# P4 eval: code generation (2026-11-07)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x10

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| group-chat | complete | 15 | 5 | 12/12 (100%) | 7/7 (100%) | 5/5 (100%) | 12/12 (100%) | 0 | 24 | 10 | 224,306 + 153,706 | 699.2 |

## Details

### group-chat

- stage: complete
- model calls: 10 (design-generation calls: 0)
- tokens: 224,306 + 153,706
- duration: 699.2 seconds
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
  - `src/group_chat/controller.py`
  - `src/group_chat/models.py`
  - `src/group_chat/repositories.py`
  - `src/group_chat/session.py`
  - `src/group_chat/static/app.js`
  - `src/group_chat/static/index.html`
  - `src/group_chat/static/style.css`
  - `src/group_chat/storage.sql`
  - `src/group_chat/stream.py`
  - `src/group_chat/translation.py`
- dependencies:
  - `fastapi>=0.115`
  - `httpx>=0.27`
  - `itsdangerous>=2.2`
  - `starlette>=0.40`
  - `uvicorn>=0.30`
- error findings:
  - none
- warning findings:
  - **auth-recovery**: A 401/403 from fetchGroups during bootstrap is handled, but the same status returned later by send/join/open/history only sets an inline status string and leaves the chat panel active. An expired or invalid session mid-use is never routed back to the sign-up panel, so the user sees repeating generic errors instead of being returned to REQ-1 sign-in. (src/group_chat/static/app.js; handleSendMessage)
  - **boundary-error-handling**: request() treats every 404/405 as 'wrong route' and silently retries the next candidate URL. A legitimate business 404 (e.g. opening or joining a group that does not exist) is therefore indistinguishable from a path mismatch: for join/send this re-issues the state-changing POST against alternate paths, and the error surfaced to the user may originate from a different candidate than the real request. Distinguish route-missing from resource-missing (e.g. only fall back when the endpoint truly does not exist) so real 'group not found' outcomes are reported once and truthfully. (src/group_chat/static/app.js; request)
  - **connection-local-pragmas**: `foreign_keys` and `busy_timeout` are connection-scoped; placing them only in the initialization schema does not enable foreign-key enforcement or lock waiting on later connections. Apply these PRAGMAs to every SQLite connection used by the repositories. (src/group_chat/storage.sql; PRAGMA foreign_keys/busy_timeout; D-15)
  - **cookie-security**: SessionMiddleware is configured with https_only=SECURE_COOKIES which defaults to 0, so the session cookie is issued without the Secure attribute unless an extra env var is set. D-16 requires a signed Secure, HttpOnly, SameSite session cookie; the approved default should be Secure. (src/group_chat/app.py; SessionMiddleware; D-16)
  - **duplicated-ownership**: The SQL schema is defined inline and applied at import time in app.py, duplicating the schema owned by the Storage unit (src/group_chat/storage.sql), and the browser UI/JS is embedded as the PAGE string although ChatUi owns the static assets and no StaticFiles mount exists. Two sources of truth make the served behaviour drift from the planned Storage schema and ChatUi merge logic. (src/group_chat/app.py; SCHEMA; D-15)
  - **error-mapping**: Duplicate-name rejection (REQ-1) relies on status 409 or a regex over the human-readable error text. If the backend reports the collision with a different status (e.g. 400/422) or wording that the regex does not match, the specific 'That name is already taken' feedback is not shown even though sign-up was rejected. Map the backend's actual duplicate indicator rather than guessing from prose. (src/group_chat/static/app.js; handleSignUp)
  - **error-scope**: render() catches bare Exception, so programming errors (bad DisplayedMessage construction, attribute typos, cancellation-adjacent failures) are silently converted into the "not translated" fallback instead of surfacing. Only provider failures/timeouts (TranslationError and httpx/asyncio timeout errors) should produce the fallback presentation; everything else should propagate. (src/group_chat/translation.py; TranslationService.render; REQ-7)
  - **event-loop-blocking**: All repository methods are synchronous sqlite3 calls (plus a threading.Lock) invoked directly from async controller/route coroutines, so every query blocks the single Uvicorn event loop. Under concurrent load this serializes requests and eats into the end-to-end 2 s delivery budget that D-14 explicitly says SQLite access must not block. (src/group_chat/repositories.py; MessageRepository; D-14)
  - **history-availability**: openGroup awaits connectStream (which may try up to four candidate URLs at STREAM_OPEN_TIMEOUT_MS=2500 each) before calling refreshHistory. When the live endpoint is slow or unavailable the conversation stays empty for up to ~10s before any history is requested, delaying REQ-3/REQ-6 message display. The history fetch should not be gated behind the full candidate-probing timeout budget. (src/group_chat/static/app.js; openGroup)
  - **history-gating-and-scroll**: renderMessages replaces the entire list via replaceChildren on every event, which resets scroll to the top and never scrolls to the newest message. Incoming live messages (and the newest entries of the last-100 history) can therefore be rendered out of view on arrival, so the 2-second 'visible without reload' intent and the practical view of the latest history are not met without manual scrolling. Consider preserving scroll position and scrolling to the newest when a new message_id is added. (src/group_chat/static/app.js; renderMessages)
  - **implicit-group-create**: GroupRepository.save issues `INSERT OR IGNORE INTO groups (group_id)` before persisting memberships, so saving a Group that does not exist recreates it instead of rejecting the unknown group. D-4 states missing groups are rejected rather than implicitly created; save should fail when the group row is absent. (src/group_chat/repositories.py; GroupRepository.save; D-4)
  - **incomplete-result**: GroupRepository.create populates only the private __member_ids set, leaving the public members list empty, and app._group_payload serializes member_ids from that list. The create-group and list responses therefore report an empty member list even though the creator is a member, and save reaches into the name-mangled _Group__member_ids from outside the class. (src/group_chat/repositories.py; GroupRepository.create; REQ-2)
  - **input-validation**: ChatController.sign_up and send_message perform no boundary validation of their own: empty/whitespace names, an empty message, and an arbitrary unchecked language code are accepted (the HTTP layer filters some of these, but the controller is a public operation surface and is the place UC-1/UC-4 arguments enter). An unsupported language string is then persisted and sent to the translation API as a target language. (src/group_chat/controller.py; ChatController.sign_up; REQ-1)
  - **misplaced-responsibility**: The User entity exposes sign_up, create_group, list_groups, join_group, open_group, send_message and subscribe_messages that only forward to ChatController while taking a Session argument. The approved User entity has no operations and ChatController is the browser-facing boundary, so this inverts the layering (models imports controller under TYPE_CHECKING) and duplicates the controller API at the wrong owner. (src/group_chat/models.py; User; class:User)
  - **name-normalization**: The unique name index is binary, so names differing only by case or trailing whitespace are stored as distinct even though REQ-1 requires an already-taken name to be rejected. Define and enforce a normalization or collation policy for user names. (src/group_chat/storage.sql; ux_users_name; REQ-1)
  - **placeholder-config**: TRANSLATION_API_URL defaults to the placeholder https://api.example.com/v1/translate and TRANSLATION_API_KEY is optional, while the plan lists both as required env. The application therefore starts successfully and every differing-language render silently degrades to "not translated" instead of failing fast on missing provider configuration. Additionally nothing validates that the configured endpoint scheme is https, which CON-1 mandates. (src/group_chat/app.py; TRANSLATION_ENDPOINT; CON-1)
  - **sender-membership-not-enforced**: The message foreign keys only prove that the group and user exist, not that the sender belongs to the group. Storage therefore permits non-member-authored history if the controller membership check is bypassed; consider a composite membership reference or equivalent database invariant. (src/group_chat/storage.sql; messages; D-3)
  - **silent-drop**: __enqueue swallows asyncio.QueueFull and simply returns. A slow reader therefore loses the initial or, worse, the final presentation while its stream stays open, leaving the message permanently stuck as provisional original text with no "not translated" note and no update — REQ-5/REQ-7 fail silently for that reader. D-18 requires disconnecting clients that cannot keep up so they recover through history rather than dropping events. (src/group_chat/stream.py; MessageStream.__enqueue; D-18)
  - **silent-fallback**: openGroup's deepest candidate is `/groups/{id}` (no messages/history suffix). That path can resolve to a group-detail endpoint returning group metadata, so extractMessages() yields [] and the UI renders an empty history as if successful instead of an error. Likewise connectStream accepts the first EventSource URL that merely opens; an unrelated SSE endpoint that opens but never emits message events would be treated as the live stream. Anchor to the known application routes rather than speculatively probing multiple endpoints. (src/group_chat/static/app.js; openGroup)
  - **sse-keepalive**: The SSE generator emits a single `: connected` comment and then blocks on the iterator with no periodic keepalive/heartbeat. D-16 requires connection keepalives; without them an idle group stream can be closed by proxies or browsers and silently stop delivering, with no reconnect coordination in the page script either. (src/group_chat/app.py; _sse; D-16)
  - **stream-event-classification**: Provisional-vs-final status is inferred from the client-side event name ('initial'/'final'/'message') plus optional final/provisional/status keys, and the default 'message' channel is treated as final. Per D-17 the envelope must carry message_id and explicit provisional/final status; the UI does not require that field, so if the server omits it on a default event a provisional original-text presentation is rendered as final without the subsequent translation-update semantics or the 'not translated' final marking being reliably distinguished. (src/group_chat/static/app.js; normalizePresentation)
  - **subscription-leak**: Queue removal happens only in the async generator's `finally` block. If the SSE response is closed before the generator's first iteration step (client disconnects right after the `: connected` comment, a failed snapshot request, or a client that never reads), `aclose()` on a not-yet-started async generator does not execute `finally`, so the queue remains registered forever. The leak also keeps schedules translations for readers that are gone. (src/group_chat/stream.py; MessageStream.subscribe; D-18)
  - **unhandled-body**: `body = await request.json()` is unguarded in the sign-up and send endpoints, and `body.get` assumes a JSON object. A malformed body or a JSON array produces an unhandled exception/500 instead of the expected 400 client error, and create_group's sqlite IntegrityError for an unknown creator is likewise uncaught. (src/group_chat/app.py; sign_up; REQ-1)
  - **unvalidated-language**: `users.language` and `messages.source_language` are unchecked TEXT, so empty or invalid language values can be stored; translation decisions then cannot reliably distinguish same-language content from invalid input. Enforce an allowed language representation at the storage/application boundary. (src/group_chat/storage.sql; users.language/messages.source_language; REQ-1)
