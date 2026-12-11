"""Application status tracker: record applications by hand and list their progress.

Usage:
  python -m analyzer.track add --company NAME --role ROLE [--status submitted] [--job-id ID]
                               [--link URL] [--applied YYYY-MM-DD] [--resume FILE]
                               [--report PATH] [--notes TEXT]
                               [--posting FILE] [--allow-duplicate]
  python -m analyzer.track update NUMBER STATUS [--note TEXT]
  python -m analyzer.track list [--status STATUS ...] [--archived]
  python -m analyzer.track attach NUMBER [--resume FILE] [--posting FILE]
  python -m analyzer.track show NUMBER
  python -m analyzer.track why NUMBER

--resume and --posting save an exact copy of the file in application_files/ (git-ignored),
so you can always see what you sent, even after editing the original.

Settings (archive, no-response rule) are asked once and kept in tracker_settings.yaml.

No employer-portal logins: you type in what you saw. Only `why` makes API calls.
"""

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional

from analyzer.applications import (
    STATUSES, Application, ApplicationsError, FileSnapshot, StatusChange, find_duplicate,
    load_applications, save_applications,
)
from analyzer.documents import DocumentError
from analyzer.llm import LLMError, parse_structured, redact_secrets
from analyzer.snapshots import SnapshotError, original_state, save_snapshot, saved_copy_state
from analyzer.tracker import LABELS, apply_no_response_rule, is_archived, progress_bar, render_list
from analyzer.tracker_settings import TrackerSettings, load_or_create_settings
from analyzer.why import build_why_report, render_why

STORE_NAME = "application_files"


def _store(args: argparse.Namespace) -> Path:
    """Saved copies live next to the applications file."""
    return args.file.parent / STORE_NAME


def _get(apps: List[Application], number: int) -> Optional[Application]:
    if not 1 <= number <= len(apps):
        print(f"No application #{number}; there are {len(apps)}.", file=sys.stderr)
        return None
    return apps[number - 1]


def _attach_files(app: Application, args: argparse.Namespace, today: date) -> List[str]:
    """Save --resume / --posting copies onto `app`. Returns lines describing what was saved.
    A --resume that isn't an existing file is kept as a name only, as before."""
    said = []
    resume = getattr(args, "resume", None)
    if resume:
        path = Path(resume)
        if path.exists() or path.is_symlink():
            app.resume_file = save_snapshot(path, _store(args), "resumes", today)
            app.resume_sent = path.name
            said.append(f"Saved a copy of the résumé: {path.name}")
        else:
            app.resume_sent = resume
            said.append(f"Résumé {resume!r} not found; recorded the name only.")
    posting = getattr(args, "posting", None)
    if posting:
        app.posting_file = save_snapshot(Path(posting), _store(args), "postings", today)
        said.append(f"Saved a copy of the posting: {Path(posting).name}")
    return said


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date in YYYY-MM-DD form: {text!r}")


def cmd_add(args: argparse.Namespace, settings: TrackerSettings, today: date) -> int:
    apps = load_applications(args.file)
    dup = find_duplicate(apps, args.company, args.role, args.job_id)
    if dup and not args.allow_duplicate:
        old = apps[dup - 1]
        print(f"Already recorded as #{dup}: {old.company} · {old.role}"
              f"{f' (job ID {old.job_id})' if old.job_id else ''}. Nothing added.\n"
              f"To change it: python -m analyzer.track update {dup} STATUS\n"
              "If this really is a separate application, add --allow-duplicate.", file=sys.stderr)
        return 1
    applied = args.applied
    if applied is None and args.status != "draft":
        applied = today
    app = Application(
        company=args.company, role=args.role, status=args.status, job_id=args.job_id,
        link=args.link, date_applied=applied, last_checked=today, notes=args.notes,
        report=args.report,
        history=[StatusChange(status=args.status, date=applied or today)],
    )
    said = _attach_files(app, args, today)  # before saving, so a refused file adds nothing
    apps.append(app)
    save_applications(args.file, apps)
    print(f"Added #{len(apps)}: {app.company} · {app.role} ({LABELS[app.status]})")
    for line in said:
        print(f"  {line}")
    return 0


