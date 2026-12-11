from analyzer.extract import extract_posting
from analyzer.models import ModelJudgement, ModelJudgements, PostingExtraction, ProfileItem
from analyzer.match import match_posting
from analyzer.profile import load_profile

PROFILE = [
    ProfileItem(id="skills[0]", text="Python (advanced)", terms=["Python"]),
    ProfileItem(id="skills[1]", text="JavaScript (intermediate)", terms=["JavaScript"]),
    ProfileItem(
        id="projects[0]",
        text="Tracker: a habit tracker. Technologies: Flask, SQLite.",
        terms=["Flask", "SQLite"],
    ),
]


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, system, user, schema):
        self.calls.append((system, user, schema))
        return self.response


def extraction(**kw):
    base = dict(required_skills=[], preferred_skills=[], responsibilities=[], tech_stack=[], eligibility=[])
    base.update(kw)
    return PostingExtraction(**base)


def test_token_matches_skip_the_model():
    fake = FakeLLM(None)
    results = match_posting(extraction(required_skills=["python"], tech_stack=["Flask"]), PROFILE, fake)
    assert [(r.status, r.evidence_id, r.method) for r in results] == [
        ("matched", "skills[0]", "token"),
        ("matched", "projects[0]", "token"),
    ]
    assert fake.calls == []


def test_unresolved_requirements_are_batched_into_one_call():
    fake = FakeLLM(
        ModelJudgements(
            judgements=[
                ModelJudgement(requirement_index=0, status="partial", evidence_id="projects[0]", reason="r"),
                ModelJudgement(requirement_index=1, status="missing", reason="r"),
                ModelJudgement(requirement_index=2, status="missing", reason="r"),
            ]
        )
    )
    ex = extraction(required_skills=["SQL", "Java"], responsibilities=["Write unit tests"])
    results = match_posting(ex, PROFILE, fake)
    assert len(fake.calls) == 1
    prompt = fake.calls[0][1]
    assert "0. (required_skills) SQL" in prompt
    assert "2. (responsibilities) Write unit tests" in prompt
    assert [r.status for r in results] == ["partial", "missing", "missing"]
    assert results[0].evidence_text.startswith("Tracker")


def test_java_is_not_matched_by_javascript_skill():
    fake = FakeLLM(ModelJudgements(judgements=[ModelJudgement(requirement_index=0, status="missing", reason="r")]))
    results = match_posting(extraction(required_skills=["Java"]), PROFILE, fake)
    assert results[0].status == "missing"
    assert len(fake.calls) == 1  # token pass did not claim it


def test_invented_evidence_is_downgraded_to_missing():
    fake = FakeLLM(
        ModelJudgements(
            judgements=[
                ModelJudgement(requirement_index=0, status="matched", evidence_id="projects[99]", reason="r"),
                ModelJudgement(requirement_index=1, status="partial", evidence_id=None, reason="r"),
            ]
        )
    )
    results = match_posting(extraction(required_skills=["Docker", "Kubernetes"]), PROFILE, fake)
    assert [(r.status, r.evidence_id, r.method) for r in results] == [
        ("missing", None, "validation"),
        ("missing", None, "validation"),
    ]


def test_missing_out_of_range_and_duplicate_verdicts():
    fake = FakeLLM(
        ModelJudgements(
            judgements=[
                ModelJudgement(requirement_index=0, status="partial", evidence_id="skills[0]", reason="first"),
                ModelJudgement(requirement_index=0, status="matched", evidence_id="skills[1]", reason="dup"),
                ModelJudgement(requirement_index=7, status="matched", evidence_id="skills[0]", reason="oob"),
            ]
        )
    )
    results = match_posting(extraction(required_skills=["Django", "Rust"]), PROFILE, fake)
    assert (results[0].status, results[0].reason) == ("partial", "first")
    assert (results[1].status, results[1].method) == ("missing", "validation")


def test_repeated_requirement_across_categories_is_counted_once():
    fake = FakeLLM(
        ModelJudgements(judgements=[ModelJudgement(requirement_index=0, status="missing", reason="r")])
    )
    ex = extraction(required_skills=["Microsoft Office Suite"], tech_stack=["microsoft office suite"])
    results = match_posting(ex, PROFILE, fake)
    assert len(results) == 1
    assert results[0].category == "required_skills"  # first category wins
    assert "0. (required_skills) Microsoft Office Suite" in fake.calls[0][1]
    assert "1." not in fake.calls[0][1]


def test_dedupe_uses_aliases_but_not_substrings():
    from analyzer.match import requirements_from

    ex = extraction(required_skills=["JavaScript", "SQL"], tech_stack=["JS", "NoSQL"])
    assert [r.text for r in requirements_from(ex)] == ["JavaScript", "SQL", "NoSQL"]


SAMPLE_PROJECT_YAML = """
projects:
  - name: "Library Checkout App (course team project)"
    description: "QA lead for a team Java library application with four modules; wrote the test strategy, documented defects, coordinated code reviews, verified bug fixes."
    technologies: ["Java", "JUnit", "software testing"]
"""


