from aise.phases.codegen import CodePlan
from tests.phases.design.conftest import REQUIREMENTS, todo_model


def todo_plan() -> CodePlan:
    return CodePlan.model_validate(
        {
            "package": "todo",
            "project_name": "todo",
            "runtime": {"entrypoint": ["python", "-m", "todo.cli"]},
            "script_name": "todo",
            "script_callable": "todo.cli:main",
            "units": [
                {
                    "component": "Storage",
                    "files": [
                        {
                            "path": "src/todo/__init__.py",
                            "component": "Storage",
                            "purpose": "Package root",
                            "kind": "python",
                        },
                        {
                            "path": "src/todo/domain.py",
                            "component": "Storage",
                            "purpose": "Task entity",
                            "kind": "python",
                            "design_elements": ["class:Task"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                        {
                            "path": "src/todo/repository.py",
                            "component": "Storage",
                            "purpose": "Task persistence boundary",
                            "kind": "python",
                            "design_elements": ["class:TaskRepository"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                    ],
                },
                {
                    "component": "TodoCli",
                    "depends_on": ["Storage"],
                    "files": [
                        {
                            "path": "src/todo/service.py",
                            "component": "TodoCli",
                            "purpose": "Task application service",
                            "kind": "python",
                            "design_elements": ["class:TaskService"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                        {
                            "path": "src/todo/cli.py",
                            "component": "TodoCli",
                            "purpose": "Thin command-line entrypoint",
                            "kind": "python",
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                    ],
                },
            ],
        }
    )


__all__ = ["REQUIREMENTS", "todo_model", "todo_plan"]
