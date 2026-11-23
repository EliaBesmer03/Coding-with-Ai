"""Command-line interface for the todo application."""

from __future__ import annotations

import argparse
import sys

from todo_cli.repository import JsonTaskRepository
from todo_cli.service import TaskService
from todo_cli.task import Task


# @trace -> class:TodoController, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, CON-1
class TodoController:
    """Dispatch todo commands to the task service and format terminal output."""

    def __init__(self, service: TaskService) -> None:
        self.__service: TaskService = service

    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3, UC-4
    def run(self, args: list[str]) -> int:
        parser = argparse.ArgumentParser(prog="todo")
        subparsers = parser.add_subparsers(dest="command", required=True)

        add_parser = subparsers.add_parser("add")
        add_parser.add_argument("title")

        subparsers.add_parser("list")

        done_parser = subparsers.add_parser("done")
        done_parser.add_argument("number", type=int)

        delete_parser = subparsers.add_parser("delete")
        delete_parser.add_argument("number", type=int)

        try:
            namespace = parser.parse_args(args)
        except SystemExit as exc:
            code = exc.code
            if isinstance(code, int):
                return 0 if code == 0 else 1
            return 1

        try:
            if namespace.command == "add":
                number = self.__service.add_task(namespace.title)
                print(number)
                return 0

            if namespace.command == "list":
                tasks: list[Task] = self.__service.list_open_tasks()
                if not tasks:
                    print("No open tasks")
                else:
                    for task in tasks:
                        print(f"{task.number} {task.title}")
                return 0

            if namespace.command == "done":
                self.__service.mark_done(namespace.number)
                return 0

            if namespace.command == "delete":
                self.__service.delete_task(namespace.number)
                return 0
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        print("Error: unknown command", file=sys.stderr)
        return 1


def main() -> int:
    repository = JsonTaskRepository()
    service = TaskService(repository)
    controller = TodoController(service)
    return controller.run(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