def cmd_update(args: argparse.Namespace, settings: TrackerSettings, today: date) -> int:
    apps = load_applications(args.file)
    if not 1 <= args.number <= len(apps):
        print(f"No application #{args.number}; there are {len(apps)}.", file=sys.stderr)
        return 1
    app = apps[args.number - 1]
    old = app.status
    if args.status != old:
        app.status = args.status
        app.history.append(StatusChange(status=args.status, date=today))
    app.last_checked = today
    if args.note:
        line = f"{today.isoformat()}: {args.note}"
        app.notes = f"{app.notes}\n{line}" if app.notes else line
    save_applications(args.file, apps)
    change = f"{LABELS[old]} → {LABELS[app.status]}" if app.status != old else f"still {LABELS[old]}"
    print(f"Updated #{args.number}: {app.company} · {app.role} ({change}, checked {today.isoformat()})")
    return 0


def cmd_list(args: argparse.Namespace, settings: TrackerSettings, today: date) -> int:
    apps = load_applications(args.file)
    if not apps:
        print("No applications yet. Add one with: python -m analyzer.track add --company ... --role ...")
        return 0
    changed = apply_no_response_rule(apps, settings, today)
    if changed:
        save_applications(args.file, apps)
        weeks = settings.no_response_weeks
        for n, a, since in changed:
            print(f"Marked #{n} {a.company} · {a.role} as No response "
                  f"(no update since {since.isoformat()}, {weeks}+ weeks).")
        print()
    numbered = list(enumerate(apps, start=1))
    if args.status:
        # Asking for a status by name shows every match, archived or not.
        numbered = [(n, a) for n, a in numbered if a.status in args.status]
        if args.archived:
            numbered = [(n, a) for n, a in numbered if is_archived(a, settings)]
        if not numbered:
            print(f"No applications with status {' or '.join(args.status)}.")
            return 0
        print(render_list(numbered))
        return 0
    if args.archived:
        numbered = [(n, a) for n, a in numbered if is_archived(a, settings)]
        if not numbered:
            off = "" if settings.archive_closed else " (archiving is off in your settings)"
            print(f"No archived applications{off}.")
            return 0
        print(render_list(numbered))
        return 0
    shown = [(n, a) for n, a in numbered if not is_archived(a, settings)]
    hidden = len(numbered) - len(shown)
    print(render_list(shown) if shown else "No active applications.")
    if hidden and settings.show_archived_count:
        print(f"\n{hidden} archived (rejected, withdrawn or no response). "
              "See them with: python -m analyzer.track list --archived")
    return 0


def cmd_attach(args: argparse.Namespace, settings: TrackerSettings, today: date) -> int:
    if not (args.resume or args.posting):
        print("Give --resume FILE, --posting FILE, or both.", file=sys.stderr)
        return 1
    apps = load_applications(args.file)
    app = _get(apps, args.number)
    if app is None:
        return 1
    replaced = [n for n, new, old in (("résumé", args.resume, app.resume_file),
                                      ("posting", args.posting, app.posting_file)) if new and old]
    said = _attach_files(app, args, today)
    save_applications(args.file, apps)
    print(f"Updated #{args.number}: {app.company} · {app.role}")
    for line in said:
        print(f"  {line}")
    for name in replaced:
        print(f"  Note: this replaced the {name} recorded before. Older saved copies stay in {STORE_NAME}/.")
    return 0


def _describe_file(label: str, snap: Optional[FileSnapshot], store: Path) -> List[str]:
    if snap is None:
        return [f"  {label}: none saved"]
    saved = saved_copy_state(snap, store)
    original = original_state(snap)
    original_note = {
        "unchanged": "unchanged since saved",
        "changed": "CHANGED since saved; the saved copy is what was on record",
        "not found": "no longer at that location",
    }[original]
    return [
        f"  {label}: {Path(snap.original).name} (saved {snap.saved_on.isoformat()}, {snap.size:,} bytes)",
        f"    saved copy: {store / snap.stored} ({saved})",
        f"    original: {snap.original} ({original_note})",
    ]


