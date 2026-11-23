---
project: todo-cli
version: 1
---

## REQ-1 · Add a task
- type: functional
- priority: must

As the user I add a task with a title.

**Acceptance**
- `todo add "Buy milk"` creates an open task with that title and prints its number
- An empty title is rejected with an error message and nothing is stored

## REQ-2 · List open tasks
- type: functional
- priority: must

As the user I see all tasks that are not done.

**Acceptance**
- `todo list` prints number and title of every open task, oldest first
- With no open tasks it prints "No open tasks"

## REQ-3 · Mark a task as done
- type: functional
- priority: must

As the user I mark a task as done.

**Acceptance**
- `todo done 2` marks task 2 as done; it no longer appears in `todo list`
- An unknown number prints an error and changes nothing

## REQ-4 · Delete a task
- type: functional
- priority: must

As the user I delete a task.

**Acceptance**
- `todo delete 2` removes task 2 permanently
- An unknown number prints an error and changes nothing

## NFR-1 · Tasks survive a restart
- type: non-functional
- priority: must

Tasks are stored in a local JSON file.

**Acceptance**
- After closing and reopening the terminal, `todo list` shows the same open tasks

## CON-1 · Command line only
- type: constraint
- priority: must

The tool runs in a terminal; no GUI or server.

**Acceptance**
- All functions are reachable through the `todo` command
