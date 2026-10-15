class StoreError(Exception):
    """Base class for all artifact-store errors."""


class WorkspaceNotFoundError(StoreError):
    pass


class UnsafePathError(StoreError):
    pass


class NothingToCommitError(StoreError):
    pass


class GitError(StoreError):
    def __init__(self, args: list[str], stderr: str) -> None:
        self.git_args = args
        self.stderr = stderr
        super().__init__(f"git {' '.join(args)} failed: {stderr.strip()}")


class ArtifactFormatError(StoreError):
    def __init__(self, path: str, line: int, message: str) -> None:
        self.path = path
        self.line = line
        super().__init__(f"{path}:{line}: {message}")


class RejectedChangeError(StoreError):
    """A change was refused (size, count, secret, untracked delete); nothing was written."""
