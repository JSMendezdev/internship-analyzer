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
    app = create_app(tmp_path, llm_call=llm, today=lambda: TODAY)
    client = app.test_client()
    client.llm, client.dir = llm, tmp_path
    client.token = app.jinja_env.globals["csrf_token"]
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
    assert site.get("/", headers={"Host": "127.0.0.1:5000"}).status_code == 200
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

    client = create_app(site.dir, llm_call=bad_key, today=lambda: TODAY)
    c = client.test_client()
    r = c.post("/postings", data={"csrf_token": client.jinja_env.globals["csrf_token"], "name": "a", "text": "x"},
               follow_redirects=True)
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
    assert "No gaps to show" in text(create_app(site.dir / "empty").test_client().get("/gaps"))


def test_settings_validation(site):
    assert "whole number" in text(post(site, "/settings", no_response_weeks="0"))
    assert post(site, "/settings", no_response_weeks="4", no_response_rule="1").status_code == 302
    assert "no_response_weeks: 4" in (site.dir / "tracker_settings.yaml").read_text()


def test_slugify():
    assert slugify("Acme  SWE Intern (2027)!") == "acme-swe-intern-2027"
    assert slugify("../../etc/passwd") == "etc-passwd"
    assert slugify("???") == ""
