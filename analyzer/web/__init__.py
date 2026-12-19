"""A local web interface for the analyzer and the application tracker.

Run it with:  python -m analyzer.web      then open http://127.0.0.1:8737

It is a thin layer: every page calls the same functions the command line uses, so the two
can never disagree. It is meant for one person on their own computer:
- it listens on 127.0.0.1 only, so other devices on the network cannot reach it;
- it refuses requests whose Host header is not this computer (blocks "DNS rebinding");
- every form carries a secret token, so another website cannot submit forms for you (CSRF);
- you create one account (name and password) the first time you open it, and every page
  needs that login. Only a salted hash of the password is stored, never the password;
- pages are sent with a Content-Security-Policy, and templates escape all text, so a posting
  that contains HTML or scripts is shown as plain text, never run.
"""

import hmac
import json
import os
import re
import secrets
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from typing import Callable, List, Optional, Tuple

from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from analyzer.answers import MAX_ANSWERS, Answer, AnswersError, load_answers, save_answers
from analyzer.applications import (
    STATUSES, Application, ApplicationsError, StatusChange, find_duplicate, load_applications,
    save_applications,
)
from analyzer.cli import MAX_POSTING_BYTES, analyze_posting
from analyzer.documents import DocumentError
from analyzer.gaps import collect_gaps
from analyzer.kit import build_kit
from analyzer.llm import LLMError, parse_structured, redact_secrets
from analyzer.profile import load_profile
from analyzer.snapshots import (
    MAX_SNAPSHOT_BYTES, SnapshotError, read_snapshot, save_snapshot, saved_copy_state,
)
from analyzer.tracker import (
    CLOSED, ENDED, LABELS, STAGES, apply_no_response_rule, deadline_note, is_archived, reached_stages,
    to_apply_order,
)
from analyzer.tracker_settings import TrackerSettings, load_or_create_settings, save_settings
from analyzer.why import CATEGORY_TITLES, build_why_report

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
CATEGORY_ORDER = ["required_skills", "preferred_skills", "tech_stack", "responsibilities"]
MIN_PASSWORD_CHARS = 10
MAX_LOGIN_FAILURES = 5  # in a row, before logins pause
LOCKOUT_SECONDS = 30
OPEN_PAGES = {"static", "login", "setup", "login_video"}  # reachable without being logged in

MAX_CLIPS = 9  # login_video/1.mp4 ... 9.mp4

MIME = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}


def slugify(name: str) -> str:
    """"Acme SWE Intern!" -> "acme-swe-intern". Only a-z, 0-9 and single dashes survive, so the
    result is always safe to use as a file name."""
    return "-".join(re.findall(r"[a-z0-9]+", name.lower()))[:60].strip("-")


def _hostname(host: str) -> str:
    """The Host header without its port: "localhost:5000" -> "localhost", "[::1]:5000" -> "[::1]"."""
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0]


def stepper(app: Application) -> List[Tuple[str, str]]:
    """The progress bar as data: (stage label, state) with state done / todo / stopped."""
    reached = reached_stages(app)
    if app.status in ENDED:
        if not reached:
            return [("Not submitted", "stopped")]
        last = max(STAGES.index(s) for s in reached)
        steps = [(LABELS[s], "done" if s in reached else "todo") for s in STAGES[:last]]
        return steps + [(LABELS[STAGES[last]], "stopped")]
    return [(LABELS[s], "done" if s in reached else "todo") for s in STAGES]


