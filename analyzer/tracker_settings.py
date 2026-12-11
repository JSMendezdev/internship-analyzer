"""Tracker settings: asked once, then kept in tracker_settings.yaml (git-ignored).

Change them any time by editing that file, or delete it to be asked again.
"""

from pathlib import Path
from typing import Callable, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from analyzer.applications import ApplicationsError


class TrackerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typo in a setting name is an error, not ignored

    # Move rejected, withdrawn and no-response applications off the main list into the archive
    # view. Nothing is ever deleted.
    archive_closed: bool = False
    # Under the main list, say how many applications are in the archive.
    show_archived_count: bool = True
    # Mark an application no_response after this many weeks with no status update.
    no_response_rule: bool = False
    no_response_weeks: int = Field(default=6, ge=1)


TEMPLATE = """\
# Application tracker settings. Edit freely, or delete this file to be asked again.

# Move rejected, withdrawn and no-response applications off the main list into
# the archive view (python -m analyzer.track list --archived). Nothing is deleted.
archive_closed: {archive_closed}

# Under the main list, show how many applications are archived.
show_archived_count: {show_archived_count}

# Mark an application no_response when its status has not changed for
# no_response_weeks weeks (only while submitted, under review, assessment or interview).
no_response_rule: {no_response_rule}
no_response_weeks: {no_response_weeks}
"""


def save_settings(path: Union[str, Path], s: TrackerSettings) -> None:
    values = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in s.model_dump().items()}
    Path(path).write_text(TEMPLATE.format(**values))


def _yes_no(ask: Callable[[str], str], question: str, default: bool) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        answer = ask(f"{question} {hint} ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def _weeks(ask: Callable[[str], str], default: int) -> int:
    while True:
        answer = ask(f"After how many weeks? [{default}] ").strip()
        if not answer:
            return default
        if answer.isdigit() and int(answer) >= 1:
            return int(answer)


def ask_settings(ask: Callable[[str], str]) -> TrackerSettings:
    d = TrackerSettings()
    archive = _yes_no(
        ask, "When an application is rejected or withdrawn, move it off your main list into an "
        "archive? Nothing is deleted.", d.archive_closed,
    )
    count = _yes_no(ask, "Show a count of archived applications under the main list?",
                    d.show_archived_count) if archive else d.show_archived_count
    rule = _yes_no(ask, "Mark an application 'no response' after some weeks with no update?",
                   d.no_response_rule)
    weeks = _weeks(ask, d.no_response_weeks) if rule else d.no_response_weeks
    return TrackerSettings(archive_closed=archive, show_archived_count=count,
                           no_response_rule=rule, no_response_weeks=weeks)


def load_or_create_settings(
    path: Union[str, Path], ask: Optional[Callable[[str], str]] = None
) -> TrackerSettings:
    """Read the settings file. If it does not exist yet, ask the questions once (when someone
    is at the keyboard) or use the defaults, and save the answers."""
    path = Path(path)
    if path.exists():
        data = yaml.safe_load(path.read_text()) or {}
        if not isinstance(data, dict):
            raise ApplicationsError(f"{path}: expected settings as 'name: value' lines")
        try:
            return TrackerSettings.model_validate(data)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise ApplicationsError(f"{path} has problems: {problems}")
    if ask is not None:
        print("First run: a few quick questions about how the tracker lists applications.")
        settings = ask_settings(ask)
    else:
        settings = TrackerSettings()
    save_settings(path, settings)
    print(f"Saved settings to {path}; edit that file to change them.")
    return settings
