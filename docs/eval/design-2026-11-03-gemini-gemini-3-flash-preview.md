# P2 eval: design agent (2026-11-03)

Models used (answers per model): gemini/gemini-3-flash-preview x22, gemini/gemini-3.6-flash x5

| Case | Use cases | Classes | Sequences | Components | Decisions | Errors after review | Warnings | LLM calls | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| todo-cli | 4 | 4 | 4 | 2 | 9 | none | 0 | 9 | 217 |
| library-web | 7 | 12 | 7 | 2 | 11 | none | 0 | 9 | 247 |
| group-chat | 5 | 10 | 5 | 3 | 9 | none | 0 | 9 | 447 |

## Details

### todo-cli (few classes, no web server, one host)

- classes: Task, TaskRepository, TodoService, CLI
- components: TodoCli, TaskCore
- decisions: D-1 Mapping commands to separate use cases; D-2 Layered Architecture for CLI; D-3 Task as an Entity; D-4 JSON File Persistence; D-5 In-Memory Collection Manipulation; D-6 Validation of domain rules; D-7 Local JSON Persistence; D-8 Single-Process CLI Application; D-9 Native Host Execution
- warnings: none

### library-web (roles, loan rules, database)

- classes: Role, User, Book, Member, Loan, AuthService, LibraryService, UserRepository, BookRepository, MemberRepository, LoanRepository, WebController
- components: LibrarySystem, Database
- decisions: D-1 Single login use case for all roles; D-2 Loan as an Entity; D-3 Use of Repositories; D-4 LibraryService for Business Rules; D-5 Decoupling User and Member Accounts; D-6 Validation in LibraryService; D-7 Unified email check in UserRepository; D-8 Initial Password established during registration; D-9 Relational Database Selection; D-10 Backend Framework Selection; D-11 Monolithic Application Component
- warnings: none

### group-chat (real time, external API, failure path)

- classes: User, Group, Message, TranslationView, UserRepository, GroupRepository, MessageRepository, TranslationService, ChatController, RealTimeNotifier
- components: ChatWebUI, ChatService, TranslationAPI
- decisions: D-1 Grouping translation handling into sending and viewing use cases; D-2 Use TranslationView value object; D-3 Translation logic encapsulation; D-4 Grouping recipients by language for real-time delivery; D-5 Batch translation for message history; D-6 Immediate history delivery upon joining; D-7 Local SQLite Persistence; D-8 WebSocket for Real-Time Delivery; D-9 Runtime Translation with Failover
- warnings: none

