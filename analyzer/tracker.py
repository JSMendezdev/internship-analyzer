"""Plain-text views of the application tracker: the progress bar and the listing.

No API calls and no new libraries. Output is ordinary text, so tests compare it exactly.
"""

from datetime import date, timedelta
from typing import List, Optional, Set, Tuple

from analyzer.applications import Application, StatusChange
from analyzer.tracker_settings import TrackerSettings

# The five stages drawn on the bar, in order. draft comes before them; rejected, withdrawn
# and no_response are endings, not stages.
STAGES: List[str] = ["submitted", "under_review", "assessment", "interview", "offer"]
ENDED = {"rejected", "withdrawn"}  # these end the bar with an ✕
CLOSED = {"rejected", "withdrawn", "no_response"}  # these go to the archive when it is on

LABELS = {
    "draft": "Draft",
    "submitted": "Submitted",
    "under_review": "Under review",
    "assessment": "Assessment",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected",
    "withdrawn": "Withdrawn",
    "no_response": "No response",
}

# Statuses where you are waiting to hear back; only these can become no_response.
WAITING = {"submitted", "under_review", "assessment", "interview"}

REACHED, NOT_REACHED, STOPPED = "●", "○", "✕"


def reached_stages(app: Application) -> Set[str]:
    """Stages this application has actually been at.

    Taken from its history and current status. Having an application date counts as
    Submitted. Stages in between that never appear were skipped (e.g. no coding test).
    """
    seen = {h.status for h in app.history} | {app.status}
    if app.date_applied:
        seen.add("submitted")
    return seen & set(STAGES)


def progress_bar(app: Application) -> str:
    reached = reached_stages(app)
    if app.status in ENDED:
        if not reached:
            return f"{STOPPED} (not submitted)"
        last = max(STAGES.index(s) for s in reached)
        parts = [f"{REACHED if s in reached else NOT_REACHED} {LABELS[s]}" for s in STAGES[:last]]
        parts.append(f"{STOPPED} {LABELS[STAGES[last]]}")
    else:
        parts = [f"{REACHED if s in reached else NOT_REACHED} {LABELS[s]}" for s in STAGES]
    return " ─ ".join(parts)


def render_entry(number: int, app: Application) -> str:
    title = f"#{number}  {app.company} · {app.role}"
    if app.job_id:
        title += f" · job {app.job_id}"
    checked = app.last_checked.isoformat() if app.last_checked else "never"
    return "\n".join([
        title,
        "    " + progress_bar(app),
        f"    {LABELS[app.status]} · last checked {checked}",
    ])


def render_list(numbered: List[Tuple[int, Application]]) -> str:
    """Entries keep the number of their place in the file, so `update 3 ...` always means the
    same application, even when a filter hides others."""
    return "\n\n".join(render_entry(n, a) for n, a in numbered)


def is_archived(app: Application, settings: TrackerSettings) -> bool:
    """Archived is worked out from the status each time, not stored. So turning the setting
    off brings every archived application straight back to the main list."""
    return settings.archive_closed and app.status in CLOSED


def to_apply_order(numbered: List[Tuple[int, Application]]) -> List[Tuple[int, Application]]:
    """Drafts in the order to work through them: the nearest deadline first, then the ones
    with no deadline in the order they were added."""
    drafts = [(n, a) for n, a in numbered if a.status == "draft"]
    return sorted(drafts, key=lambda pair: (pair[1].deadline is None, pair[1].deadline or date.max, pair[0]))


def deadline_note(app: Application, today: date) -> Optional[Tuple[str, str]]:
    """What to say about a draft's deadline, and how urgent it is: ("5 days left", "soon").
    Urgency is late, soon (a week or less) or ok. None when there is nothing to say."""
    if app.status != "draft" or app.deadline is None:
        return None
    days = (app.deadline - today).days
    when = app.deadline.isoformat()
    if days < 0:
        return f"Deadline passed ({when})", "late"
    if days == 0:
        return f"Due today ({when})", "soon"
    words = "1 day left" if days == 1 else f"{days} days left"
    return f"Apply by {when} · {words}", "soon" if days <= 7 else "ok"


def last_update(app: Application) -> Optional[date]:
    """When the status last changed: the newest history date, else the application date.
    Checking a portal and finding nothing new does not count as an update."""
    dates = [h.date for h in app.history]
    if app.date_applied:
        dates.append(app.date_applied)
    return max(dates) if dates else None


def apply_no_response_rule(
    apps: List[Application], settings: TrackerSettings, today: date
) -> List[Tuple[int, Application, date]]:
    """Mark waiting applications no_response when their status has not changed for
    no_response_weeks weeks. Returns what changed as (number, application, last update)."""
    if not settings.no_response_rule:
        return []
    limit = timedelta(weeks=settings.no_response_weeks)
    changed = []
    for number, app in enumerate(apps, start=1):
        since = last_update(app)
        if app.status in WAITING and since is not None and today - since >= limit:
            app.status = "no_response"
            app.history.append(StatusChange(status="no_response", date=today))
            changed.append((number, app, since))
    return changed
