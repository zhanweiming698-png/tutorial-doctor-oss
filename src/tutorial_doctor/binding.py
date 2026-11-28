"""Repository fingerprints for approval and writeback."""

import hashlib
import os
import sqlite3
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


class JobError(ValueError):
    def __init__(self, message: str, code: int = 4) -> None:
        super().__init__(message)
        self.code = code


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked_path(repo: Path, relative: str) -> Path:
    path = repo / relative
    if not path.is_relative_to(repo) or path == repo or ".." in path.parts:
        raise JobError("path outside repository")
    if any(part.casefold() == ".git" for part in path.relative_to(repo).parts):
        raise JobError("Git metadata path")
    if os.name == "nt" and any(
        ":" in part or part.endswith((".", " ")) or Path(part).is_reserved()
        for part in path.relative_to(repo).parts
    ):
        raise JobError("unsupported Windows path")
    for component in (path, *path.parents):
        if component == repo.parent:
            break
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise JobError("linked repository path")
    return path


def repo_hash(
    repo: Path, original: tuple[str, str] | None = None, temporary: Path | None = None,
) -> str:
    def git(*args: str) -> bytes:
        try:
            return subprocess.run(
                ["git", "-C", str(repo), *args], check=True, capture_output=True, timeout=20,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise JobError("cannot fingerprint Git working tree") from exc

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip())).resolve() != repo:
        raise JobError("repository must be the Git working tree root")
    fingerprint = hashlib.sha256(git("rev-parse", "--verify", "HEAD"))
    paths = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0")
    for raw in sorted(set(paths) - {b""}):
        name = os.fsdecode(raw)
        path = checked_path(repo, name)
        if path == temporary:
            continue
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise JobError("unsupported working tree entry")
            with path.open("rb") as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            value = "-"
        if original is not None and os.path.normcase(name) == os.path.normcase(original[0]):
            value = original[1]
        fingerprint.update(raw + b"\0" + value.encode("ascii") + b"\0")
    return fingerprint.hexdigest()

@contextmanager
def job_lock(checkpoint: Path, key: str) -> Iterator[None]:
    lock_path = checkpoint.with_name(f"{checkpoint.name}.{key}.sqlite")
    with closing(sqlite3.connect(lock_path, timeout=0)) as connection:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise JobError("job or document is locked") from exc
        yield


@contextmanager
def path_lock(kind: str, target: Path) -> Iterator[None]:
    directory = Path(tempfile.gettempdir()) / "tutorial-doctor-s06"
    directory.mkdir(mode=0o700, exist_ok=True)
    key = digest(os.fsencode(os.path.normcase(str(target))))
    with job_lock(directory / kind, key):
        yield


def replace_document(
    repo: Path, relative: str, original_hash: str, snapshot: str, replacement: bytes,
) -> None:
    target = checked_path(repo, relative)
    mode = stat.S_IMODE(target.lstat().st_mode)
    if os.name == "nt" and not mode & stat.S_IWRITE:
        raise PermissionError("document is read-only")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(replacement)
            stream.flush()
            os.chmod(temporary, mode)
            os.fsync(stream.fileno())
        if repo_hash(repo, temporary=temporary) != snapshot:
            raise JobError("repository changed before replace")
        if document_hash(checked_path(repo, relative)) != original_hash:
            raise JobError("document changed before replace")
        os.replace(temporary, target)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def document_hash(target: Path) -> str:
    if not stat.S_ISREG(target.lstat().st_mode):
        raise JobError("expected a regular document")
    with target.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
