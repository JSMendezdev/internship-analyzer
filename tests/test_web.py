"""The web interface, driven through Flask's test client: no browser, no network, no API."""

import io
import json
import re
from datetime import date

import pytest

from analyzer.applications import load_applications
from analyzer.models import EligibilityItem, ModelJudgement, ModelJudgements, PostingExtraction
from analyzer.web import create_app, slugify
from tests.pdf_helper import make_pdf

TODAY = date(2026, 12, 11)
NAME, PASSWORD = "pat", "correct horse battery"  # test-only values for a throwaway folder


def client_for(folder, **kw):
    """A test client for `folder`, with its secret form token. Not signed in."""
    kw.setdefault("today", lambda: TODAY)
    app = create_app(folder, **kw)
    client = app.test_client()
    client.token, client.dir = app.jinja_env.globals["csrf_token"], folder
    return client


def sign_in(client, password=PASSWORD, name=NAME):
    return client.post("/login", data={"csrf_token": client.token, "username": name, "password": password})


class FakeLLM:
    def __init__(self):
        self.calls = []

    def __call__(self, system, user, schema):
        self.calls.append(user)
        if schema is PostingExtraction:
            return PostingExtraction(
                required_skills=["Python", "Docker"], preferred_skills=[], responsibilities=[],
                tech_stack=[], eligibility=[EligibilityItem(kind="gpa", text="3.0 GPA minimum")],
            )
        return ModelJudgements(judgements=[ModelJudgement(requirement_index=0, status="missing", reason="not listed")])


@pytest.fixture
def site(tmp_path):
    (tmp_path / "profile.yaml").write_text("skills:\n  - name: Python\n")
    (tmp_path / "tracker_settings.yaml").write_text("archive_closed: false\n")
    llm = FakeLLM()
    client = client_for(tmp_path, llm_call=llm)
    client.llm = llm
    # First run: create the one account, which also signs in.
    r = client.post("/setup", data={"csrf_token": client.token, "username": NAME,
                                    "password": PASSWORD, "confirm": PASSWORD})
    assert r.status_code == 302
    return client


def post(site, url, **data):
    data.setdefault("csrf_token", site.token)
    return site.post(url, data=data, content_type="multipart/form-data")


def add(site, **extra):
    fields = dict(company="Acme", role="SWE Intern", status="submitted", job_id="J1")
    fields.update(extra)
    return post(site, "/applications", **fields)


def text(response):
    return response.get_data(as_text=True)


# ---------- safety ----------

def test_requests_for_another_host_are_refused(site):
    # DNS rebinding: a hostile page makes the browser call us under its own name.
    assert site.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert site.get("/", headers={"Host": "127.0.0.1:5000"}).status_code != 403  # allowed (the login cookie is per host)
    assert site.get("/", headers={"Host": "localhost:5000"}).status_code == 200


def test_post_without_the_secret_token_is_refused(site):
    r = site.post("/applications", data={"company": "Acme", "role": "R"})
    assert r.status_code == 400
    assert post(site, "/applications", company="Acme", role="R", csrf_token="guess").status_code == 400
    assert load_applications(site.dir / "applications.yaml") == []


def test_security_headers_on_every_page(site):
    h = site.get("/").headers
    assert "default-src 'none'" in h["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Cache-Control"] == "no-store"


def test_text_from_data_is_shown_as_text_never_run(site):
    add(site, company="<script>alert(1)</script>", notes="<img src=x onerror=alert(2)>")
    for url in ("/", "/applications/1"):
        page = text(site.get(url))
        assert "<script>alert(1)</script>" not in page and "<img src=x" not in page
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_no_inline_styles_or_scripts_that_the_policy_would_block(site):
    add(site)
    for url in ("/", "/applications/1", "/applications/new", "/postings", "/gaps", "/settings"):
        page = text(site.get(url))
        assert " style=" not in page and "<style" not in page
        assert not re.search(r"<script(?![^>]*\bsrc=)", page)
        assert not re.search(r"\son[a-z]+=", page)


def test_posting_names_cannot_reach_other_files(site):
    (site.dir / "secret.json").write_text('{"results": []}')
    assert site.get("/postings/..%2Fsecret").status_code == 404
    assert site.get("/postings/%2e%2e").status_code == 404
    assert site.get("/postings/nope").status_code == 404


