"""Evaluation cases for P2: approved requirements of the three showcase projects.

Written by hand from the P1 eval descriptions and answers (tests/phases/requirements/eval), so
the design eval does not depend on P1's model calls."""

from dataclasses import dataclass

from aise.store.requirements import Requirement, RequirementsDoc


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    requirements: RequirementsDoc
    note: str


def req(
    rid: str, title: str, description: str, *acceptance: str, priority: str = "must"
) -> Requirement:
    types = {"REQ": "functional", "NFR": "non-functional", "CON": "constraint"}
    return Requirement.model_validate(
        {
            "id": rid,
            "title": title,
            "type": types[rid.split("-")[0]],
            "priority": priority,
            "description": description,
            "acceptance": list(acceptance),
        }
    )


TODO_CLI = RequirementsDoc(
    project="todo-cli",
    version=1,
    requirements=[
        req("REQ-1", "Add a task", "As the user I add a task with a title.",
            "`todo add \"Buy milk\"` creates an open task with that title and prints its number",
            "An empty title is rejected with an error message and nothing is stored"),
        req("REQ-2", "List open tasks", "As the user I see all tasks that are not done.",
            "`todo list` prints number and title of every open task, oldest first",
            "With no open tasks it prints \"No open tasks\""),
        req("REQ-3", "Mark a task as done", "As the user I mark a task as done.",
            "`todo done 2` marks task 2 as done; it no longer appears in `todo list`",
            "An unknown number prints an error and changes nothing"),
        req("REQ-4", "Delete a task", "As the user I delete a task.",
            "`todo delete 2` removes task 2 permanently",
            "An unknown number prints an error and changes nothing"),
        req("NFR-1", "Tasks survive a restart",
            "Tasks are stored in a local JSON file.",
            "After closing and reopening the terminal, `todo list` shows the same open tasks"),
        req("CON-1", "Command line only", "The tool runs in a terminal; no GUI or server.",
            "All functions are reachable through the `todo` command"),
    ],
)  # fmt: skip

LIBRARY_WEB = RequirementsDoc(
    project="library-web",
    version=1,
    requirements=[
        req("REQ-1", "Log in", "Librarians and members log in with email and password.",
            "Correct email and password open the start page of the user's role",
            "A wrong password shows an error and no data"),
        req("REQ-2", "Register a book", "A librarian registers a book with title, author, ISBN.",
            "A saved book appears in the catalogue",
            "A book with an ISBN that already exists is rejected"),
        req("REQ-3", "Register a member", "A librarian registers a member with name and email.",
            "The new member can log in with the initial password",
            "An email that is already registered is rejected"),
        req("REQ-4", "Lend a book", "A librarian lends an available book to a member for 3 weeks.",
            "The loan is saved with a due date 21 days after today",
            "A member with 5 open loans cannot borrow another book",
            "A book that is already lent cannot be lent again"),
        req("REQ-5", "Return a book", "A librarian records the return of a book.",
            "The loan is closed and the book is available again"),
        req("REQ-6", "See own loans", "A member sees their current loans online.",
            "The page lists title and due date of every open loan of the logged-in member"),
        req("REQ-7", "List overdue loans", "A librarian sees all overdue loans.",
            "The list shows every open loan whose due date is before today, with member and book"),
        req("NFR-1", "Data in a database", "All data is stored in a relational database.",
            "After a restart of the application all books, members and loans are still there"),
        req("CON-1", "Web application", "The system is used in a web browser.",
            "All functions work in a current Firefox or Chrome without plug-ins"),
    ],
)  # fmt: skip

GROUP_CHAT = RequirementsDoc(
    project="group-chat",
    version=1,
    requirements=[
        req("REQ-1", "Sign up", "A user signs up with a name and picks their language.",
            "After sign-up the user is logged in and their language is saved",
            "A name that is already taken is rejected"),
        req("REQ-2", "Create a group", "Any user creates a group and becomes a member.",
            "The new group appears in the creator's group list"),
        req("REQ-3", "Join a group", "A user joins an existing group.",
            "After joining, the group's messages are shown to the user"),
        req("REQ-4", "Send a message", "A member writes a message in their own language.",
            "The message appears for all members of the group within 2 s"),
        req("REQ-5", "Read translated messages",
            "Each reader sees every message in their own language.",
            "A message written in German is shown in English to a member whose language is "
            "English",
            "Messages in the reader's own language are shown unchanged"),
        req("REQ-6", "Message history", "The history of a group is kept.",
            "A member who opens a group sees the last 100 messages, translated"),
        req("REQ-7", "Translation failure",
            "If the translation API fails, the original text is shown.",
            "When the API returns an error or does not answer within 3 s, the original text is "
            "shown with the note \"not translated\""),
        req("NFR-1", "Real time", "New messages arrive without reloading the page.",
            "A message is visible to other online members within 2 s of sending"),
        req("CON-1", "External translation API",
            "Translation uses an external translation API over HTTPS.",
            "No translation model runs inside the application"),
        req("CON-2", "Browser", "The chat runs in a web browser.",
            "All functions work in a current Firefox or Chrome"),
    ],
)  # fmt: skip

CASES = [
    Case("todo-cli", "small: command-line todo list with JSON storage", TODO_CLI,
         "few classes, no web server, one host"),
    Case("library-web", "medium: library web app with a database", LIBRARY_WEB,
         "roles, loan rules, database"),
    Case("group-chat", "larger: real-time group chat with an external translation API",
         GROUP_CHAT, "real time, external API, failure path"),
]  # fmt: skip