def cmd_show(args: argparse.Namespace, settings: TrackerSettings, today: date) -> int:
    apps = load_applications(args.file)
    app = _get(apps, args.number)
    if app is None:
        return 1
    store = _store(args)
    lines = [f"#{args.number}  {app.company} · {app.role}", f"  {progress_bar(app)}  {LABELS[app.status]}"]
    for label, value in (("Job ID", app.job_id), ("Link", app.link),
                         ("Applied", app.date_applied and app.date_applied.isoformat()),
                         ("Last checked", app.last_checked and app.last_checked.isoformat()),
                         ("Report", app.report)):
        if value:
            lines.append(f"  {label}: {value}")
    if app.resume_sent and app.resume_file is None:
        lines.append(f"  Résumé sent (name only): {app.resume_sent}")
    lines += _describe_file("Résumé", app.resume_file, store)
    lines += _describe_file("Posting", app.posting_file, store)
    if app.notes:
        lines.append("  Notes:")
        lines.extend(f"    {n}" for n in app.notes.splitlines())
    print("\n".join(lines))
    return 0


def cmd_why(args: argparse.Namespace, settings: TrackerSettings, today: date,
            llm_call: Callable = parse_structured) -> int:
    apps = load_applications(args.file)
    app = _get(apps, args.number)
    if app is None:
        return 1
    store = _store(args)
    report = build_why_report(app, store, store / "cache", llm_call)
    print(render_why(report, args.number))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Application status tracker")
    parser.add_argument("--file", type=Path, default=Path("applications.yaml"))
    parser.add_argument("--settings", type=Path, default=Path("tracker_settings.yaml"))
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="record a new application")
    add.add_argument("--company", required=True)
    add.add_argument("--role", required=True)
    add.add_argument("--status", choices=STATUSES, default="submitted")
    add.add_argument("--job-id")
    add.add_argument("--link")
    add.add_argument("--applied", type=_iso_date, help="date applied (default: today, unless draft)")
    add.add_argument("--resume", help="résumé file you sent (an exact copy is saved)")
    add.add_argument("--posting", help="the posting as PDF, .txt or .md (an exact copy is saved)")
    add.add_argument("--report", help="path to this posting's analyzer report")
    add.add_argument("--notes")
    add.add_argument("--allow-duplicate", action="store_true",
                     help="add even if the same company and job ID (or role) is already recorded")
    add.set_defaults(func=cmd_add)

    update = sub.add_parser("update", help="change an application's status (also sets last checked)")
    update.add_argument("number", type=int, help="the #number shown by list")
    update.add_argument("status", choices=STATUSES)
    update.add_argument("--note", help="a line to add to the notes, dated today")
    update.set_defaults(func=cmd_update)

    lst = sub.add_parser("list", help="show each application with a progress bar")
    lst.add_argument("--status", choices=STATUSES, action="append",
                     help="show only this status; repeat to show several")
    lst.add_argument("--archived", action="store_true", help="show the archive instead")
    lst.set_defaults(func=cmd_list)

    attach = sub.add_parser("attach", help="save the résumé and/or posting for an application")
    attach.add_argument("number", type=int, help="the #number shown by list")
    attach.add_argument("--resume", help="résumé file you sent")
    attach.add_argument("--posting", help="the posting as PDF, .txt or .md")
    attach.set_defaults(func=cmd_attach)

    show = sub.add_parser("show", help="one application in full, with its saved files")
    show.add_argument("number", type=int)
    show.set_defaults(func=cmd_show)

    why = sub.add_parser("why", help="what in your résumé likely stood out for this posting (API call)")
    why.add_argument("number", type=int)
    why.set_defaults(func=cmd_why)
    return parser


def main(
    argv: Optional[List[str]] = None,
    today: Optional[date] = None,
    ask: Optional[Callable[[str], str]] = None,
    llm_call: Optional[Callable] = None,
) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "why" and llm_call is not None:
        func = args.func
        args.func = lambda a, s, t: func(a, s, t, llm_call=llm_call)
    if ask is None and sys.stdin.isatty():
        ask = input  # someone is at the keyboard: ask the first-run questions
    try:
        settings = load_or_create_settings(args.settings, ask)
        return args.func(args, settings, today or date.today())
    except (ApplicationsError, SnapshotError, DocumentError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except LLMError as exc:
        print(f"Analysis failed: {redact_secrets(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