def test_javascript_links_are_not_rendered_as_links(site):
    add(site, link="javascript:alert(1)")
    assert "javascript:alert(1)" not in text(site.get("/applications/1"))


# ---------- applications ----------

def test_empty_dashboard_invites_the_first_application(site):
    page = text(site.get("/"))
    assert "No applications yet" in page


def test_add_then_see_it_on_the_dashboard(site):
    r = add(site, applied="2026-12-01", notes="Referred by Sam")
    assert r.status_code == 302 and r.headers["Location"].endswith("/applications/1")
    [a] = load_applications(site.dir / "applications.yaml")
    assert (a.company, a.role, a.job_id, a.status) == ("Acme", "SWE Intern", "J1", "submitted")
    assert (a.date_applied, a.last_checked) == (date(2026, 12, 1), TODAY)
    page = text(site.get("/"))
    assert "Acme" in page and "Applied 2026-12-01" in page and "badge-submitted" in page


def test_missing_fields_and_bad_values_are_refused(site):
    assert add(site, company="  ").status_code == 400
    assert add(site, status="pending").status_code == 400
    assert add(site, applied="Dec 1").status_code == 400
    assert load_applications(site.dir / "applications.yaml") == []


def test_duplicate_is_refused_unless_allowed(site):
    add(site)
    r = add(site, role="Renamed role")
    assert r.status_code == 400 and "already recorded" in text(r)
    assert len(load_applications(site.dir / "applications.yaml")) == 1
    assert add(site, allow_duplicate="1").status_code == 302
    assert len(load_applications(site.dir / "applications.yaml")) == 2


def test_update_status_and_note(site):
    add(site, applied="2026-12-01")
    r = post(site, "/applications/1/status", status="interview", note="Phone screen Friday")
    assert r.status_code == 302
    [a] = load_applications(site.dir / "applications.yaml")
    assert a.status == "interview" and a.last_checked == TODAY
    assert [h.status for h in a.history] == ["submitted", "interview"]
    assert a.notes == "2026-12-11: Phone screen Friday"
    page = text(site.get("/applications/1"))
    assert "Status changed: Submitted → Interview." in page
    assert page.count("step-done") == 2  # submitted and interview reached; the rest skipped
    assert post(site, "/applications/1/status", status="bogus").status_code == 400
    assert post(site, "/applications/9/status", status="offer").status_code == 404


def test_rejected_application_ends_its_progress_bar(site):
    add(site)
    post(site, "/applications/1/status", status="rejected")
    page = text(site.get("/applications/1"))
    assert "step-stopped" in page and "badge-rejected" in page


def test_filters_and_archive(site):
    add(site)
    add(site, company="Beta", job_id="J2")
    post(site, "/applications/2/status", status="rejected")
    site.get("/")  # show (and so clear) the one-time "Added ..." messages
    only = text(site.get("/?status=rejected"))
    assert "Beta" in only and "Acme" not in only
    post(site, "/settings", archive_closed="1", show_archived_count="1", no_response_weeks="6")
    main = text(site.get("/"))
    assert "Acme" in main and "Beta" not in main and "Archive (1)" in main
    assert "Beta" in text(site.get("/?view=archived"))


def test_upload_saves_an_exact_copy_that_can_be_viewed(site):
    pdf = make_pdf(["Pat Example", "Skills: Python, Git"])
    add(site, resume=(io.BytesIO(pdf), "My Resume.pdf"))
    [a] = load_applications(site.dir / "applications.yaml")
    assert a.resume_file.original == "My_Resume.pdf" and a.resume_file.size == len(pdf)
    r = site.get("/applications/1/files/resume")
    assert r.status_code == 200 and r.data == pdf and r.mimetype == "application/pdf"
    assert site.get("/applications/1/files/posting").status_code == 404
    assert site.get("/applications/1/files/other").status_code == 404


def test_altered_copy_is_not_served(site):
    add(site, resume=(io.BytesIO(b"plain text resume"), "r.txt"))
    [a] = load_applications(site.dir / "applications.yaml")
    (site.dir / "application_files" / a.resume_file.stored).write_bytes(b"changed")
    assert site.get("/applications/1/files/resume").status_code == 404
    assert "altered" in text(site.get("/applications/1"))


