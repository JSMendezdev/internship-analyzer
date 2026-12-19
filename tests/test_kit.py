"""The application kit and saved answers: pure functions, no web, no API."""

import stat

import pytest

from analyzer.answers import MAX_ANSWERS, Answer, AnswersError, load_answers, save_answers
from analyzer.kit import build_kit


def result(requirement, status, evidence_id=None, evidence_text=None, category="required_skills", quote=None):
    return {"category": category, "requirement": requirement, "status": status, "evidence_id": evidence_id,
            "evidence_text": evidence_text, "evidence_quote": quote, "reason": "", "method": "token"}


REPORT = {
    "eligibility_to_check_yourself": [
        {"kind": "other", "text": "40 hours a week"},
        {"kind": "gpa", "text": "3.0 GPA minimum"},
    ],
    "results": [
        result("Python", "matched", "skills[3]", "Python"),
        result("python", "matched", "skills[3]", "Python", category="tech_stack"),  # same pair again
        result("Docker", "missing"),
        result("Kubernetes", "missing", category="preferred_skills"),
        result("Object-oriented design", "partial", "skills[9]", "Object-oriented programming"),
        result("Lead a test effort", "matched", "projects[0]", "Finance Manager", category="responsibilities",
               quote="Test Team Lead"),
        result("Rust", "matched"),  # a verdict with no cited evidence must never be shown as yours
    ],
}


def test_missing_required_skills_are_called_out_and_preferred_ones_are_not():
    assert build_kit(REPORT)["missing_required"] == ["Docker"]


def test_conditions_that_end_applications_come_first_and_are_marked():
    conditions = build_kit(REPORT)["conditions"]
    assert [(c["kind"], c["careful"]) for c in conditions] == [("gpa", True), ("other", False)]


def test_nothing_is_suggested_without_cited_evidence():
    kit = build_kit(REPORT)
    shown = [p["requirement"] for p in kit["points"]]
    assert "Rust" not in shown and "Docker" not in shown
    assert "Rust" not in kit["skills_text"] and "Rust" not in kit["points_text"]


def test_points_list_matched_first_without_repeats_and_prefer_the_quote():
    points = build_kit(REPORT)["points"]
    assert [(p["status"], p["requirement"], p["evidence"]) for p in points] == [
        ("matched", "Python", "Python"),
        ("matched", "Lead a test effort", "Test Team Lead"),
        ("partial", "Object-oriented design", "Object-oriented programming"),
    ]


def test_the_skills_line_uses_your_wording_and_only_full_matches():
    kit = build_kit(REPORT)
    assert kit["skills"] == ["Python"]  # not the partial, not the project, not repeated
    assert "Object-oriented" not in kit["points_text"]  # the copy text holds matched lines only


def test_an_empty_or_odd_report_gives_an_empty_kit():
    kit = build_kit({"results": [None, {"status": "matched"}], "eligibility_to_check_yourself": None})
    assert kit["points"] == [] and kit["skills_text"] == "" and kit["conditions"] == []


def test_answers_round_trip_in_a_private_file(tmp_path):
    path = tmp_path / "application_answers.yaml"
    assert load_answers(path) == []
    save_answers(path, [Answer(label="School", text="Example College: B.S. “CS”\nline two")])
    assert load_answers(path) == [Answer(label="School", text="Example College: B.S. “CS”\nline two")]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not list(tmp_path.glob(".answers-*"))  # no temporary file left behind


def test_a_damaged_answers_file_is_reported_not_ignored(tmp_path):
    path = tmp_path / "application_answers.yaml"
    for bad in ("just text", "- label: x\n", "- label: x\n  text: y\n  extra: z\n", "- [1, 2]\n", "{unclosed"):
        path.write_text(bad)
        with pytest.raises(AnswersError):
            load_answers(path)


def test_too_many_answers_are_refused_before_writing(tmp_path):
    path = tmp_path / "application_answers.yaml"
    many = [Answer(label=f"q{i}", text="a") for i in range(MAX_ANSWERS + 1)]
    with pytest.raises(AnswersError):
        save_answers(path, many)
    assert not path.exists()
