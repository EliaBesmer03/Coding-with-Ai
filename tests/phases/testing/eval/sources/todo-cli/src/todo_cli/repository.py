import json
from pathlib import Path

from todo_cli.task import Task


# @trace -> class:JsonTaskRepository, UC-1, REQ-1
# @trace -> class:JsonTaskRepository, UC-2, REQ-2
# @trace -> class:JsonTaskRepository, UC-3, REQ-3
# @trace -> class:JsonTaskRepository, UC-4, REQ-4
class JsonTaskRepository:
    def __init__(self, file_path: str | Path | None = None) -> None:
        self.__file_path: str = (
            str(file_path)
            if file_path is not None
            else str(Path.home() / '.todo-cli' / 'tasks.json')
        )

    # @trace -> class:JsonTaskRepository, UC-1, REQ-1
    # @trace -> class:JsonTaskRepository, UC-2, REQ-2
    # @trace -> class:JsonTaskRepository, UC-3, REQ-3
    # @trace -> class:JsonTaskRepository, UC-4, REQ-4
    def load(self) -> list[Task]:
        path = Path(self.__file_path)
        if not path.exists():
            return []

        raw = path.read_text(encoding='utf-8')
        if not raw.strip():
            return []

        records = json.loads(raw)
        tasks: list[Task] = []
        for record in records:
            tasks.append(
                Task(
                    int(record['number']),
                    str(record['title']),
                    bool(record.get('is_done', False)),
                )
            )
        return tasks

    # @trace -> class:JsonTaskRepository, UC-1, REQ-1
    # @trace -> class:JsonTaskRepository, UC-3, REQ-3
    # @trace -> class:JsonTaskRepository, UC-4, REQ-4
    def save(self, tasks: list[Task]) -> None:
        path = Path(self.__file_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        records = [
            {
                'number': task.number,
                'title': task.title,
                'is_done': task.is_done,
            }
            for task in tasks
        ]
        path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
