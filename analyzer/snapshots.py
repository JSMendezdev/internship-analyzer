"""Save exact copies of the résumé and posting for an application, and check them later.

Copies live in application_files/ next to applications.yaml (git-ignored: résumés hold
personal details). Each copy is named by its SHA-256 fingerprint:
  - a later edit to your original file can't change what is on record;
  - two different files can never overwrite each other;
  - the same résumé sent to several jobs is stored once.
"""

import hashlib
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Literal

from analyzer.applications import FileSnapshot
from analyzer.documents import DOCUMENT_SUFFIXES

MAX_SNAPSHOT_BYTES = 5_000_000  # a résumé is ~100 KB and a printed posting ~1 MB
Kind = Literal["resumes", "postings"]


class SnapshotError(Exception):
    """A file that can't be saved or a saved copy that can't be trusted, worded for the user."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_snapshot(src: Path, store: Path, kind: Kind, today: date) -> FileSnapshot:
    """Copy `src` into store/kind/ and return its record. Refuses links, non-regular files,
    unsupported types and files over MAX_SNAPSHOT_BYTES (the same checks as posting files)."""
    if src.is_symlink():
        raise SnapshotError(f"{src}: is a symbolic link; give the real file")
    if not src.exists():
        raise SnapshotError(f"{src}: file not found")
    if not src.is_file():
        raise SnapshotError(f"{src}: not a regular file")
    if src.suffix.lower() not in DOCUMENT_SUFFIXES:
        raise SnapshotError(f"{src.name}: use a PDF, .txt or .md file")
    size = src.stat().st_size
    if size > MAX_SNAPSHOT_BYTES:
        raise SnapshotError(f"{src.name}: {size:,} bytes; the limit is {MAX_SNAPSHOT_BYTES:,}")
    data = src.read_bytes()
    if len(data) > MAX_SNAPSHOT_BYTES:  # the file grew after the check
        raise SnapshotError(f"{src.name}: larger than {MAX_SNAPSHOT_BYTES:,} bytes")

    digest = _sha256(data)
    folder = store / kind
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = folder / f"{digest}{src.suffix.lower()}"
    if not (dest.is_file() and not dest.is_symlink() and _sha256(dest.read_bytes()) == digest):
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".saving-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o600)  # only you can read it
            os.replace(tmp, dest)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    return FileSnapshot(
        original=str(src.resolve()), stored=f"{kind}/{dest.name}", sha256=digest,
        size=len(data), saved_on=today,
    )


def snapshot_path(snap: FileSnapshot, store: Path) -> Path:
    """Where the saved copy is. Refuses a `stored` value that points outside the snapshot
    folder (applications.yaml is hand-editable, so it is not trusted blindly)."""
    root = store.resolve()
    path = (store / snap.stored)
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise SnapshotError(f"saved copy {snap.stored!r} is outside {store}; not reading it")
    return path


def read_snapshot(snap: FileSnapshot, store: Path) -> Path:
    """Return the saved copy's path after checking it is still exactly what was saved."""
    path = snapshot_path(snap, store)
    if not path.is_file():
        raise SnapshotError(f"saved copy {snap.stored} is missing from {store}")
    if _sha256(path.read_bytes()) != snap.sha256:
        raise SnapshotError(f"saved copy {snap.stored} has been altered since it was saved")
    return path


def saved_copy_state(snap: FileSnapshot, store: Path) -> str:
    try:
        read_snapshot(snap, store)
        return "intact"
    except SnapshotError as exc:
        return str(exc)


def original_state(snap: FileSnapshot) -> Literal["unchanged", "changed", "not found"]:
    """Compare the original file (where it was when saved) with the saved copy."""
    path = Path(snap.original)
    if not path.is_file() or path.is_symlink():
        return "not found"
    if path.stat().st_size != snap.size:
        return "changed"
    return "unchanged" if _sha256(path.read_bytes()) == snap.sha256 else "changed"
