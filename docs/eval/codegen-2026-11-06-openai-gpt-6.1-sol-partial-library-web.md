# P4 eval: code generation (2026-11-06)

Models used (answers per model): openai/gpt-6.1-sol x17

Generated code was inspected statically and was not executed.

| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) | Seconds |
|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|
| library-web | complete | 21 | 9 | 6/6 (100%) | 7/7 (100%) | 7/7 (100%) | 6/6 (100%) | 0 | 2 | 17 | 344,471 + 41,335 | 430.8 |

## Details

### library-web

- stage: complete
- model calls: 17 (design-generation calls: 0)
- tokens: 344,471 + 41,335
- duration: 430.8 seconds
- class alignment: 6/6 (100%)
- functional requirement traces: 7/7 (100%)
- use-case traces: 7/7 (100%)
- class traces: 6/6 (100%)
- files:
  - `README.md`
  - `pyproject.toml`
  - `src/library_web/__init__.py`
  - `src/library_web/controller.py`
  - `src/library_web/domain.py`
  - `src/library_web/migrations/__init__.py`
  - `src/library_web/migrations/env.py`
  - `src/library_web/migrations/versions/0001_initial.py`
  - `src/library_web/migrations/versions/__init__.py`
  - `src/library_web/schema.sql`
  - `src/library_web/service.py`
  - `src/library_web/storage.py`
  - `src/library_web/templates/base.html`
  - `src/library_web/templates/catalogue.html`
  - `src/library_web/templates/error.html`
  - `src/library_web/templates/loan_result.html`
  - `src/library_web/templates/loans.html`
  - `src/library_web/templates/login.html`
  - `src/library_web/templates/member_registered.html`
  - `src/library_web/templates/start.html`
  - `src/library_web/web.py`
- dependencies:
  - `alembic`
  - `argon2-cffi`
  - `flask`
  - `flask-session`
  - `flask-sqlalchemy`
  - `flask-wtf`
  - `gunicorn`
  - `jinja2`
  - `sqlalchemy`
- error findings:
  - none
- warning findings:
  - **dynamic-call**: sequence return-book uses best-effort dynamic dispatch for LibraryRepository -> Loan.close (LibraryRepository->Loan.close; sequence:return-book)
  - dynamic-call (LibraryRepository->Loan.close): sequence return-book uses best-effort dynamic dispatch for LibraryRepository -> Loan.close
