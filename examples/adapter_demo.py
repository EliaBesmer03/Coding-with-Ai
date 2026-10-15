"""python-adapter in action on the todo fixture: structure, traces, and (with Docker) tests.

Run from the project root:  uv run python examples/adapter_demo.py
The test part needs Docker Desktop; without it the script says so and skips that part.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path

from aise.adapters import TestReport
from aise.adapters.python import PythonAdapter
from aise.adapters.sandbox import SandboxUnavailableError

FIXTURE = Path(__file__).parents[1] / "tests" / "adapters" / "fixtures" / "todo"


def show_structure(adapter: PythonAdapter, files: dict[str, str]) -> None:
    model = adapter.code_model(files)
    print("classes:")
    for cls in model.classes():
        methods = ", ".join(m.name for m in cls.methods)
        print(f"  {cls.qualname:<40} attributes={len(cls.attributes)}  methods=[{methods}]")
    print("relations:")
    for r in model.relations:
        many = f" [{r.multiplicity}]" if r.multiplicity else ""
        source, target = r.source.split(".")[-1], r.target.split(".")[-1]
        print(f"  {r.kind:<12} {source} -> {target}{many}  ({r.via})")
    complete = next(
        m for c in model.classes() for m in c.methods if m.qualname == "TaskService.complete"
    )
    print("calls in TaskService.complete:")
    for call in complete.calls:
        print(f"  line {call.line}: {call.expression:<26} -> {call.target}")


def show_traces(adapter: PythonAdapter, files: dict[str, str]) -> None:
    print("@trace tags:")
    for path in ("src/todo/service.py", "tests/test_service.py"):
        for element, line, ids in adapter.extract(path, files[path]):
            print(f"  {path}:{line}  {element} -> {', '.join(ids)}")


def summary(label: str, report: TestReport) -> None:
    passed = sum(t.outcome == "passed" for t in report.tests)
    print(
        f"{label}: {report.status} ({passed}/{len(report.tests)} passed, {report.duration_s:.1f}s)"
    )
    for test in report.failed():
        print(f"  FAILED {test.nodeid}\n    {(test.message or '').splitlines()[0]}")


async def show_tests(adapter: PythonAdapter) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "todo"
        shutil.copytree(FIXTURE, root)
        try:
            summary("tests (original)", await adapter.run_tests(root))
        except SandboxUnavailableError as exc:
            print(f"tests skipped: {exc}")
            return
        util = root / "src/todo/util.py"
        util.write_text(util.read_text().replace('"-".join', '"_".join'))  # inject a bug
        summary("tests (injected bug in util.slug)", await adapter.run_tests(root))


def main() -> None:
    adapter = PythonAdapter()
    files = {
        p.relative_to(FIXTURE).as_posix(): p.read_text()
        for p in sorted(FIXTURE.rglob("*.py"))
        if "__pycache__" not in p.parts
    }
    show_structure(adapter, files)
    show_traces(adapter, files)
    asyncio.run(show_tests(adapter))


if __name__ == "__main__":
    main()
