from datetime import date
from pathlib import Path

import pytest

from analyzer.applications import (
    STATUSES, Application, ApplicationsError, StatusChange, load_applications, save_applications,
)

REPO = Path(__file__).resolve().parent.parent


def test_status_list_is_fixed():
    assert STATUSES == [
        "draft", "submitted", "under_review", "assessment", "interview",
        "offer", "rejected", "withdrawn", "no_response",
    ]


def test_example_file_loads():
    apps = load_applications(REPO / "applications.example.yaml")
    assert [a.company for a in apps] == ["Example Robotics", "Sample Bank", "Placeholder Labs"]
    first = apps[0]
    assert first.status == "interview"
    assert first.date_applied == date(2026, 10, 1)
    assert first.report == "output/example-robotics.json"
    assert [h.status for h in first.history] == ["submitted", "under_review", "interview"]


def test_missing_or_empty_file_means_no_applications(tmp_path):
    assert load_applications(tmp_path / "nope.yaml") == []
    (tmp_path / "empty.yaml").write_text("")
    assert load_applications(tmp_path / "empty.yaml") == []


def test_unknown_status_is_rejected_with_clear_error(tmp_path):
    p = tmp_path / "apps.yaml"
    p.write_text("applications:\n- company: Acme\n  role: Intern\n  status: pending\n")
    with pytest.raises(ApplicationsError) as exc:
        load_applications(p)
    msg = str(exc.value)
    assert "entry 1 (Acme)" in msg
    assert "unknown status 'pending'" in msg
    assert "draft, submitted, under_review" in msg


def test_unknown_status_in_history_is_rejected(tmp_path):
    p = tmp_path / "apps.yaml"
    p.write_text(
        "applications:\n- company: Acme\n  role: Intern\n  status: submitted\n"
        "  history:\n  - status: ghosted\n    date: 2026-01-01\n"
    )
    with pytest.raises(ApplicationsError, match="history.0.status: unknown status 'ghosted'"):
        load_applications(p)


def test_missing_required_field_is_reported(tmp_path):
    p = tmp_path / "apps.yaml"
    p.write_text("applications:\n- company: Acme\n  status: draft\n")
    with pytest.raises(ApplicationsError, match="role: required but missing"):
        load_applications(p)


def test_file_is_read_with_safe_load(tmp_path):
    p = tmp_path / "apps.yaml"
    p.write_text("applications: !!python/object/apply:os.system ['echo hi']\n")
    with pytest.raises(Exception) as exc:
        load_applications(p)
    assert "could not determine a constructor" in str(exc.value)


def test_save_then_load_round_trip(tmp_path):
    p = tmp_path / "apps.yaml"
    apps = [
        Application(
            company="Acme", role="Intern", status="submitted", date_applied=date(2026, 11, 1),
            history=[StatusChange(status="submitted", date=date(2026, 11, 1))],
        )
    ]
    save_applications(p, apps)
    assert load_applications(p) == apps
    text = p.read_text()
    assert "date_applied: 2026-11-01" in text  # plain dates, readable by hand
    assert "link" not in text  # empty fields are left out
    assert list(tmp_path.iterdir()) == [p]  # no temporary file left behind


def test_real_files_are_git_ignored():
    ignored = (REPO / ".gitignore").read_text().splitlines()
    assert "applications.yaml" in ignored
    assert "tracker_settings.yaml" in ignored
