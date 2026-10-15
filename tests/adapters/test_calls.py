from aise.adapters import CodeModel, Function
from aise.adapters.python import PythonAdapter


def function(model: CodeModel, module: str, qualname: str) -> Function:
    found = next(m for m in model.modules if m.name == module)
    candidates = [*found.functions, *(f for c in found.classes for f in c.methods)]
    return next(f for f in candidates if f.qualname == qualname)


def targets(fn: Function) -> list[str | None]:
    return [call.target for call in fn.calls]


def test_complete_resolves_the_sequence_it_illustrates(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    complete = function(model, "todo.service", "TaskService.complete")

    assert [(c.expression, c.target, c.line) for c in complete.calls] == [
        ("self.repo.get(task_id)", "todo.repository.TaskRepository.get", 37),
        ("KeyError(task_id)", None, 39),
        ("task.complete()", "todo.model.Task.complete", 40),
        ("_audit(task)", "todo.service._audit", 41),
    ]


def test_add_resolves_constructor_attribute_and_module_calls(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    add = function(model, "todo.service", "TaskService.add")

    assert targets(add) == [
        None,  # title.strip()
        None,  # ValueError(...)
        "todo.model.Task.__init__",  # Task(title)
        "todo.repository.TaskRepository.save",  # self.repo.save(task)
        None,  # self.history.append(task): a list, not a project class
        None,  # log.info(...)
        "todo.util.slug",  # util.slug(title)
    ]


def test_imported_function_and_local_import_resolve(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    assert targets(function(model, "todo.service", "TaskService.normalise")) == ["todo.util.slug"]
    assert targets(function(model, "todo.service", "create_service")) == [
        "todo.service.TaskService.__init__",
        "todo.repository.InMemoryTaskRepository.__init__",
    ]


def test_return_types_type_local_variables_across_modules(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    main = function(model, "todo.cli", "main")

    assert targets(main) == [
        "todo.service.create_service",
        "todo.service.TaskService.add",
        None,  # print(...)
    ]


def test_inherited_methods_resolve_to_the_defining_class() -> None:
    files = {
        "src/zoo/animals.py": (
            "class Animal:\n"
            "    def speak(self) -> str: ...\n"
            "class Dog(Animal):\n"
            "    def fetch(self) -> None:\n"
            "        self.speak()\n"
        )
    }

    model = PythonAdapter().code_model(files)

    assert targets(function(model, "zoo.animals", "Dog.fetch")) == ["zoo.animals.Animal.speak"]


def test_unresolvable_calls_keep_their_source_text() -> None:
    files = {
        "src/app/dyn.py": (
            "class Box:\n"
            "    def open(self) -> None: ...\n"
            "def use(obj, name: str) -> None:\n"
            "    print(name)\n"
            "    getattr(obj, name)()\n"
            "    thing = make()\n"
            "    thing.open()\n"
            "    obj.open()\n"
            "    Box().close()\n"
        )
    }

    use = function(PythonAdapter().code_model(files), "app.dyn", "use")

    assert [(c.expression, c.target) for c in use.calls] == [
        ("print(name)", None),
        ("getattr(obj, name)()", None),
        ("getattr(obj, name)", None),
        ("make()", None),
        ("thing.open()", None),
        ("obj.open()", None),
        ("Box().close()", None),  # Box has no close()
        ("Box()", "app.dyn.Box.__init__"),
    ]


def test_annotated_locals_and_class_method_calls_resolve() -> None:
    files = {
        "src/app/svc.py": (
            "class Repo:\n"
            "    @classmethod\n"
            "    def default(cls) -> 'Repo': ...\n"
            "    def load(self) -> None: ...\n"
            "def run() -> None:\n"
            "    repo: Repo = Repo.default()\n"
            "    repo.load()\n"
        )
    }

    run = function(PythonAdapter().code_model(files), "app.svc", "run")

    assert targets(run) == ["app.svc.Repo.default", "app.svc.Repo.load"]
