# P4 eval: code generation (2026-11-07)

Models used (answers per model): openrouter/deepseek/deepseek-v4.1-flash-1017 x18

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| library-web | complete | 34 | 10 | 6/6 (100%) | 7/7 (100%) | 7/7 (100%) | 6/6 (100%) | 0 | 20 | 18 | 353,083 + 147,528 | 622.2 |

## Details

### library-web

- stage: complete
- model calls: 18 (design-generation calls: 0)
- tokens: 353,083 + 147,528
- duration: 622.2 seconds
- class alignment: 6/6 (100%)
- functional requirement traces: 7/7 (100%)
- use-case traces: 7/7 (100%)
- class traces: 6/6 (100%)
- files:
  - `README.md`
  - `pyproject.toml`
  - `src/library_web/__init__.py`
  - `src/library_web/database/__init__.py`
  - `src/library_web/database/config.py`
  - `src/library_web/domain/__init__.py`
  - `src/library_web/domain/models.py`
  - `src/library_web/service/__init__.py`
  - `src/library_web/service/library_service.py`
  - `src/library_web/storage/__init__.py`
  - `src/library_web/storage/db.py`
  - `src/library_web/storage/migrations/__init__.py`
  - `src/library_web/storage/migrations/env.py`
  - `src/library_web/storage/migrations/versions/0001_initial.py`
  - `src/library_web/storage/migrations/versions/__init__.py`
  - `src/library_web/storage/repository.py`
  - `src/library_web/storage/schema.py`
  - `src/library_web/web/__init__.py`
  - `src/library_web/web/app.py`
  - `src/library_web/web/controller.py`
  - `src/library_web/web/static/style.css`
  - `src/library_web/web/templates/base.html`
  - `src/library_web/web/templates/catalogue.html`
  - `src/library_web/web/templates/error.html`
  - `src/library_web/web/templates/lend_book.html`
  - `src/library_web/web/templates/librarian_home.html`
  - `src/library_web/web/templates/login.html`
  - `src/library_web/web/templates/member_home.html`
  - `src/library_web/web/templates/member_registered.html`
  - `src/library_web/web/templates/overdue_loans.html`
  - `src/library_web/web/templates/own_loans.html`
  - `src/library_web/web/templates/register_book.html`
  - `src/library_web/web/templates/register_member.html`
  - `src/library_web/web/templates/return_book.html`
- dependencies:
  - `alembic>=1.13`
  - `argon2-cffi>=23.1`
  - `flask-session[sqlalchemy]>=0.8`
  - `flask-sqlalchemy>=3.1`
  - `flask-wtf>=1.2`
  - `flask>=3.1`
  - `gunicorn>=22.0`
  - `jinja2>=3.1`
  - `sqlalchemy>=2.0`
  - `tzdata>=2024.1`
- error findings:
  - none