def test_unsupported_upload_adds_nothing(site):
    r = add(site, resume=(io.BytesIO(b"MZ"), "resume.exe"))
    assert r.status_code == 400 and "use a PDF" in text(r)
    assert load_applications(site.dir / "applications.yaml") == []


def test_attach_later_and_run_the_comparison(site):
    add(site)
    assert "Save both the résumé and the posting" in text(site.get("/applications/1"))
    post(site, "/applications/1/attach",
         resume=(io.BytesIO(b"Pat Example\nSkills: Python, Git\n"), "resume.txt"),
         posting=(io.BytesIO(b"We want Python and Docker."), "posting.txt"))
    r = post(site, "/applications/1/why")
    page = text(r)
    assert r.status_code == 200 and "Likely stood out" in page
    assert "Python" in page and "résumé line 2" in page  # cited evidence
    assert "Docker" in page and "3.0 GPA minimum" in page
    assert len(site.llm.calls) == 2


# ---------- postings and gaps ----------

def test_paste_a_posting_and_see_its_analysis(site):
    r = post(site, "/postings", name="Acme SWE Intern!", text="Acme wants Python and Docker.")
    assert r.status_code == 302 and r.headers["Location"].endswith("/postings/acme-swe-intern")
    assert (site.dir / "postings" / "acme-swe-intern.txt").read_text() == "Acme wants Python and Docker.\n"
    report = json.loads((site.dir / "output" / "acme-swe-intern.json").read_text())
    assert report["summary"] == {"matched": 1, "partial": 0, "missing": 1}
    page = text(site.get("/postings/acme-swe-intern"))
    assert "verdict-matched" in page and "verdict-missing" in page
    assert "skills[0]" in page and "3.0 GPA minimum" in page
    listing = text(site.get("/postings"))
    assert "acme-swe-intern" in listing and 'class="meter"' in listing


def test_posting_form_problems(site):
    assert post(site, "/postings", name="!!!", text="x").status_code == 400
    assert post(site, "/postings", name="a", text="  ").status_code == 400
    assert post(site, "/postings", name="a", text="x" * 100_001).status_code == 400
    post(site, "/postings", name="a", text="x")
    assert post(site, "/postings", name="A", text="y").status_code == 400  # same name
    assert site.llm.calls and len(list((site.dir / "postings").glob("*.txt"))) == 1


