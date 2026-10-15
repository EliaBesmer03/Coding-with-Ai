"""Evaluation cases for P1: vague to clear descriptions, incl. the showcase topics."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    expect_questions: bool | None  # None: either is acceptable
    answers: str  # what the developer answers if the agent asks
    note: str


CASES = [
    Case(
        name="vague-todo",
        description="I want a todo app.",
        expect_questions=True,
        answers="Only for me, on the command line. Tasks have a title, can be marked as done "
        "and deleted, and must survive a restart.",
        note="too vague: users and platform unknown",
    ),
    Case(
        name="clear-todo-cli",
        description="A command-line todo list for one person. I can add a task with a title, "
        "list the open tasks, mark a task as done and delete a task. Tasks are stored in a "
        "local JSON file so they survive a restart.",
        expect_questions=False,
        answers="",
        note="small showcase; everything essential is given",
    ),
    Case(
        name="library-web",
        description="A web application for a small public library. Librarians register books "
        "(title, author, ISBN) and members. Members can borrow at most 5 books for 3 weeks and "
        "see their current loans online. Librarians see a list of overdue loans. All data is "
        "stored in a database.",
        expect_questions=None,
        answers="Librarians and members log in with email and password. One library, no fees.",
        note="medium showcase; login details may or may not be asked",
    ),
    Case(
        name="vague-booking",
        description="A booking system for rooms.",
        expect_questions=True,
        answers="Meeting rooms in one office; employees book 30-minute slots in a web app; "
        "no double bookings; an admin manages the rooms.",
        note="too vague: who books what, where, how",
    ),
    Case(
        name="group-chat-translation",
        description="A real-time group chat in the browser where several users write in their "
        "own language and every message is automatically translated into each reader's "
        "language using an external translation API.",
        expect_questions=None,
        answers="Users sign up with a name and pick their language; groups are created by any "
        "user; history is kept; if the translation API fails, the original text is shown.",
        note="larger showcase: real-time, external API, several users",
    ),
    Case(
        name="todo-de",
        description="Eine Todo-Liste für mich allein im Terminal: Aufgaben mit Titel anlegen, "
        "offene Aufgaben auflisten, als erledigt markieren und löschen. Die Aufgaben sollen "
        "nach einem Neustart noch da sein.",
        expect_questions=False,
        answers="",
        note="German description; requirements should be German",
    ),
]