- warning findings:
  - **authentication-consistency**: log_in looks the account up with the raw submitted email and returns None on mismatch without applying the same normalization used at registration, and it returns early when no account exists. The early return makes a non-existent account observably cheaper than a wrong password, which weakens the 'wrong password shows an error and no data' behaviour with respect to account enumeration and creates a login/registration asymmetry for otherwise valid emails. (src/library_web/service/library_service.py; LibraryService.log_in; D-19)
  - **boundary-validation**: Registration inputs are persisted without any normalization or emptiness checks: register_book accepts blank/whitespace title, author or ISBN, and register_member accepts blank name or an unnormalized email. Because duplicate detection relies on exact string equality at the storage boundary, ' 978...' or 'User@Example.com' versus 'user@example.com' will bypass the intended uniqueness and later make the member unable to log in with the same address. Normalize (trim, consistent case for email/ISBN) and reject empty required fields before constructing the entities. (src/library_web/service/library_service.py; LibraryService.register_member; D-11)
  - **boundary-validation**: Uniqueness relies solely on exact-match unique constraints with no normalization of email or ISBN before insert/lookup. 'user@X' vs 'user@x' or differently formatted ISBNs of the same book would both be accepted, so the intended 'already registered / already exists' rejection (REQ-2, REQ-3) can be bypassed. Normalize (trim/case-fold) at the persistence boundary or document the exact-match assumption. (src/library_web/storage/repository.py; LibraryRepository.add_book; D-5)
  - **boundary-validation**: `_PASSWORD_HASH_ATTRS` includes 'password' as an acceptable source for the persisted `password_hash` column. If the Domain User exposes a plaintext `password` attribute, the repository would persist plaintext into the hash column, violating the 'do not persist plaintext credentials' rule (D-12/D-20). Only accept an explicit hash attribute and raise on anything else. (src/library_web/storage/repository.py; _password_hash; D-20)
  - **boundary-validation**: add_user writes `name` from `getattr(user, 'name', '')`, silently defaulting to an empty string if the attribute is missing or differently named. This would persist a member without the required name (REQ-3) instead of surfacing a boundary error; reject a missing/blank name rather than defaulting. (src/library_web/storage/repository.py; LibraryRepository.add_user; REQ-3)
  - **error-handling-gap**: add_loan and close_loan catch only IntegrityError; exhausted busy-timeout contention raises OperationalError ('database is locked') which is not converted to the retryable error D-17 describes and propagates unhandled. Convert/map lock-contention OperationalError into the documented retryable outcome so callers see a controlled error rather than a crash. (src/library_web/storage/repository.py; LibraryRepository.add_loan; D-17)
  - **failure-contract**: require_role raises PermissionError for a missing or wrong-role account, but the approved failure contract presented to the browser boundary is ValueError (design D-5/D-11 spell out ValueError for rejected operations, and the WebUi unit is planned to catch ValueError outcomes). If the controller only catches ValueError, an unauthorized or stale session identity will surface as an unhandled exception/500 instead of the required error HTML with no library data. Align the service's authorization-failure type with the contract the controller handles, or document that both types are caught. (src/library_web/service/library_service.py; LibraryService.require_role; D-10)
  - **incomplete-expected-error-handling**: Loan.close has no guard against being invoked on an already closed loan: it overwrites returned_on unconditionally, silently discarding the earlier return date and corrupting loan history (D-4/D-21 require retained, closed-once loan records). It also accepts a returned_on earlier than borrowed_on. Reject a non-None returned_on and a return date before borrowed_on with ValueError so the repository transaction rolls back instead of persisting an inconsistent record. (src/library_web/domain/models.py; Loan.close; class:Loan)
  - **insecure-secret-fallback**: create_app() falls back to the hard-coded SECRET_KEY 'dev-insecure-secret-key' when the environment variable is absent. The runtime declares SECRET_KEY a required environment value, and D-19 relies on a trusted session store; a silent insecure default permits signing/forging of session cookies in a misconfigured deployment instead of failing fast. (src/library_web/web/app.py; create_app; D-19)
  - **misplaced-authorization**: The route-level require_librarian() gate decides authorization from session['role_code'], which is a cached login-time value, rather than delegating the role decision to the service as D-7/D-10 require. Only the presence of session identity should stop at the controller; role checks belong to require_role against the persisted account. A librarian whose role changed after login could be blocked here even though the persisted account would authorize the action, and this duplicated check diverges from the approved authorization boundary. (src/library_web/web/app.py; require_librarian; D-10)
  - **misplaced-responsibility**: The module documents and depends on the guarantee that the database file sits on the Docker named volume, but nothing in it distinguishes an on-volume path from an on-container path; the docstring asserts persistence the code does not establish or report. Since NFR-1's acceptance ('after a restart all data is still there') is satisfied only when the volume is actually mounted, this component should either verify the resolved path is under the volume mount point or emit a clear diagnostic naming the resolved location when it is not, so an operator cannot unknowingly run with data that disappears on container replacement. (src/library_web/database/config.py; get_database_url; D-16)
  - **placeholder-fallback**: Startup uses try/except TypeError to guess between initialize_database(engine) and initialize_database(), and between LibraryRepository(session_factory) and LibraryRepository(engine). This speculative fallback masks the real Storage signatures and can silently run against an unintended construction path rather than surfacing a wiring error; it is placeholder behaviour rather than a defined integration with Storage. (src/library_web/web/app.py; create_app; D-15)
  - **timezone-configuration**: _LIBRARY_TIMEZONE is hard-coded to ZoneInfo("UTC") although design D-21 requires one configured library timezone to be used for all date rules. With a fixed UTC zone, borrowed_on/due_date and the overdue predicate (due_date < today) can be off by one day relative to the library's local calendar around midnight, affecting REQ-4 and REQ-7. The zone should come from configuration rather than a module constant. (src/library_web/service/library_service.py; LibraryService.lend_book; D-21)
  - **transaction-scope**: The 'begin' event listener issues `BEGIN IMMEDIATE` for every transaction on the engine, not just lending/return. Because repository reads (get_user, find_user_by_email, list_books, list_open_loans, list_overdue_loans) also auto-open a transaction, they acquire SQLite's write lock, serializing all reads with writes. D-17 scopes BEGIN IMMEDIATE to circulation writes; reads should not take the write lock. This also risks SQLAlchemy/pysqlite begin handling conflicts and read requests failing under contention. (src/library_web/storage/db.py; _begin_immediate; D-17)
  - **unsafe-logout-get**: Logout is exposed as a GET route reached from a plain link. D-18 requires CSRF protection on state-changing operations; a GET handler that clears the session can be triggered cross-site (e.g. an <img> or link prefetch), logging users out without a CSRF token. Logout should be a CSRF-protected state-changing request or at least not mutate session state on a bare GET. (src/library_web/web/app.py; logout; D-18)
  - **unvalidated-override**: LIBRARY_WEB_DATABASE_PATH is accepted without any check that the resulting location is durable. A relative path is resolved against the process working directory (typically the container filesystem, not the volume), and a value such as ':memory:' or a /tmp path silently produces non-persistent storage while every requirement claims NFR-1 durability. Reject or at minimum warn on paths that do not resolve inside the durable volume directory, so the persistence guarantee cannot be disabled by configuration by accident. (src/library_web/database/config.py; get_database_path; D-16)
  - **weak-boundary-validation**: The constructor parameter password_hash is stored verbatim into the private hash field without any check that it is actually a salted hash. Any caller passing a plaintext password through this parameter would silently persist plaintext, contradicting the 'never plaintext' rule; verify_password then returns False, masking the mistake. Either rename/document it as a pre-hashed rehydration-only input and reject values that are not recognisable Argon2 hashes, or drop the parameter and provide an explicit rehydration path. (src/library_web/domain/models.py; User.__init__; D-20)
  - **weak-boundary-validation**: User.__init__ accepts any string for role; the only constraint is the Role type hint, which is not enforced at runtime. An invalid role (or a caller-supplied arbitrary value) would create an account that later fails require_role checks or, worse, escapes schema-level CHECK enforcement if constructed outside the persistence path. Validate that role is 'librarian' or 'member' in the constructor and raise ValueError otherwise. (src/library_web/domain/models.py; User.__init__; D-3)
  - **weak-boundary-validation**: get_database_path() returns a path without verifying that its parent directory exists, is a directory, or is writable. When /data is absent or the named volume is not attached, SQLite will fail at connection time (or create an empty ephemeral file) and the resulting error is opaque rather than a clear startup failure naming the database location. Add an explicit check/creation of the containing directory for the configured/default path and raise a distinct configuration error when it cannot be used. (src/library_web/database/config.py; get_database_path; D-16)
  - **weak-boundary-validation**: verify_password only tolerates argon2 verification exceptions; passing a non-str value (e.g. None from an unexpected caller) raises TypeError instead of returning False. Since the contract returns bool and is the sole authentication predicate, coerce/reject non-string input so a malformed credential yields a negative result rather than a 500-level failure. (src/library_web/domain/models.py; User.verify_password; class:User)
