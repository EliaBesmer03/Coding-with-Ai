"""One developed project = one workspace = one git repository (see SPEC-artifact-store.md)."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import tomllib
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from aise.store import git
from aise.store.errors import (
    ArtifactFormatError,
    NothingToCommitError,
    RejectedChangeError,
    StoreError,
    UnsafePathError,
    WorkspaceNotFoundError,
)
from aise.store.models import Adoption, ArtifactKind, Author, Commit, FileChange, ProjectInfo
from aise.store.paths import DESIGN_MODEL, classify, resolve, resolve_system
from aise.store.requirements import FILE as REQUIREMENTS_FILE
from aise.store.requirements import RequirementsDoc, parse, render
from aise.store.trace import (
    TraceExtractor,
    TraceIndex,
    TraceIssue,
    TraceRef,
    design_definitions,
    diagram_refs,
    extracted_refs,
    file_level_refs,
    requirement_definitions,
    use_case_definitions,
)

PROJECT_FILE = ".aise/project.toml"
TRACE_CACHE = ".aise/trace.json"
EXPORT_MANIFEST = ".aise/exported-files.txt"
EXPORT_BUNDLE = "history.bundle"
TRACED_KINDS = (ArtifactKind.CODE, ArtifactKind.TEST, ArtifactKind.DEPLOYMENT)
SYSTEM_AUTHOR = Author(kind="agent", name="aise")
SKELETON_DIRS = ("design", "src", "tests", "deploy")
MAX_FILE_BYTES = 1_048_576
MAX_FILES_PER_SAVE = 200
SECRET_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
GITIGNORE = """\
# derived by aise
.aise/trace.json
.aise/logs/
# developer-local deployment values (never committed)
deploy/.env
deploy/config.env
deploy/secrets/
# python
__pycache__/
.pytest_cache/
.venv/
"""


Extractors = Mapping[ArtifactKind, TraceExtractor]


class Workspace:
    def __init__(self, root: Path, info: ProjectInfo, extractors: Extractors | None = None) -> None:
        self.root = root
        self.info = info
        self._extractors = dict(extractors or {})

    @classmethod
    def create(
        cls, root: Path, name: str, description: str, extractors: Extractors | None = None
    ) -> "Workspace":
        if root.exists() and any(root.iterdir()):
            raise StoreError(f"{root} is not empty; refusing to create a workspace there")
        root.mkdir(parents=True, exist_ok=True)
        root = root.resolve()
        info = ProjectInfo(
            name=name, slug=_slugify(name), description=description, created=datetime.now(UTC)
        )
        (root / ".aise").mkdir()
        (root / PROJECT_FILE).write_text(_project_toml(info))
        (root / ".gitignore").write_text(GITIGNORE)
        for directory in SKELETON_DIRS:
            (root / directory).mkdir()
            (root / directory / ".gitkeep").touch()

        git.run_git(root, "init", "--quiet", "-b", "main")
        git.run_git(root, "add", "--all")
        git.commit(root, SYSTEM_AUTHOR, f"Create workspace for {name}")
        return cls(root, info, extractors)

    @classmethod
    def open(cls, root: Path, extractors: Extractors | None = None) -> "Workspace":
        root = root.resolve()
        project_file = root / PROJECT_FILE
        if not (root / ".git").is_dir() or not project_file.is_file():
            raise WorkspaceNotFoundError(f"{root} is not an aise workspace")
        info = ProjectInfo.model_validate(tomllib.loads(project_file.read_text()))
        return cls(root, info, extractors)

    def read(self, path: str) -> str:
        return resolve(self.root, path).read_text()

    def kind_of(self, path: str) -> ArtifactKind:
        return classify(path)

    def files(self, kind: ArtifactKind | None = None) -> list[str]:
        """Artefact files present in the working tree (committed or not, never gitignored)."""
        listed = git.run_git(
            self.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
        )
        result = []
        for path in sorted(set(listed.split("\0")) - {""}):
            if path.endswith(".gitkeep") or not (self.root / path).is_file():
                continue
            try:
                path_kind = classify(path)
            except UnsafePathError:
                continue
            if kind is None or path_kind is kind:
                result.append(path)
        return result

    def trace_index(self) -> TraceIndex:
        """Index of all @trace tags; served from .aise/trace.json while nothing changed."""
        fingerprint = self._fingerprint()
        cache = self.root / TRACE_CACHE
        try:
            cached = json.loads(cache.read_text())
            if cached["fingerprint"] == fingerprint:
                return TraceIndex.model_validate(cached["index"])
        except (OSError, ValueError, KeyError):
            pass
        index = self._build_trace_index()
        cache.write_text(json.dumps({"fingerprint": fingerprint, "index": index.model_dump()}))
        return index

    def _build_trace_index(self) -> TraceIndex:
        refs: list[TraceRef] = []
        issues: list[TraceIssue] = []
        for path in self.files(ArtifactKind.DIAGRAM):
            if not path.endswith(".mmd"):
                continue  # design/design.json: the model; its views carry the tags
            diagram, problems = diagram_refs(path, self.read(path))
            refs += diagram
            issues += problems
        for kind in TRACED_KINDS:
            extractor = self._extractors.get(kind)
            for path in self.files(kind):
                try:
                    text = self.read(path)
                except UnicodeDecodeError:
                    continue  # binary file, cannot carry tags
                if extractor is not None:
                    found, problems = extracted_refs(path, kind, extractor.extract(path, text))
                else:
                    found, problems = file_level_refs(path, kind, text)
                refs += found
                issues += problems

        definitions = use_case_definitions(refs)
        design_model = self.root / DESIGN_MODEL
        if design_model.is_file():
            with contextlib.suppress(OSError, UnicodeDecodeError):
                definitions |= design_definitions(DESIGN_MODEL, design_model.read_text())
        if self.files(ArtifactKind.REQUIREMENTS):
            try:
                self.requirements()
                text = self.read(REQUIREMENTS_FILE)
                definitions |= requirement_definitions(REQUIREMENTS_FILE, text)
            except ArtifactFormatError as exc:
                issues.append(TraceIssue(path=exc.path, line=exc.line, message=str(exc)))
        return TraceIndex(refs=refs, definitions=definitions, issues=issues)

    def save(self, changes: list[FileChange], author: Author, reason: str) -> Commit:
        """Write all changes and commit them once; validates everything before writing."""
        return self._commit(changes, author, reason, resolve)

    def save_system(self, changes: list[FileChange], author: Author, reason: str) -> Commit:
        """Commit workflow state (.aise/workflow.json, .aise/conversations/*.jsonl) only."""
        return self._commit(changes, author, reason, resolve_system)

    def _commit(
        self,
        changes: list[FileChange],
        author: Author,
        reason: str,
        resolver: Callable[[Path, str], Path],
    ) -> Commit:
        targets = self._validate(changes, resolver)
        for change, target in zip(changes, targets, strict=True):
            if change.content is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(change.content)

        paths = [change.path for change in changes]
        git.run_git(self.root, "add", "--all", "--", *paths)
        if not git.run_git(self.root, "diff", "--cached", "--name-only").strip():
            raise NothingToCommitError(f"'{reason}' changes nothing")
        git.commit(self.root, author, reason)
        return self.history(limit=1)[0]

    def requirements(self) -> RequirementsDoc:
        target = resolve(self.root, REQUIREMENTS_FILE)
        if not target.exists():
            return RequirementsDoc(project=self.info.slug, version=0)
        return parse(target.read_text(), REQUIREMENTS_FILE)

    def save_requirements(self, doc: RequirementsDoc, author: Author, reason: str) -> Commit:
        """Write requirements.md as one commit; the version is bumped from the file's."""
        next_version = self.requirements().version + 1
        content = render(doc.model_copy(update={"version": next_version}))
        return self.save([FileChange(path=REQUIREMENTS_FILE, content=content)], author, reason)

    def history(self, path: str | None = None, limit: int = 50) -> list[Commit]:
        return git.log(self.root, path, limit)

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        """True when commit `ancestor` is `descendant` or one of its ancestors."""
        return git.is_ancestor(self.root, ancestor, descendant)

    def diff(self, sha: str) -> str:
        return git.show_patch(self.root, sha)

    def read_at(self, sha: str, path: str) -> str | None:
        """An artefact as it was in commit `sha` (None if it did not exist then)."""
        classify(path)  # same allowlist as read/save
        return git.show_file(self.root, sha, path)

    def uncommitted_changes(self) -> list[str]:
        """Files changed outside aise since the last commit (P7 drift entry point)."""
        return git.changed_paths(self.root)

    def adopt_changes(self, author: Author, reason: str) -> Adoption:
        """Commit hand edits on allowed artefact paths; report everything else."""
        changes: list[FileChange] = []
        ignored: list[str] = []
        for path in self.uncommitted_changes():
            try:
                target = resolve(self.root, path)
            except UnsafePathError:
                ignored.append(path)
                continue
            if not target.exists():
                changes.append(FileChange(path=path, content=None))
                continue
            try:
                changes.append(FileChange(path=path, content=target.read_text()))
            except UnicodeDecodeError:
                ignored.append(path)
        commit = self.save(changes, author, reason) if changes else None
        return Adoption(commit=commit, ignored=ignored)

    def export(self, target: Path) -> None:
        """Copy the committed artefacts to `target` plus `history.bundle` (full git history).

        `target` must be empty or a previous export of this project; only files listed in that
        export's manifest are removed before copying.
        """
        pending = self.uncommitted_changes()
        if pending:
            raise StoreError(f"cannot export with uncommitted changes {pending}; adopt them first")
        target = target.resolve()
        if target.is_relative_to(self.root):
            raise StoreError(f"cannot export into the workspace itself ({target})")
        if target.exists() and any(target.iterdir()):
            self._remove_previous_export(target)
        target.mkdir(parents=True, exist_ok=True)

        exported = []
        for path in sorted(git.committed_files(self.root)):
            source = self.root / path
            if source.is_symlink() or not source.is_file():
                continue
            destination = target / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            exported.append(path)
        git.run_git(self.root, "bundle", "create", "--quiet", str(target / EXPORT_BUNDLE), "--all")
        manifest = [*exported, EXPORT_BUNDLE, EXPORT_MANIFEST]
        (target / EXPORT_MANIFEST).write_text("\n".join(manifest) + "\n")

    def _remove_previous_export(self, target: Path) -> None:
        project_file, manifest = target / PROJECT_FILE, target / EXPORT_MANIFEST
        if not project_file.is_file() or not manifest.is_file():
            raise StoreError(f"{target} is not empty and not a previous aise export")
        previous = tomllib.loads(project_file.read_text()).get("slug")
        if previous != self.info.slug:
            raise StoreError(f"{target} holds the export of '{previous}', not '{self.info.slug}'")

        doomed = []  # validate every entry before deleting anything
        for entry in manifest.read_text().splitlines():
            candidate = target / entry
            parts = entry.split("/")
            if not entry or entry.startswith("/") or ".." in parts or "" in parts:
                raise StoreError(f"export manifest lists an unsafe path: {entry!r}")
            if not candidate.parent.resolve().is_relative_to(target):
                raise StoreError(f"export manifest path leaves the export: {entry!r}")
            doomed.append(candidate)
        for candidate in doomed:
            if candidate.is_symlink() or candidate.is_file():
                candidate.unlink()
        for directory, _, _ in sorted(os.walk(target), key=lambda w: -len(w[0])):
            if Path(directory) != target and not any(Path(directory).iterdir()):
                Path(directory).rmdir()

    def _fingerprint(self) -> str:
        """HEAD + lstat of every changed file + extractor setup; cheap and never follows links."""
        digest = hashlib.sha256(git.run_git(self.root, "rev-parse", "HEAD").encode())
        for path in self.uncommitted_changes():
            digest.update(path.encode())
            try:
                stat = os.lstat(self.root / path)
                digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
            except FileNotFoundError:
                digest.update(b"deleted")
        for kind, extractor in sorted(self._extractors.items()):
            digest.update(f"{kind}={type(extractor).__qualname__}".encode())
        return digest.hexdigest()

    def _validate(
        self, changes: list[FileChange], resolver: Callable[[Path, str], Path]
    ) -> list[Path]:
        if len(changes) > MAX_FILES_PER_SAVE:
            raise RejectedChangeError(f"{len(changes)} files in one save; at most 200 allowed")
        paths = [change.path for change in changes]
        duplicates = sorted({p for p in paths if paths.count(p) > 1})
        if duplicates:
            raise RejectedChangeError(f"paths changed twice in one save: {duplicates}")

        targets = [resolver(self.root, path) for path in paths]
        tracked = git.committed_files(self.root)
        secrets = _secrets_in_environment()
        for change in changes:
            if change.content is None:
                if change.path not in tracked:
                    raise RejectedChangeError(f"cannot delete '{change.path}': not tracked by git")
                continue
            if len(change.content.encode()) > MAX_FILE_BYTES:
                raise RejectedChangeError(f"'{change.path}' is larger than 1 MB")
            for name, value in secrets.items():
                if value in change.content:
                    raise RejectedChangeError(f"'{change.path}' contains the value of ${name}")
        return targets


def developer_author() -> Author:
    name, email = git.global_identity()
    return Author(kind="developer", name=name or "developer", email=email or "developer@aise.local")


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "project"


def _project_toml(info: ProjectInfo) -> str:
    # json.dumps produces valid TOML basic strings for the values we store
    return (
        f"name = {json.dumps(info.name)}\n"
        f"slug = {json.dumps(info.slug)}\n"
        f"description = {json.dumps(info.description)}\n"
        f"created = {info.created.isoformat()}\n"
        f"language = {json.dumps(info.language)}\n"
    )


def _secrets_in_environment() -> dict[str, str]:
    return {
        name: value
        for name, value in os.environ.items()
        if name.upper().endswith(SECRET_ENV_SUFFIXES) and len(value) >= 8
    }
