import hashlib
from datetime import UTC, datetime

from aise.adapters import CodeModel
from aise.adapters.python import PythonAdapter
from aise.phases.codegen import CodePlan
from aise.phases.design.model import DesignModel
from aise.phases.testing import InputFingerprints, TestPlan
from aise.store import Author
from aise.store.requirements import RequirementsDoc
from aise.workflow import ConversationEntry

from ..codegen.conftest import clean_files, todo_plan
from ..design.conftest import REQUIREMENTS, todo_model

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64
DEVELOPER = Author(kind="developer", name="Eli")


def approved_inputs() -> tuple[
    RequirementsDoc,
    DesignModel,
    CodePlan,
    CodeModel,
    InputFingerprints,
]:
    return (
        REQUIREMENTS.model_copy(deep=True),
        todo_model(),
        todo_plan(),
        PythonAdapter().code_model(clean_files()),
        InputFingerprints(
            requirements_sha256=SHA_A,
            design_sha256=SHA_B,
            code_plan_sha256=SHA_C,
            source_sha256=SHA_D,
        ),
    )


def managed_test_bytes() -> dict[str, bytes]:
    return {
        "tests/unit/test_service.py": (
            b"def test_add_task(): pass\n"
            b"def test_complete_task(): pass\n"
            b"def test_response_time(): pass\n"
        )
    }


def valid_plan(expected: InputFingerprints, files: dict[str, bytes] | None = None) -> TestPlan:
    content = files or managed_test_bytes()
    return TestPlan.model_validate(
        {
            "package": "todo",
            "inputs": expected,
            "scenarios": [
                {
                    "id": "TST-1",
                    "title": "Add a task",
                    "level": "unit",
                    "automated": True,
                    "requirements": ["REQ-1"],
                    "acceptance": [{"requirement_id": "REQ-1", "criterion": 1}],
                    "use_cases": ["UC-1"],
                    "design_refs": ["sequence:add-task", "class:TaskService"],
                    "code_targets": [{"path": "src/todo/service.py", "element": "TaskService.add"}],
                    "arrange": ["An empty repository"],
                    "action": "Add a task.",
                    "oracle": {
                        "kind": "state",
                        "expected": "The task is returned and stored.",
                        "sources": [
                            {
                                "kind": "artifact",
                                "ref": "REQ-1",
                                "acceptance": {"requirement_id": "REQ-1", "criterion": 1},
                            }
                        ],
                    },
                    "target_file": "tests/unit/test_service.py",
                    "test_name": "test_add_task",
                },
                {
                    "id": "TST-2",
                    "title": "Complete a task",
                    "level": "unit",
                    "automated": True,
                    "requirements": ["REQ-2"],
                    "acceptance": [{"requirement_id": "REQ-2", "criterion": 1}],
                    "use_cases": ["UC-2"],
                    "design_refs": ["sequence:complete-task", "D-1"],
                    "code_targets": [
                        {"path": "src/todo/service.py", "element": "TaskService.complete"}
                    ],
                    "arrange": ["A stored incomplete task"],
                    "action": "Complete the task.",
                    "oracle": {
                        "kind": "state",
                        "expected": "The selected task is complete.",
                        "sources": [
                            {
                                "kind": "artifact",
                                "ref": "REQ-2",
                                "acceptance": {"requirement_id": "REQ-2", "criterion": 1},
                            }
                        ],
                    },
                    "target_file": "tests/unit/test_service.py",
                    "test_name": "test_complete_task",
                },
                {
                    "id": "TST-3",
                    "title": "Respond within one second",
                    "level": "integration",
                    "automated": True,
                    "requirements": ["NFR-1"],
                    "acceptance": [{"requirement_id": "NFR-1", "criterion": 1}],
                    "code_targets": [{"path": "src/todo/service.py", "element": "TaskService.add"}],
                    "arrange": ["A monotonic clock"],
                    "action": "Measure adding one task.",
                    "oracle": {
                        "kind": "property",
                        "expected": "The operation finishes within one second.",
                        "sources": [{"kind": "artifact", "ref": "NFR-1"}],
                    },
                    "target_file": "tests/unit/test_service.py",
                    "test_name": "test_response_time",
                },
            ],
            "managed_files": [
                {
                    "path": path,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "origin": "generated",
                }
                for path, data in sorted(content.items())
            ],
        }
    )


def developer_entry(content: str = "The timeout must be exactly two seconds.") -> ConversationEntry:
    return ConversationEntry(
        role="user",
        content=content,
        author=DEVELOPER.name,
        at=datetime(2026, 11, 6, 8, 30, tzinfo=UTC),
    )


__all__ = [
    "DEVELOPER",
    "approved_inputs",
    "developer_entry",
    "managed_test_bytes",
    "valid_plan",
]
