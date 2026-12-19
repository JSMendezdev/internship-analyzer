"""Application records: the data shape, and loading/saving the applications file.

The real file (applications.yaml) is git-ignored, like .env: it shows where you applied and
what happened. Only the fictional applications.example.yaml is committed.
"""

import os
import tempfile
from datetime import date
from pathlib import Path
from typing import List, Literal, Optional, Union, get_args

import yaml
from pydantic import BaseModel, ValidationError

AppStatus = Literal[
    "draft",
    "submitted",
    "under_review",
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
    "no_response",
]
STATUSES: List[str] = list(get_args(AppStatus))


class ApplicationsError(Exception):
    """A problem with the applications file, worded for the user."""


class StatusChange(BaseModel):
    """One step in an application's history: the status it moved to, and when."""

    status: AppStatus
    date: date


class FileSnapshot(BaseModel):
    """A saved copy of a file sent with (or for) an application.

    `stored` is relative to the snapshot folder (application_files/), e.g. "resumes/<sha256>.pdf".
    The copy is named by its SHA-256 fingerprint, so it can never be overwritten by a different
    file, and the same résumé sent to several jobs is stored once.
    """

    original: str  # where the file was when it was saved
    stored: str
    sha256: str
    size: int
    saved_on: date


class Application(BaseModel):
    company: str
    role: str
    status: AppStatus
    job_id: Optional[str] = None
    link: Optional[str] = None
    date_applied: Optional[date] = None
    deadline: Optional[date] = None  # the posting's apply-by date, if it has one
    last_checked: Optional[date] = None
    notes: Optional[str] = None
    resume_sent: Optional[str] = None
    report: Optional[str] = None  # path to this posting's analyzer report, e.g. output/acme.json
    resume_file: Optional[FileSnapshot] = None  # saved copy of the exact résumé sent
    posting_file: Optional[FileSnapshot] = None  # saved copy of the posting as it was
    # Every status the application has had, oldest first. The progress bar uses it to tell
    # a stage that was reached from one that was skipped.
    history: List[StatusChange] = []


def _explain(index: int, entry: object, exc: ValidationError) -> str:
    name = entry.get("company", "?") if isinstance(entry, dict) else "?"
    problems = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"])
        if err["type"] == "literal_error":
            problems.append(f"{field}: unknown status {err['input']!r}; allowed: {', '.join(STATUSES)}")
        elif err["type"] == "missing":
            problems.append(f"{field}: required but missing")
        else:
            problems.append(f"{field}: {err['msg']}")
    return f"entry {index + 1} ({name}): " + "; ".join(problems)


def load_applications(path: Union[str, Path]) -> List[Application]:
    """Read the applications file. A missing file means no applications yet."""
    path = Path(path)
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text())
    if data is None:
        return []
    if not isinstance(data, dict):
        raise ApplicationsError(f"{path}: expected a top-level 'applications:' list")
    entries = data.get("applications") or []
    if not isinstance(entries, list):
        raise ApplicationsError(f"{path}: 'applications' must be a list")
    apps: List[Application] = []
    errors: List[str] = []
    for i, entry in enumerate(entries):
        try:
            apps.append(Application.model_validate(entry))
        except ValidationError as exc:
            errors.append(_explain(i, entry, exc))
    if errors:
        raise ApplicationsError(f"{path} has problems:\n  " + "\n  ".join(errors))
    return apps


class _NoAliasDumper(yaml.SafeDumper):
    """Writes repeated values out in full. The default dumper turns a date used twice into
    `&id001` ... `*id001` markers, which are valid YAML but confusing to edit by hand."""

    def ignore_aliases(self, data):
        return True


def find_duplicate(apps: List[Application], company: str, role: str,
                   job_id: Optional[str]) -> Optional[int]:
    """The 1-based number of an application that looks like the same one, or None.

    With a job ID, the same company and job ID is a duplicate (roles get renamed, IDs don't).
    Without one, the same company and role is.
    """
    def same(a: str, b: str) -> bool:
        return " ".join(a.lower().split()) == " ".join(b.lower().split())

    for n, app in enumerate(apps, start=1):
        if not same(app.company, company):
            continue
        if job_id and app.job_id:
            if same(app.job_id, job_id):
                return n
        elif same(app.role, role):
            return n
    return None


def save_applications(path: Union[str, Path], apps: List[Application]) -> None:
    """Write all applications. Writes a temporary file first and then swaps it in, so a crash
    halfway through cannot leave a half-written applications file."""
    path = Path(path)
    data = {"applications": [a.model_dump(exclude_none=True) for a in apps]}
    text = yaml.dump(data, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".applications-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
