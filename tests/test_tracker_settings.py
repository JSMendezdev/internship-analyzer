import pytest

from analyzer.applications import ApplicationsError
from analyzer.tracker_settings import TrackerSettings, load_or_create_settings


def answers(*replies):
    it = iter(replies)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return next(it)

    ask.asked = asked
    return ask


def test_defaults_when_nobody_is_asked(tmp_path, capsys):
    p = tmp_path / "s.yaml"
    s = load_or_create_settings(p)
    assert s == TrackerSettings(archive_closed=False, show_archived_count=True,
                                no_response_rule=False, no_response_weeks=6)
    assert p.exists()
    assert f"Saved settings to {p}" in capsys.readouterr().out


def test_asked_once_then_read_from_file(tmp_path):
    p = tmp_path / "s.yaml"
    ask = answers("y", "n", "yes", "4")
    s = load_or_create_settings(p, ask)
    assert s == TrackerSettings(archive_closed=True, show_archived_count=False,
                                no_response_rule=True, no_response_weeks=4)
    assert "rejected or withdrawn" in ask.asked[0]
    assert len(ask.asked) == 4
    again = answers()  # would fail if asked anything
    assert load_or_create_settings(p, again) == s


def test_blank_answers_take_defaults_and_skip_follow_ups(tmp_path):
    ask = answers("", "")
    s = load_or_create_settings(tmp_path / "s.yaml", ask)
    assert s == TrackerSettings()
    assert len(ask.asked) == 2  # no count or weeks question when the feature is off


def test_unclear_answers_are_asked_again(tmp_path):
    ask = answers("maybe", "y", "", "n")
    s = load_or_create_settings(tmp_path / "s.yaml", ask)
    assert s.archive_closed is True
    assert len(ask.asked) == 4


def test_settings_file_is_commented_and_editable(tmp_path):
    p = tmp_path / "s.yaml"
    load_or_create_settings(p)
    text = p.read_text()
    assert "archive_closed: false" in text and "Nothing is deleted" in text
    p.write_text(text.replace("archive_closed: false", "archive_closed: true"))
    assert load_or_create_settings(p).archive_closed is True


def test_bad_setting_gives_clear_error(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("archive_closd: true\n")
    with pytest.raises(ApplicationsError, match="archive_closd"):
        load_or_create_settings(p)
    p.write_text("no_response_weeks: 0\n")
    with pytest.raises(ApplicationsError, match="no_response_weeks"):
        load_or_create_settings(p)