def test_failed_analysis_is_reported_not_crashed(site):
    from analyzer.llm import LLMFatalError

    def bad_key(system, user, schema):
        raise LLMFatalError("Authentication failed; check ANTHROPIC_API_KEY in .env.")

    c = client_for(site.dir, llm_call=bad_key)
    sign_in(c)
    r = c.post("/postings", data={"csrf_token": c.token, "name": "a", "text": "x"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Authentication failed" in page
    assert "Last analysis failed" in c.get("/postings").get_data(as_text=True)


def test_analysis_needs_a_profile(site):
    (site.dir / "profile.yaml").unlink()
    r = site.post("/postings", data={"csrf_token": site.token, "name": "a", "text": "x"}, follow_redirects=True)
    assert "profile.yaml is missing or empty" in text(r) and site.llm.calls == []


def test_gaps_page_ranks_missing_skills(site):
    post(site, "/postings", name="one", text="x")
    post(site, "/postings", name="two", text="y")
    page = text(site.get("/gaps"))
    assert "2 analyzed postings" in page
    assert "<strong>Docker</strong>" in page and "<strong>Python</strong>" not in page
    post(site, "/settings", archive_closed="1", no_response_weeks="6")  # any page still works
    assert "No gaps to show" not in page


def test_settings_validation(site):
    assert "whole number" in text(post(site, "/settings", no_response_weeks="0"))
    assert post(site, "/settings", no_response_weeks="4", no_response_rule="1").status_code == 302
    assert "no_response_weeks: 4" in (site.dir / "tracker_settings.yaml").read_text()


def test_slugify():
    assert slugify("Acme  SWE Intern (2027)!") == "acme-swe-intern-2027"
    assert slugify("../../etc/passwd") == "etc-passwd"
    assert slugify("???") == ""


# ---------- the account: for your eyes only ----------

PAGES = ["/", "/applications/1", "/applications/new", "/postings", "/gaps", "/settings",
         "/applications/1/files/resume", "/postings/anything"]


def test_first_visit_asks_you_to_create_the_account(tmp_path):
    c = client_for(tmp_path)
    r = c.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/setup")
    assert "Create your account" in text(c.get("/setup"))


def test_nothing_is_readable_without_signing_in(site, tmp_path):
    add(site, resume=(io.BytesIO(b"secret resume text"), "r.txt"))
    stranger = client_for(site.dir)  # a different browser: no login cookie
    for url in PAGES:
        r = stranger.get(url)
        assert r.status_code == 302 and r.headers["Location"].endswith("/login"), url
        assert b"Acme" not in r.data and b"secret resume text" not in r.data
    r = stranger.post("/applications", data={"csrf_token": stranger.token, "company": "X", "role": "Y"})
    assert r.status_code == 302 and len(load_applications(site.dir / "applications.yaml")) == 1


def test_sign_in_and_out(site):
    c = client_for(site.dir)
    assert sign_in(c, "wrong password!").status_code == 401
    assert sign_in(c, PASSWORD, name="someone-else").status_code == 401
    assert c.get("/").status_code == 302
    assert sign_in(c).status_code == 302
    assert "Signed in as" in text(c.get("/"))
    c.post("/logout", data={"csrf_token": c.token})
    assert c.get("/").headers["Location"].endswith("/login")


def test_the_password_itself_is_never_stored(site):
    saved = (site.dir / "web_account.json").read_text()
    assert PASSWORD not in saved and "scrypt" in saved
    assert (site.dir / "web_account.json").stat().st_mode & 0o077 == 0  # readable only by you


def test_an_existing_account_cannot_be_replaced_from_the_setup_page(site):
    stranger = client_for(site.dir)
    r = stranger.post("/setup", data={"csrf_token": stranger.token, "username": "intruder",
                                      "password": "another password", "confirm": "another password"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert '"pat"' in (site.dir / "web_account.json").read_text()
    assert sign_in(stranger, "another password", name="intruder").status_code == 401


def test_weak_or_mismatched_passwords_are_refused(tmp_path):
    c = client_for(tmp_path)

    def try_setup(password, confirm):
        return c.post("/setup", data={"csrf_token": c.token, "username": "pat", "password": password, "confirm": confirm})

    assert try_setup("short", "short").status_code == 400
    assert try_setup("long enough one", "different one!!").status_code == 400
    assert not (tmp_path / "web_account.json").exists()


def test_repeated_wrong_passwords_pause_logins(site):
    now = [1000.0]
    c = client_for(site.dir, clock=lambda: now[0])
    for _ in range(5):
        assert sign_in(c, "wrong password!").status_code == 401
    assert sign_in(c).status_code == 429  # even the right password must wait
    now[0] += 31
    assert sign_in(c).status_code == 302


def test_changing_the_password_signs_out_other_browsers(site):
    other = client_for(site.dir)
    sign_in(other)
    assert other.get("/").status_code == 200
    r = post(site, "/settings/password", current="not it", new="a brand new password", confirm="a brand new password")
    assert "current password isn&#39;t right" in text(site.get("/settings"))
    post(site, "/settings/password", current=PASSWORD, new="a brand new password", confirm="a brand new password")
    assert site.get("/").status_code == 200  # this browser stays signed in
    assert other.get("/").headers["Location"].endswith("/login")  # its old login no longer counts
    assert sign_in(other, PASSWORD).status_code == 401
    assert sign_in(other, "a brand new password").status_code == 302


def test_login_cookie_is_hidden_from_scripts_and_other_sites(tmp_path):
    c = client_for(tmp_path)
    r = c.post("/setup", data={"csrf_token": c.token, "username": NAME, "password": PASSWORD, "confirm": PASSWORD})
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_theme_switch_is_on_every_page(site):
    page = text(site.get("/"))
    assert 'data-theme-choice="light"' in page and 'data-theme-choice="dark"' in page
    assert page.index("theme.js") < page.index("style.css")  # applied before the page is drawn


def test_summary_tiles_filter_the_list(site):
    add(site)                                   # submitted
    add(site, company="Beta", job_id="J2")      # -> interview
    add(site, company="Gamma", job_id="J3")     # -> offer
    add(site, company="Delta", job_id="J4")     # -> rejected
    add(site, company="Draftco", job_id="J5", status="draft", applied="")
    post(site, "/applications/2/status", status="interview")
    post(site, "/applications/3/status", status="offer")
    post(site, "/applications/4/status", status="rejected")
    post(site, "/settings", archive_closed="1", no_response_weeks="6")
    site.get("/")  # clear one-time messages

    def cards(url):
        return re.findall(r'<h2><a href="/applications/\d+">([^<]+)</a></h2>', text(site.get(url)))

    assert cards("/?view=all") == ["Acme", "Beta", "Gamma", "Delta", "Draftco"]  # includes archived
    assert cards("/?view=active") == ["Acme", "Beta", "Gamma"]
    assert cards("/?view=progress") == ["Beta"]
    assert cards("/?view=offers") == ["Gamma"]
    assert cards("/?view=nonsense") == cards("/")  # unknown view = the normal list
    page = text(site.get("/?view=progress"))
    # Each tile's number equals the rows its link shows, and the chosen tile is marked.
    counts = dict(re.findall(r'href="/\?view=(\w+)"[^>]*>\s*<span class="stat-num">(\d+)</span>', page))
    assert counts == {"all": "5", "todo": "1", "active": "3", "progress": "1", "offers": "1"}
    assert cards("/?view=todo") == ["Draftco"]
    assert re.search(r'href="/\?view=progress" aria-current="true"', page)
    assert page.count('stat-link" href') == 5


def test_cards_link_straight_to_the_posting(site):
    add(site, posting=(io.BytesIO(b"We want Python."), "posting.txt"),
        resume=(io.BytesIO(b"My resume"), "r.txt"))                       # saved copies
    add(site, company="Beta", job_id="J2", link="https://example.com/job")  # only a link
    add(site, company="Gamma", job_id="J3", link="javascript:alert(1)")     # unsafe link, nothing saved
    page = text(site.get("/"))
    assert 'href="/applications/1/files/posting"' in page and "View posting" in page
    assert 'href="/applications/1/files/resume"' in page
    assert 'href="https://example.com/job"' in page and "Open posting link" in page
    assert "javascript:alert(1)" not in page
    assert page.count("Details and update") == 3
    assert site.get("/applications/1/files/posting").data == b"We want Python."


def test_sign_in_page_has_the_animated_story_and_stays_within_the_security_policy(site, tmp_path):
    fresh = client_for(tmp_path / "new")
    (tmp_path / "new").mkdir()
    for page in (text(client_for(site.dir).get("/login")), text(fresh.get("/setup"))):
        assert page.count('class="scene scene-') == 4 and 'class="story" aria-hidden="true"' in page
        # The policy blocks inline styles and scripts, so the story must not rely on either.
        assert "style=" not in page and "<style" not in page and "onload" not in page
        assert "<script>" not in page
    assert 'class="story"' not in text(site.get("/"))  # only on the sign-in pages


# ---------- your own video clips behind the sign-in page ----------

def test_without_clips_the_drawn_story_plays_and_no_video_is_offered(site):
    r = client_for(site.dir).get("/login")
    assert "story-video" not in text(r) and "story.js" not in text(r)
    assert "media-src 'self'" in r.headers["Content-Security-Policy"]
    assert client_for(site.dir).get("/login-video/1").status_code == 404


def test_clips_in_the_folder_play_in_order_and_nothing_else_is_reachable(site):
    folder = site.dir / "login_video"
    folder.mkdir()
    (folder / "2.mp4").write_bytes(b"second clip bytes")
    (folder / "1.mp4").write_bytes(b"first clip bytes")
    (folder / "10.mp4").write_bytes(b"too many")
    (folder / "notes.txt").write_text("private note")
    (folder / "3.mp4").symlink_to(site.dir / "applications.yaml")  # a link out of the folder
    stranger = client_for(site.dir)  # the sign-in page is seen before logging in
    page = text(stranger.get("/login"))
    assert 'data-clips="/login-video/1 /login-video/2"' in page and "story-finale" in page
    assert "style=" not in page and "<script>" not in page
    r = stranger.get("/login-video/1")
    assert r.status_code == 200 and r.data == b"first clip bytes" and r.mimetype == "video/mp4"
    assert "no-store" not in r.headers.get("Cache-Control", "")
    assert stranger.get("/login-video/1", headers={"Range": "bytes=0-4"}).status_code == 206  # seeking
    for bad in ("/login-video/3", "/login-video/10", "/login-video/0", "/login-video/notes.txt",
                "/login-video/../applications.yaml"):
        assert stranger.get(bad).status_code in (302, 404), bad
        assert b"private note" not in stranger.get(bad).data
    assert "story-video" not in text(site.get("/"))  # only on the sign-in pages
    assert stranger.get("/").headers["Cache-Control"] == "no-store"


def test_the_posting_link_can_be_set_changed_and_cleared_later(site):
    add(site)
    good = "https://example.com/jobs/J1?ref=a"
    post(site, "/applications/1/link", link=f"  {good} ")
    assert load_applications(site.dir / "applications.yaml")[0].link == good
    assert "Open posting" in text(site.get("/applications/1")) and "Open posting link" in text(site.get("/"))
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "ftp://example.com/job", "javascript://example.com/%0aalert(1)",
                "example.com/job", "https://", "https://a b.com"):
        post(site, "/applications/1/link", link=bad)
        assert load_applications(site.dir / "applications.yaml")[0].link == good, bad  # unchanged
    assert "must be a web address" in text(site.get("/applications/1"))
    post(site, "/applications/1/link", link="")
    assert load_applications(site.dir / "applications.yaml")[0].link is None
    assert post(site, "/applications/9/link", link=good).status_code == 404
    stranger = client_for(site.dir)
    stranger.post("/applications/1/link", data={"csrf_token": stranger.token, "link": good})
    assert load_applications(site.dir / "applications.yaml")[0].link is None  # needs the login


def test_the_application_kit_is_built_from_the_analysis(site):
    post(site, "/postings", name="acme", text="Acme wants Python and Docker.")
    assert "Application kit" in text(site.get("/postings/acme"))
    page = text(site.get("/postings/acme/kit"))
    assert "1 required skill that your profile does not show: Docker" in page
    assert "3.0 GPA minimum" in page and "tag-careful" in page
    assert re.search(r'<p class="paste">Python</p>', page)  # the skills line, in profile wording
    assert "/applications/new?posting=acme" in page
    assert len(site.llm.calls) == 2  # the kit itself made no API call
    assert "Analyzed posting: acme" in text(site.get("/applications/new?posting=acme"))
    assert "Analyzed posting" not in text(site.get("/applications/new?posting=nope"))


def test_the_kit_needs_an_analysis_and_a_real_posting_name(site):
    (site.dir / "postings").mkdir()
    (site.dir / "postings" / "raw.txt").write_text("not analyzed")
    r = site.get("/postings/raw/kit")
    assert r.status_code == 302 and r.headers["Location"].endswith("/postings/raw")
    assert site.get("/postings/nope/kit").status_code == 404
    assert site.get("/postings/..%2Fsecret/kit").status_code == 404


def test_saved_answers_can_be_added_shown_in_the_kit_and_removed(site):
    post(site, "/postings", name="acme", text="Acme wants Python.")
    assert post(site, "/answers", label="  Graduation   date ", text=" May 2030 ").status_code == 302
    post(site, "/answers", label="Tricky", text="<script>alert(1)</script>")
    for page in (text(site.get("/answers")), text(site.get("/postings/acme/kit"))):
        assert "Graduation date" in page and '<p class="paste">May 2030</p>' in page
        assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
    assert post(site, "/answers", label="graduation date", text="again").status_code == 400  # same label
    assert post(site, "/answers", label="", text="x").status_code == 400
    assert post(site, "/answers", label="x" * 81, text="x").status_code == 400
    assert post(site, "/answers", label="x", text="y" * 2001).status_code == 400
    assert post(site, "/answers/9/delete").status_code == 404
    post(site, "/answers/1/delete")
    page = text(site.get("/answers"))
    assert "May 2030" not in page and "Tricky" in page


def test_saved_answers_need_the_login_and_the_form_token(site):
    post(site, "/answers", label="School", text="Example College")
    stranger = client_for(site.dir)
    assert "Example College" not in text(stranger.get("/answers", follow_redirects=True))
    assert stranger.get("/postings/acme/kit").status_code == 302
    stranger.post("/answers/1/delete", data={"csrf_token": stranger.token})
    assert site.post("/answers", data={"label": "No token", "text": "x"}).status_code in (400, 403)
    page = text(site.get("/answers"))
    assert "Example College" in page and "No token" not in page


def test_a_damaged_answers_file_shows_a_message_instead_of_an_error_page(site):
    (site.dir / "application_answers.yaml").write_text("just text")
    r = site.get("/answers")
    assert r.status_code == 200 and "could not be read" in text(r)
    assert post(site, "/answers", label="a", text="b").status_code == 400
    assert (site.dir / "application_answers.yaml").read_text() == "just text"  # never overwritten


def test_to_apply_lists_drafts_with_the_nearest_deadline_first(site):
    add(site, company="NoDate", status="draft", applied="", job_id="A")
    add(site, company="Later", status="draft", applied="", job_id="B", deadline="2027-02-01")
    add(site, company="Sent", job_id="C", deadline="2026-12-12")           # not a draft: never listed
    add(site, company="Soon", status="draft", applied="", job_id="D", deadline="2026-12-14")
    add(site, company="Late", status="draft", applied="", job_id="E", deadline="2026-12-01")
    page = text(site.get("/?view=todo"))
    assert re.findall(r'<h2><a href="/applications/\d+">([^<]+)</a></h2>', page) == ["Late", "Soon", "Later", "NoDate"]
    assert 'due-late">Deadline passed (2026-12-01)' in page
    assert 'due-soon">Apply by 2026-12-14 · 3 days left' in page
    assert 'due-ok">Apply by 2027-02-01 · 52 days left' in page
    assert "2026-12-12" not in page and page.count("I applied") == 4
    assert "I applied" not in text(site.get("/?view=active"))  # only drafts get the button
    assert add(site, company="Bad", status="draft", applied="", job_id="F", deadline="soon").status_code == 400


def test_i_applied_moves_a_draft_to_submitted_and_dates_it(site):
    add(site, status="draft", applied="", deadline="2026-12-20")
    post(site, "/applications/1/status", status="submitted")
    a = load_applications(site.dir / "applications.yaml")[0]
    assert (a.status, a.date_applied) == ("submitted", TODAY)
    assert [h.status for h in a.history] == ["draft", "submitted"]
    page = text(site.get("/"))
    assert "I applied" not in page and "days left" not in page  # a deadline stops nagging once sent
    assert "Nothing waiting" in text(site.get("/?view=todo"))
    add(site, company="Old", job_id="J9", applied="2026-11-01")
    post(site, "/applications/2/status", status="interview")
    assert load_applications(site.dir / "applications.yaml")[1].date_applied == date(2026, 11, 1)  # kept


def test_the_deadline_can_be_set_changed_and_cleared_later(site):
    add(site, status="draft", applied="")
    post(site, "/applications/1/deadline", deadline="2026-12-11")
    assert load_applications(site.dir / "applications.yaml")[0].deadline == TODAY
    assert "Due today (2026-12-11)" in text(site.get("/applications/1"))
    for bad in ("tomorrow", "2026-13-40", "12/31/2026"):
        post(site, "/applications/1/deadline", deadline=bad)
        assert load_applications(site.dir / "applications.yaml")[0].deadline == TODAY, bad
    assert "must be a date like" in text(site.get("/applications/1"))
    post(site, "/applications/1/deadline", deadline="")
    assert load_applications(site.dir / "applications.yaml")[0].deadline is None
    assert post(site, "/applications/9/deadline", deadline="2027-01-01").status_code == 404
    stranger = client_for(site.dir)
    stranger.post("/applications/1/deadline", data={"csrf_token": stranger.token, "deadline": "2027-01-01"})
    assert load_applications(site.dir / "applications.yaml")[0].deadline is None  # needs the login
