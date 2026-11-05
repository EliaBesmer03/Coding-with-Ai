# P3 eval: design refinement (2026-11-05)

Models used (answers per model): openai/gpt-6.1-sol x30

| Case | Design recorded now | Proposal | Edits | Changed views | Accepted | Errors after accept | P3 LLM calls | All LLM calls | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| todo-cli | yes | yes | 19 | 5 | yes | none | 1 | 10 | 203 |
| library-web | yes | yes | 22 | 6 | yes | none | 1 | 10 | 365 |
| group-chat | yes | yes | 10 | 3 | yes | none | 1 | 10 | 384 |

## Details

### todo-cli

Change: Rename Task to TodoItem and give every item a priority (low, normal, high) that the list is sorted by.

- renamed class Task → TodoItem
- added attribute TodoItem.priority
- updated operation TodoItem.__init__()
- updated class TodoItem
- updated operation TaskService.add_task()
- updated class TaskService
- updated class JsonTaskRepository
- updated class TodoController
- updated use case UC-1
- updated use case UC-2
- replaced sequence add-task
- replaced sequence list-open-tasks
- updated decision D-2
- updated decision D-3
- updated decision D-4
- updated decision D-6
- updated decision D-8
- updated decision D-9
- recorded decision D-11 (Introduce item priorities and priority-first listing)

Views: design/class.mmd, design/component.mmd, design/sequence-add-task.mmd, design/sequence-complete-task.mmd, design/sequence-list-open-tasks.mmd

### library-web

Change: Members can reserve a book that is currently lent; when it is returned, the first reservation becomes a loan.

- added use case UC-8 (Reserve a book)
- updated use case UC-5
- added class Reservation
- added association Reservation → User
- added association Reservation → Book
- added association Reservation → Loan
- added dependency LibraryRepository → Reservation
- added dependency LibraryService → Reservation
- added operation LibraryController.reserve_book()
- added operation LibraryService.reserve_book()
- added operation LibraryRepository.reserve_book()
- updated operation LibraryRepository.close_loan()
- updated operation LibraryService.return_book()
- replaced component Domain
- replaced component Storage
- replaced component Database
- added sequence reserve-book
- replaced sequence lend-book
- replaced sequence return-book
- updated decision D-6
- updated decision D-13
- recorded decision D-22 (Queue member reservations and atomically lend on return)

Views: design/use-case.mmd, design/class.mmd, design/component.mmd, design/sequence-lend-book.mmd, design/sequence-return-book.mmd, design/sequence-reserve-book.mmd

### group-chat

Change: Show who has read a message: every member's client reports the messages it displayed, and senders see the readers.

- added use case UC-6 (Report displayed messages and see readers)
- updated class MessageRepository
- added operation MessageRepository.record_displayed()
- added operation MessageRepository.list_readers()
- added operation ChatController.report_displayed()
- added operation ChatController.get_message_readers()
- added sequence report-displayed-and-see-readers
- replaced component ChatUi
- replaced component Storage
- recorded decision D-20 (Record displayed messages and expose readers to their senders)

Views: design/use-case.mmd, design/class.mmd, design/sequence-report-displayed-and-see-readers.mmd