def create_app(
    base_dir: Path,
    llm_call: Callable = parse_structured,
    today: Callable[[], date] = date.today,
    clock: Callable[[], float] = time.monotonic,
) -> Flask:
    """Build the web app for the project folder `base_dir`.

    `llm_call` and `today` can be swapped, which is how the tests run without the API and
    with a fixed date.
    """
    base_dir = Path(base_dir).resolve()  # absolute, so file serving never depends on where it was started
    apps_file = base_dir / "applications.yaml"
    answers_file = base_dir / "application_answers.yaml"
    settings_file = base_dir / "tracker_settings.yaml"
    store = base_dir / "application_files"
    postings_dir = base_dir / "postings"
    out_dir = base_dir / "output"
    profile_file = base_dir / "profile.yaml"
    account_file = base_dir / "web_account.json"  # git-ignored; holds the name and password hash

    app = Flask(__name__)
    app.secret_key = secrets.token_hex(32)  # signs the one-time "flash" messages; new each start
    app.config["MAX_CONTENT_LENGTH"] = 2 * MAX_SNAPSHOT_BYTES + 1_000_000  # résumé + posting + form
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"  # the login cookie is not sent from other sites' forms
    csrf_token = secrets.token_urlsafe(32)
    failures = {"count": 0, "locked_until": 0.0}

    # ---------- the account ----------

    def load_account() -> Optional[dict]:
        try:
            data = json.loads(account_file.read_text())
        except (OSError, ValueError):
            return None
        ok = isinstance(data, dict) and isinstance(data.get("username"), str) and isinstance(data.get("password_hash"), str)
        return data if ok else None

    def save_account(username: str, password: str) -> dict:
        """Store the name and a salted hash of the password (scrypt, via Werkzeug). The password
        itself is never written anywhere. The file is readable only by you."""
        data = {"username": username, "password_hash": generate_password_hash(password)}
        fd, tmp = tempfile.mkstemp(dir=base_dir, prefix=".account-")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, account_file)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return data

    def sign_in(account: dict) -> None:
        session.clear()
        session["user"] = account["username"]
        # Tied to the current password hash, so changing the password signs out every other browser.
        session["key"] = account["password_hash"][-16:]

    def signed_in(account: dict) -> bool:
        return (session.get("user") == account["username"]
                and hmac.compare_digest(session.get("key", ""), account["password_hash"][-16:]))

    def password_problem(password: str, confirm: str) -> Optional[str]:
        if len(password) < MIN_PASSWORD_CHARS:
            return f"Use at least {MIN_PASSWORD_CHARS} characters for the password."
        if password != confirm:
            return "The two passwords don't match."
        return None

    # ---------- safety checks on every request ----------

    @app.before_request
    def _guard():
        if _hostname(request.host) not in LOCAL_HOSTS:
            abort(403, "This app only answers requests addressed to this computer.")
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not hmac.compare_digest(sent, csrf_token):
                abort(400, "The form's security token is missing or out of date. Reload the page and try again.")
        if request.endpoint in OPEN_PAGES:
            return None
        account = load_account()
        if account is None:
            return redirect(url_for("setup"))  # first run: create the account
        if not signed_in(account):
            return redirect(url_for("login"))
        return None

    @app.after_request
    def _headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; media-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.endpoint != "login_video":  # the clips are decoration, and replaying needs the cache
            response.headers["Cache-Control"] = "no-store"  # pages hold personal data
        return response

    # Available in every template, including imported macros.
    app.jinja_env.globals.update(
        csrf_token=csrf_token, LABELS=LABELS, STATUSES=STATUSES, CATEGORY_TITLES=CATEGORY_TITLES
    )

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def _error(exc):
        messages = {404: "That page doesn't exist.", 413: "That upload is too large (the limit is 5 MB per file)."}
        text = messages.get(exc.code, exc.description)
        return render_template("error.html", code=exc.code, message=text), exc.code

    @app.context_processor
    def _user():
        return {"current_user": session.get("user")}

    # ---------- optional video behind the sign-in page ----------

    video_dir = base_dir / "login_video"  # git-ignored; you put 1.mp4, 2.mp4, ... here

    def clip_numbers() -> list[int]:
        """Which of 1.mp4 ... 9.mp4 exist, in playing order. Nothing else in the folder counts."""
        return [n for n in range(1, MAX_CLIPS + 1)
                if (video_dir / f"{n}.mp4").is_file() and not (video_dir / f"{n}.mp4").is_symlink()]

    @app.context_processor
    def _clips():
        if request.endpoint not in ("login", "setup"):
            return {}
        return {"clips": [url_for("login_video", number=n) for n in clip_numbers()]}

    @app.get("/login-video/<int:number>")
    def login_video(number: int):
        # Open without a login, because it plays on the sign-in page. The address can only be a
        # number, and only a number from the list above is served, so no other file is reachable.
        if number not in clip_numbers():
            abort(404)
        return send_file(video_dir / f"{number}.mp4", mimetype="video/mp4", conditional=True, max_age=3600)

    # ---------- signing in and out ----------

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if load_account() is not None:
            return redirect(url_for("login"))  # an account exists; it cannot be replaced from here
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            problem = password_problem(request.form.get("password", ""), request.form.get("confirm", ""))
            if not 1 <= len(username) <= 40:
                problem = "Choose a name of 1 to 40 characters."
            if problem:
                flash(problem, "error")
                return render_template("auth.html", mode="setup", username=username), 400
            sign_in(save_account(username, request.form["password"]))
            flash("Your account is ready. You're signed in.", "success")
            return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="setup", username="")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        account = load_account()
        if account is None:
            return redirect(url_for("setup"))
        if signed_in(account):
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            wait = failures["locked_until"] - clock()
            if wait > 0:
                flash(f"Too many wrong tries. Wait {int(wait) + 1} seconds and try again.", "error")
                return render_template("auth.html", mode="login", username=""), 429
            username = request.form.get("username", "").strip()
            # Always check the password too, so a wrong name takes as long as a wrong password.
            right_password = check_password_hash(account["password_hash"], request.form.get("password", ""))
            if right_password and hmac.compare_digest(username.encode(), account["username"].encode()):
                failures.update(count=0, locked_until=0.0)
                sign_in(account)
                return redirect(url_for("dashboard"))
            failures["count"] += 1
            if failures["count"] >= MAX_LOGIN_FAILURES:
                failures.update(count=0, locked_until=clock() + LOCKOUT_SECONDS)
            flash("That name or password isn't right.", "error")
            return render_template("auth.html", mode="login", username=username), 401
        return render_template("auth.html", mode="login", username="")

    @app.post("/logout")
    def logout():
        session.clear()
        flash("You're signed out.", "info")
        return redirect(url_for("login"))

    @app.post("/settings/password")
    def change_password():
        account = load_account()
        problem = password_problem(request.form.get("new", ""), request.form.get("confirm", ""))
        if not check_password_hash(account["password_hash"], request.form.get("current", "")):
            problem = "Your current password isn't right."
        if problem:
            flash(problem, "error")
        else:
            sign_in(save_account(account["username"], request.form["new"]))
            flash("Password changed. Other browsers have been signed out.", "success")
        return redirect(url_for("settings_page"))

    # ---------- helpers ----------

    def settings() -> TrackerSettings:
        return load_or_create_settings(settings_file)

    def load_all() -> List[Application]:
        return load_applications(apps_file)

    def get_or_404(apps: List[Application], number: int) -> Application:
        if not 1 <= number <= len(apps):
            abort(404)
        return apps[number - 1]

    def save_upload(field: str, kind: str):
        """Save an uploaded résumé or posting as an exact copy. Returns the snapshot or None."""
        upload = request.files.get(field)
        if upload is None or not upload.filename:
            return None
        name = secure_filename(upload.filename) or "upload"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            upload.save(path)
            snap = save_snapshot(path, store, kind, today())
        snap.original = name  # the temporary upload path means nothing; keep the file's name
        return snap

    def attach_uploads(application: Application) -> List[str]:
        said = []
        resume = save_upload("resume", "resumes")
        if resume:
            application.resume_file, application.resume_sent = resume, resume.original
            said.append(f"Saved a copy of the résumé ({resume.original}).")
        posting = save_upload("posting", "postings")
        if posting:
            application.posting_file = posting
            said.append(f"Saved a copy of the posting ({posting.original}).")
        return said

    def report_names() -> List[str]:
        """Names of postings that exist on disk, as slugs taken from the folder listing.
        A name from the address bar is only ever compared against this list, never joined
        into a path, so it cannot be used to read other files."""
        names = {p.stem for p in postings_dir.glob("*.txt")} if postings_dir.is_dir() else set()
        if out_dir.is_dir():
            names |= {p.stem for p in out_dir.glob("*.json") if not p.name.endswith(".extraction.json")}
        return sorted(n for n in names if SLUG.fullmatch(n))

    def load_report(name: str) -> Optional[dict]:
        try:
            data = json.loads((out_dir / f"{name}.json").read_text())
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def posting_rows() -> List[dict]:
        rows = []
        for name in report_names():
            report = load_report(name)
            row = {"name": name, "state": "new", "summary": None, "error": None, "total": 0}
            if report and isinstance(report.get("results"), list):
                summary = report.get("summary") or {}
                row.update(state="analyzed", summary=summary, total=sum(summary.values()))
            elif report and report.get("status") == "failed":
                row.update(state="failed", error=report.get("error"))
            rows.append(row)
        return rows

    def run_analysis(name: str) -> bool:
        """Analyze postings/<name>.txt and flash the outcome. True on success."""
        profile = load_profile(profile_file) if profile_file.exists() else []
        if not profile:
            flash("profile.yaml is missing or empty, so there is nothing to compare against.", "error")
            return False
        report, from_cache, error = analyze_posting(postings_dir / f"{name}.txt", profile, out_dir, llm_call)
        if error is not None:
            flash(f"Analysis failed: {report['error']}", "error")
            return False
        s = report["summary"]
        flash(f"Analyzed {name}: {s['matched']} matched, {s['partial']} partial, {s['missing']} missing.", "success")
        return True

    # ---------- applications ----------

    @app.get("/")
    def dashboard():
        apps, conf = load_all(), settings()
        changed = apply_no_response_rule(apps, conf, today())
        if changed:
            save_applications(apps_file, apps)
            for n, a, since in changed:
                flash(f"Marked #{n} {a.company} as No response (no update since {since.isoformat()}).", "info")
        numbered = list(enumerate(apps, start=1))
        wanted = request.args.get("status", "")
        view = request.args.get("view", "")
        archived = [(n, a) for n, a in numbered if is_archived(a, conf)]
        # The summary tiles are also filters. Each rule is written once and used both to
        # count and to filter, so a tile's number always equals the rows it shows.
        tiles = {
            "all": ("Total", lambda a: True),
            "todo": ("To apply", lambda a: a.status == "draft"),
            "active": ("Active", lambda a: a.status not in CLOSED and a.status != "draft"),
            "progress": ("Assessment or interview", lambda a: a.status in ("assessment", "interview")),
            "offers": ("Offers", lambda a: a.status == "offer"),
        }
        if wanted in STATUSES:
            shown = [(n, a) for n, a in numbered if a.status == wanted]
        elif view == "archived":
            shown = archived
        elif view == "todo":
            shown = to_apply_order(numbered)  # nearest deadline first
        elif view in tiles:
            shown = [(n, a) for n, a in numbered if tiles[view][1](a)]
        else:
            view = ""
            shown = [(n, a) for n, a in numbered if not is_archived(a, conf)]
        stats = [(key, label, sum(rule(a) for a in apps)) for key, (label, rule) in tiles.items()]
        used = [s for s in STATUSES if any(a.status == s for a in apps)]
        return render_template(
            "dashboard.html", rows=[(n, a, stepper(a), deadline_note(a, today())) for n, a in shown], stats=stats, total=len(apps),
            wanted=wanted, view=view, used=used, archived_count=len(archived), conf=conf,
            nav="applications",
        )

    @app.get("/applications/new")
    def application_form():
        form = {}
        if request.args.get("posting") in report_names():  # arriving from an application kit
            form["notes"] = f"Analyzed posting: {request.args['posting']}"
        return render_template("application_form.html", form=form, today=today().isoformat(), nav="applications")

    @app.post("/applications")
    def application_create():
        form = request.form
        company, role = form.get("company", "").strip(), form.get("role", "").strip()
        status = form.get("status", "submitted")
        job_id = form.get("job_id", "").strip() or None
        problems = []
        if not company or not role:
            problems.append("Company and role are required.")
        if status not in STATUSES:
            problems.append("Pick a status from the list.")
        applied = None
        if form.get("applied"):
            try:
                applied = date.fromisoformat(form["applied"])
            except ValueError:
                problems.append("The date applied must look like 2026-12-31.")
        deadline = None
        if form.get("deadline"):
            try:
                deadline = date.fromisoformat(form["deadline"])
            except ValueError:
                problems.append("The deadline must look like 2027-01-31.")
        apps = load_all()
        if not problems and not form.get("allow_duplicate"):
            dup = find_duplicate(apps, company, role, job_id)
            if dup:
                problems.append(f"This looks like application #{dup}, which is already recorded. "
                                "Tick “Add anyway” if it really is a separate application.")
        if problems:
            for p in problems:
                flash(p, "error")
            return render_template("application_form.html", form=form, today=today().isoformat(),
                                   nav="applications", show_duplicate=True), 400
        if applied is None and status != "draft":
            applied = today()
        new = Application(
            company=company, role=role, status=status, job_id=job_id,
            link=form.get("link", "").strip() or None, date_applied=applied, deadline=deadline,
            last_checked=today(),
            notes=form.get("notes", "").strip() or None,
            history=[StatusChange(status=status, date=applied or today())],
        )
        try:
            said = attach_uploads(new)  # before saving, so a refused file adds nothing
        except SnapshotError as exc:
            flash(str(exc), "error")
            return render_template("application_form.html", form=form, today=today().isoformat(),
                                   nav="applications"), 400
        apps.append(new)
        save_applications(apps_file, apps)
        flash(f"Added {company} · {role}. " + " ".join(said), "success")
        return redirect(url_for("application_detail", number=len(apps)))

    def detail_page(number: int, why=None, code: int = 200):
        apps = load_all()
        a = get_or_404(apps, number)
        files = []
        for label, kind, snap in (("Résumé", "resume", a.resume_file), ("Posting", "posting", a.posting_file)):
            state = saved_copy_state(snap, store) if snap else None
            files.append({"label": label, "kind": kind, "snap": snap, "state": state,
                          "name": Path(snap.original).name if snap else None})
        return render_template("application.html", number=number, a=a, steps=stepper(a), files=files,
                               due=deadline_note(a, today()),
                               why=why, can_why=bool(a.resume_file and a.posting_file),
                               nav="applications"), code

    @app.get("/applications/<int:number>")
    def application_detail(number: int):
        return detail_page(number)

    @app.post("/applications/<int:number>/status")
    def application_update(number: int):
        apps = load_all()
        a = get_or_404(apps, number)
        status, note = request.form.get("status", ""), request.form.get("note", "").strip()
        if status not in STATUSES:
            abort(400, "Unknown status.")
        if status != a.status:
            if a.status == "draft" and a.date_applied is None:
                a.date_applied = today()  # leaving Draft is the moment it was sent
            a.history.append(StatusChange(status=status, date=today()))
            flash(f"Status changed: {LABELS[a.status]} → {LABELS[status]}.", "success")
            a.status = status
        elif note:
            flash("Note added.", "success")
        else:
            flash("Marked as checked today.", "success")
        a.last_checked = today()
        if note:
            line = f"{today().isoformat()}: {note}"
            a.notes = f"{a.notes}\n{line}" if a.notes else line
        save_applications(apps_file, apps)
        return redirect(url_for("application_detail", number=number))

    @app.post("/applications/<int:number>/link")
    def application_link(number: int):
        """Set, change or clear the posting link of an existing application."""
        apps = load_all()
        a = get_or_404(apps, number)
        link = request.form.get("link", "").strip()
        parts = urlsplit(link)
        if link and (parts.scheme not in ("https", "http") or not parts.netloc or len(link) > 2000
                     or any(c.isspace() for c in link)):
            flash("The link must be a web address starting with https:// or http://.", "error")
            return redirect(url_for("application_detail", number=number))
        a.link = link or None
        save_applications(apps_file, apps)
        flash("Posting link saved." if link else "Posting link removed.", "success")
        return redirect(url_for("application_detail", number=number))

    @app.post("/applications/<int:number>/deadline")
    def application_deadline(number: int):
        """Set, change or clear the apply-by date."""
        apps = load_all()
        a = get_or_404(apps, number)
        raw = request.form.get("deadline", "").strip()
        try:
            a.deadline = date.fromisoformat(raw) if raw else None
        except ValueError:
            flash("The deadline must be a date like 2027-01-31.", "error")
            return redirect(url_for("application_detail", number=number))
        save_applications(apps_file, apps)
        flash("Deadline saved." if raw else "Deadline removed.", "success")
        return redirect(url_for("application_detail", number=number))

    @app.post("/applications/<int:number>/attach")
    def application_attach(number: int):
        apps = load_all()
        a = get_or_404(apps, number)
        try:
            said = attach_uploads(a)
        except SnapshotError as exc:
            flash(str(exc), "error")
            return redirect(url_for("application_detail", number=number))
        if said:
            save_applications(apps_file, apps)
            flash(" ".join(said), "success")
        else:
            flash("Choose a résumé or posting file first.", "error")
        return redirect(url_for("application_detail", number=number))

    @app.post("/applications/<int:number>/why")
    def application_why(number: int):
        a = get_or_404(load_all(), number)
        try:
            report = build_why_report(a, store, store / "cache", llm_call)
        except (SnapshotError, DocumentError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("application_detail", number=number))
        except LLMError as exc:
            flash(f"Analysis failed: {redact_secrets(str(exc))}", "error")
            return redirect(url_for("application_detail", number=number))
        return detail_page(number, why=report)

    @app.get("/applications/<int:number>/files/<kind>")
    def application_file(number: int, kind: str):
        a = get_or_404(load_all(), number)
        snap = {"resume": a.resume_file, "posting": a.posting_file}.get(kind)
        if snap is None:
            abort(404)
        try:
            path = read_snapshot(snap, store)  # refuses altered copies and paths outside the store
        except SnapshotError:
            abort(404)
        mime = MIME.get(path.suffix.lower())
        if mime is None:
            abort(404)
        return send_file(path, mimetype=mime, download_name=secure_filename(Path(snap.original).name) or "file")

    # ---------- postings ----------

    @app.get("/postings")
    def postings():
        return render_template("postings.html", rows=posting_rows(), nav="postings")

    @app.get("/postings/new")
    def posting_form():
        return render_template("posting_form.html", form={}, nav="postings")

    @app.post("/postings")
    def posting_create():
        name, text = slugify(request.form.get("name", "")), request.form.get("text", "").strip()
        problem = None
        if not name:
            problem = "Give the posting a short name, such as “acme-swe-intern”."
        elif name in report_names():
            problem = f"A posting named “{name}” already exists. Pick another name."
        elif not text:
            problem = "Paste the posting's text."
        elif len(text.encode("utf-8")) > MAX_POSTING_BYTES:
            problem = f"That text is too long (the limit is {MAX_POSTING_BYTES:,} bytes). Paste only the posting."
        if problem:
            flash(problem, "error")
            return render_template("posting_form.html", form=request.form, nav="postings"), 400
        postings_dir.mkdir(parents=True, exist_ok=True)
        (postings_dir / f"{name}.txt").write_text(text + "\n")
        run_analysis(name)
        return redirect(url_for("posting_detail", name=name))

    @app.post("/postings/<name>/analyze")
    def posting_analyze(name: str):
        if name not in report_names() or not (postings_dir / f"{name}.txt").is_file():
            abort(404)
        run_analysis(name)
        return redirect(url_for("posting_detail", name=name))

    @app.get("/postings/<name>")
    def posting_detail(name: str):
        if name not in report_names():
            abort(404)
        report = load_report(name)
        has_text = (postings_dir / f"{name}.txt").is_file()
        groups, summary, total = [], None, 0
        if report and isinstance(report.get("results"), list):
            order = {"matched": 0, "partial": 1, "missing": 2}
            for cat in CATEGORY_ORDER:
                items = [r for r in report["results"] if r.get("category") == cat]
                if items:
                    items.sort(key=lambda r: order.get(r.get("status"), 3))
                    groups.append((CATEGORY_TITLES.get(cat, cat), items))
            summary = report.get("summary") or {}
            total = sum(summary.values())
        return render_template(
            "posting.html", name=name, report=report, groups=groups, summary=summary, total=total,
            eligibility=(report or {}).get("eligibility_to_check_yourself") or [],
            has_text=has_text, nav="postings",
        )

    # ---------- application kit and saved answers ----------

    def saved_answers() -> List[Answer]:
        """Your saved answers; a damaged file shows a message instead of breaking the page."""
        try:
            return load_answers(answers_file)
        except AnswersError as exc:
            flash(str(exc), "error")
            return []

    @app.get("/postings/<name>/kit")
    def posting_kit(name: str):
        if name not in report_names():
            abort(404)
        report = load_report(name)
        if not report or not isinstance(report.get("results"), list):
            flash("Analyze this posting first; the kit is built from the analysis.", "error")
            return redirect(url_for("posting_detail", name=name))
        return render_template("kit.html", name=name, kit=build_kit(report), answers=saved_answers(),
                               nav="postings")

    @app.route("/answers", methods=["GET", "POST"])
    def answers_page():
        if request.method == "GET":
            return render_template("answers.html", answers=saved_answers(), form={}, nav="answers")
        label = " ".join(request.form.get("label", "").split())
        text = request.form.get("text", "").strip()
        problem = None
        try:
            answers = load_answers(answers_file)
            if not label or not text:
                problem = "Give the answer a label and some text."
            elif len(label) > 80 or len(text) > 2000:
                problem = "That is too long: up to 80 characters for the label and 2,000 for the answer."
            elif len(answers) >= MAX_ANSWERS:
                problem = f"You can keep up to {MAX_ANSWERS} answers. Remove one first."
            elif any(a.label.casefold() == label.casefold() for a in answers):
                problem = f"You already have an answer called “{label}”. Remove it first to replace it."
            else:
                save_answers(answers_file, answers + [Answer(label=label, text=text)])
        except AnswersError as exc:
            problem = str(exc)
        if problem:
            flash(problem, "error")
            return render_template("answers.html", answers=saved_answers(), form=request.form, nav="answers"), 400
        flash(f"Saved “{label}”.", "success")
        return redirect(url_for("answers_page"))

    @app.post("/answers/<int:number>/delete")
    def answer_delete(number: int):
        try:
            answers = load_answers(answers_file)
            if not 1 <= number <= len(answers):
                abort(404)
            gone = answers.pop(number - 1)
            save_answers(answers_file, answers)
        except AnswersError as exc:
            flash(str(exc), "error")
            return redirect(url_for("answers_page"))
        flash(f"Removed “{gone.label}”.", "success")
        return redirect(url_for("answers_page"))

    # ---------- skills gaps ----------

    @app.get("/gaps")
    def gaps():
        include = request.args.get("duties") == "1"
        reports = [r for r in (load_report(n) for n in report_names())
                   if r and isinstance(r.get("results"), list)]
        found = collect_gaps(reports, include_responsibilities=include)
        rows = [{
            "name": g.name, "missing": len(g.missing_in), "partial": len(g.partial_in),
            "required": len(g.required_in),
            "postings": sorted(Path(p).stem for p in g.missing_in | g.partial_in),
        } for g in found[:40]]
        return render_template("gaps.html", rows=rows, posting_count=len(reports), more=max(len(found) - 40, 0),
                               include=include, valid=set(report_names()), nav="gaps")

    # ---------- settings ----------

    @app.route("/settings", methods=["GET", "POST"])
    def settings_page():
        conf = settings()
        if request.method == "POST":
            weeks = request.form.get("no_response_weeks", "")
            if not weeks.isdigit() or not 1 <= int(weeks) <= 52:
                flash("Weeks must be a whole number from 1 to 52.", "error")
            else:
                conf = TrackerSettings(
                    archive_closed=bool(request.form.get("archive_closed")),
                    show_archived_count=bool(request.form.get("show_archived_count")),
                    no_response_rule=bool(request.form.get("no_response_rule")),
                    no_response_weeks=int(weeks),
                )
                save_settings(settings_file, conf)
                flash("Settings saved.", "success")
                return redirect(url_for("settings_page"))
        return render_template("settings.html", conf=conf, nav="settings")

    @app.errorhandler(ApplicationsError)
    def _bad_data(exc):
        return render_template("error.html", code=500, message=str(exc)), 500

    return app
