---
project: library-web
version: 1
---

## REQ-1 · Log in
- type: functional
- priority: must

Librarians and members log in with email and password.

**Acceptance**
- Correct email and password open the start page of the user's role
- A wrong password shows an error and no data

## REQ-2 · Register a book
- type: functional
- priority: must

A librarian registers a book with title, author, ISBN.

**Acceptance**
- A saved book appears in the catalogue
- A book with an ISBN that already exists is rejected

## REQ-3 · Register a member
- type: functional
- priority: must

A librarian registers a member with name and email.

**Acceptance**
- The new member can log in with the initial password
- An email that is already registered is rejected

## REQ-4 · Lend a book
- type: functional
- priority: must

A librarian lends an available book to a member for 3 weeks.

**Acceptance**
- The loan is saved with a due date 21 days after today
- A member with 5 open loans cannot borrow another book
- A book that is already lent cannot be lent again

## REQ-5 · Return a book
- type: functional
- priority: must

A librarian records the return of a book.

**Acceptance**
- The loan is closed and the book is available again

## REQ-6 · See own loans
- type: functional
- priority: must

A member sees their current loans online.

**Acceptance**
- The page lists title and due date of every open loan of the logged-in member

## REQ-7 · List overdue loans
- type: functional
- priority: must

A librarian sees all overdue loans.

**Acceptance**
- The list shows every open loan whose due date is before today, with member and book

## NFR-1 · Data in a database
- type: non-functional
- priority: must

All data is stored in a relational database.

**Acceptance**
- After a restart of the application all books, members and loans are still there

## CON-1 · Web application
- type: constraint
- priority: must

The system is used in a web browser.

**Acceptance**
- All functions work in a current Firefox or Chrome without plug-ins
