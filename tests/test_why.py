from datetime import date

import pytest

from analyzer.applications import Application
from analyzer.models import EligibilityItem, ModelJudgement, ModelJudgements, PostingExtraction
from analyzer.snapshots import SnapshotError, save_snapshot
from analyzer.why import build_why_report, render_why, resume_items

TODAY = date(2026, 12, 2)

# Fictional résumé, written like PDF text: bullets wrap onto the next line.
RESUME = """Pat Example
Queens, NY | (212) 555-0147 | pat@example.edu
Technical Skills
Languages: Python, SQL, Java
Frameworks and tools: Spring Boot, Git
Projects
• Built a Spring Boot web app with login and permissions, covered by 200
automated tests (JUnit, all passing).
• Trained 5 new volunteers.
"""

EXTRACTION = PostingExtraction(
    required_skills=["Python", "REST APIs"],
    preferred_skills=["Spring Boot", "Leadership", "Docker"],
    responsibilities=["Automate testing"],
    tech_stack=["Java"],
    eligibility=[EligibilityItem(kind="degree", text="Pursuing a bachelor's degree")],
)


class FakeLLM:
    """Returns the extraction first, then the judgements; records what was sent."""

    def __init__(self, judgements):
        self.replies = [EXTRACTION, ModelJudgements(judgements=judgements)]
        self.calls = []

    def __call__(self, system, user, schema):
        self.calls.append((system, user, schema))
        return self.replies[len(self.calls) - 1]


def test_resume_lines_rejoin_wrapped_bullets_and_label_skill_lists():
    items = resume_items(RESUME)
    texts = [i.text for i in items]
    assert ("Built a Spring Boot web app with login and permissions, covered by 200 "
            "automated tests (JUnit, all passing).") in texts
    assert "Trained 5 new volunteers." in texts
    langs = next(i for i in items if i.text.startswith("Languages:"))
    assert langs.terms == ["Python", "SQL", "Java"]
    assert langs.id.startswith("résumé line ")
    heading = next(i for i in items if i.text == "Projects")
    assert heading.terms == []


def setup_app(tmp_path):
    store = tmp_path / "application_files"
    resume = tmp_path / "resume.txt"
    resume.write_text(RESUME)
    posting = tmp_path / "posting.txt"
    posting.write_text("Fictional posting: Python and REST APIs required.")
    app = Application(
        company="Acme", role="SWE Intern", status="assessment", job_id="R1",
        resume_file=save_snapshot(resume, store, "resumes", TODAY),
        posting_file=save_snapshot(posting, store, "postings", TODAY),
    )
    return app, store


def judgements_for(app, store):
    """Index of each unresolved requirement as the model sees it: those not token-matched.
    Token matches here: Python, Spring Boot, Java. Unresolved: REST APIs, Leadership, Docker,
    Automate testing (in that order)."""
    return [
        ModelJudgement(requirement_index=0, status="missing", reason="No API work listed."),
        ModelJudgement(requirement_index=1, status="partial", evidence_id="résumé line 8",
                       reason="Training volunteers is related to leadership."),
        ModelJudgement(requirement_index=2, status="matched", evidence_id="résumé line 5",
                       evidence_quote="Docker", reason="Invented."),
        ModelJudgement(requirement_index=3, status="matched", evidence_id="résumé line 7",
                       evidence_quote="covered by 200 automated tests", reason="States automated tests."),
    ]


def test_why_report_ranks_evidence_and_never_trusts_an_unquoted_match(tmp_path):
    app, store = setup_app(tmp_path)
    fake = FakeLLM(judgements_for(app, store))
    report = build_why_report(app, store, store / "cache", fake)
    status = {r.requirement: (r.status, r.evidence_id) for r in report.results}
    assert status["Python"] == ("matched", "résumé line 4")       # code, exact term
    assert status["Spring Boot"] == ("matched", "résumé line 5")
    assert status["Automate testing"] == ("matched", "résumé line 7")  # quote verified in the line
    assert status["Leadership"] == ("partial", "résumé line 8")
    assert status["Docker"][0] == "partial"   # "Docker" isn't in line 5: downgraded, not matched
    assert status["REST APIs"] == ("missing", None)
    assert report.counts()["required_skills"] == (1, 2)

    out = render_why(report, 1)
    assert "This compares the two documents. It is not the employer's stated reason." in out
    stood_out = out.split("Likely stood out")[1].split("Partly shown")[0]
    # Required comes before preferred; each point quotes the résumé line it relies on.
    assert stood_out.index("Python") < stood_out.index("Spring Boot")
    assert '"covered by 200 automated tests" (résumé line 7)' in stood_out
    assert "Docker" not in stood_out
    assert "✗ REST APIs" in out
    assert "[degree] Pursuing a bachelor's degree" in out


def test_contact_details_are_not_sent_to_the_model(tmp_path):
    app, store = setup_app(tmp_path)
    fake = FakeLLM(judgements_for(app, store))
    build_why_report(app, store, store / "cache", fake)
    sent = "\n".join(user for _, user, _ in fake.calls)
    assert "555-0147" not in sent and "pat@example.edu" not in sent
    assert "[phone]" in sent and "[email]" in sent


def test_posting_extraction_is_cached_by_the_saved_posting(tmp_path):
    app, store = setup_app(tmp_path)
    build_why_report(app, store, store / "cache", FakeLLM(judgements_for(app, store)))
    assert (store / "cache" / f"{app.posting_file.sha256}.extraction.json").exists()
    second = FakeLLM(judgements_for(app, store))
    second.replies = [second.replies[1]]  # only the matching call should happen
    build_why_report(app, store, store / "cache", second)
    assert [schema for _, _, schema in second.calls] == [ModelJudgements]


def test_why_needs_both_saved_files(tmp_path):
    app, store = setup_app(tmp_path)
    app.resume_file = None
    with pytest.raises(SnapshotError, match="no saved résumé"):
        build_why_report(app, store, store / "cache", FakeLLM([]))


def test_why_refuses_an_altered_saved_resume(tmp_path):
    app, store = setup_app(tmp_path)
    (store / app.resume_file.stored).write_text("Languages: everything")
    fake = FakeLLM([])
    with pytest.raises(SnapshotError, match="altered"):
        build_why_report(app, store, store / "cache", fake)
    assert fake.calls == []