def sample_profile(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text(SAMPLE_PROJECT_YAML)
    return load_profile(p)


def one_judgement(**kw):
    base = dict(requirement_index=0, status="matched", evidence_id="projects[0]", reason="r")
    base.update(kw)
    return FakeLLM(ModelJudgements(judgements=[ModelJudgement(**base)]))


def test_write_test_cases_is_partial_not_matched(tmp_path):
    profile = sample_profile(tmp_path)
    assert "test cases" not in profile[0].text.lower()  # the entry does not state it
    # Model claims "matched" and invents a quote the entry does not contain.
    fake = one_judgement(evidence_quote="wrote test cases")
    result = match_posting(extraction(responsibilities=["Write test cases"]), profile, fake)[0]
    assert result.status == "partial"
    assert result.method == "validation"
    assert result.evidence_id == "projects[0]"  # still cited, so the user can see why
    assert result.evidence_quote is None
    assert "Downgraded" in result.reason


def test_matched_without_any_quote_is_downgraded(tmp_path):
    result = match_posting(
        extraction(responsibilities=["Write test cases"]), sample_profile(tmp_path), one_judgement()
    )[0]
    assert (result.status, result.method) == ("partial", "validation")


def test_too_short_quote_is_not_accepted(tmp_path):
    result = match_posting(
        extraction(responsibilities=["Write test cases"]),
        sample_profile(tmp_path),
        one_judgement(evidence_quote="a"),
    )[0]
    assert result.status == "partial"


def test_matched_with_real_quote_is_kept(tmp_path):
    fake = one_judgement(evidence_quote="QA lead  for a team JAVA library application")
    result = match_posting(
        extraction(responsibilities=["Lead a test team"]), sample_profile(tmp_path), fake
    )[0]
    assert (result.status, result.method) == ("matched", "model")
    assert result.evidence_quote.startswith("QA lead")


def test_partial_and_missing_verdicts_do_not_need_a_quote(tmp_path):
    fake = FakeLLM(
        ModelJudgements(
            judgements=[
                ModelJudgement(requirement_index=0, status="partial", evidence_id="projects[0]", reason="r"),
                ModelJudgement(requirement_index=1, status="missing", reason="r"),
            ]
        )
    )
    results = match_posting(
        extraction(responsibilities=["Write test cases", "Deploy to AWS"]), sample_profile(tmp_path), fake
    )
    assert [(r.status, r.method) for r in results] == [("partial", "model"), ("missing", "model")]


def test_empty_profile_marks_everything_missing_without_calling():
    fake = FakeLLM(None)
    results = match_posting(extraction(required_skills=["Python"]), [], fake)
    assert results[0].status == "missing"
    assert fake.calls == []


def test_extract_passes_posting_and_schema():
    expected = extraction(required_skills=["Python"])
    fake = FakeLLM(expected)
    assert extract_posting("We need Python.", fake) is expected
    _, user, schema = fake.calls[0]
    assert "We need Python." in user
    assert schema is PostingExtraction


def test_eligibility_items_are_never_matched_or_sent_to_the_model():
    from analyzer.match import requirements_from
    from analyzer.models import EligibilityItem

    ex = extraction(
        required_skills=["Python"],
        eligibility=[
            EligibilityItem(kind="gpa", text="at least 2.5 GPA"),
            EligibilityItem(kind="major", text="Computer Science, Python-heavy majors"),
        ],
    )
    assert [r.text for r in requirements_from(ex)] == ["Python"]
    fake = FakeLLM(None)
    results = match_posting(ex, PROFILE, fake)
    assert len(results) == 1
    assert fake.calls == []  # "Python" matched by token; eligibility text never reached a model


GIT_PROFILE = [ProfileItem(id="skills[0]", text="Git", terms=["Git"])]


def test_real_quote_that_names_something_else_is_downgraded():
    # Seen live on a real posting: "version control systems" matched from the quote "Git" using
    # outside knowledge. The quote is real but does not state the requirement.
    fake = FakeLLM(ModelJudgements(judgements=[ModelJudgement(
        requirement_index=0, status="matched", evidence_id="skills[0]", evidence_quote="Git",
        reason="Git is a version control system")]))
    [result] = match_posting(extraction(preferred_skills=["version control systems"]), GIT_PROFILE, fake)
    assert (result.status, result.method) == ("partial", "validation")
    assert result.evidence_id == "skills[0]"
    assert "shares no words" in result.reason


def test_quote_sharing_a_word_with_the_requirement_is_kept():
    fake = FakeLLM(ModelJudgements(judgements=[ModelJudgement(
        requirement_index=0, status="matched", evidence_id="skills[0]", evidence_quote="Git",
        reason="r")]))
    [result] = match_posting(extraction(preferred_skills=["Experience using Git workflows"]), GIT_PROFILE, fake)
    assert (result.status, result.method) == ("matched", "model")


def test_filler_words_alone_do_not_count_as_shared():
    from analyzer.match import quote_states_requirement

    assert not quote_states_requirement("strong experience with Git", "strong experience with Docker")
    assert quote_states_requirement("wrote unit tests", "Testing")  # tests/testing share a stem
    assert quote_states_requirement("JS", "JavaScript")  # aliases count
