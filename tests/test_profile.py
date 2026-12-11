from pathlib import Path

from analyzer.profile import load_profile

REPO = Path(__file__).resolve().parent.parent


def test_loads_items_with_stable_ids(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text(
        """
skills:
  - name: Python
    level: advanced
projects:
  - name: Tracker
    description: A habit tracker.
    technologies: [Flask, SQLite]
experience:
  - title: Intern
    organization: Acme
    dates: 2025
    highlights: [Wrote ETL jobs]
"""
    )
    items = {i.id: i for i in load_profile(p)}
    assert set(items) == {"skills[0]", "projects[0]", "experience[0]"}
    assert items["skills[0]"].terms == ["Python"]
    assert items["skills[0]"].text == "Python (advanced)"
    assert items["projects[0]"].terms == ["Flask", "SQLite"]
    assert "Wrote ETL jobs" in items["experience[0]"].text
    assert items["experience[0]"].terms == []


def test_template_placeholders_are_skipped(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text(
        """
skills:
  - name: "<SKILL, e.g. Python>"
    level: "<LEVEL>"
projects:
  - name: "<PROJECT NAME>"
    technologies: ["<TECH>"]
experience:
  - title: "<ROLE TITLE>"
    highlights: ["<WHAT YOU DID>"]
"""
    )
    assert load_profile(p) == []


def test_example_profile_loads():
    items = load_profile(REPO / "profile.example.yaml")
    assert items
    assert all("<" not in i.text for i in items)


def test_ids_keep_original_positions(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text("skills:\n  - name: '<SKILL>'\n  - name: Go\n")
    assert [i.id for i in load_profile(p)] == ["skills[1]"]


def test_certifications_are_citable(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text(
        "certifications:\n"
        '  - "Example Cloud Fundamentals Certificate"\n'
        '  - name: "CompTIA Security+"\n'
        '  - "<placeholder>"\n'
        "  - 42\n"
    )
    items = load_profile(p)
    assert [(i.id, i.text, i.terms) for i in items] == [
        ("certifications[0]", "Certification: Example Cloud Fundamentals Certificate",
         ["Example Cloud Fundamentals Certificate"]),
        ("certifications[1]", "Certification: CompTIA Security+", ["CompTIA Security+"]),
    ]
