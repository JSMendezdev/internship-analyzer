from datetime import date

import pytest

from analyzer.applications import load_applications
from analyzer.track import main

TODAY = date(2026, 11, 30)


def run(tmp_path, *argv, today=TODAY):
    settings = tmp_path / "settings.yaml"
    if not settings.exists():
        settings.write_text("archive_closed: false\n")
    return main(["--file", str(tmp_path / "apps.yaml"), "--settings", str(settings), *argv], today=today)


def test_add_creates_file_with_defaults(tmp_path, capsys):
    assert run(tmp_path, "add", "--company", "Acme", "--role", "SWE Intern", "--job-id", "J1",
               "--resume", "resume_v2.pdf", "--report", "output/acme.json") == 0
    assert capsys.readouterr().out == (
        "Added #1: Acme · SWE Intern (Submitted)\n"
        "  Résumé 'resume_v2.pdf' not found; recorded the name only.\n"
    )
    [a] = load_applications(tmp_path / "apps.yaml")
    assert (a.status, a.date_applied, a.last_checked) == ("submitted", TODAY, TODAY)
    assert (a.job_id, a.resume_sent, a.report) == ("J1", "resume_v2.pdf", "output/acme.json")
    assert [(h.status, h.date) for h in a.history] == [("submitted", TODAY)]


def test_add_draft_has_no_application_date(tmp_path):
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--status", "draft")
    [a] = load_applications(tmp_path / "apps.yaml")
    assert a.date_applied is None


def test_add_with_explicit_date(tmp_path):
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--applied", "2026-11-02")
    [a] = load_applications(tmp_path / "apps.yaml")
    assert a.date_applied == date(2026, 11, 2)
    assert a.history[0].date == date(2026, 11, 2)


def test_unknown_status_is_refused_on_the_command_line(tmp_path, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, "add", "--company", "Acme", "--role", "R", "--status", "pending")
    assert "invalid choice: 'pending'" in capsys.readouterr().err


def test_bad_date_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, "add", "--company", "Acme", "--role", "R", "--applied", "Nov 2")
    assert "not a date in YYYY-MM-DD form" in capsys.readouterr().err


def test_update_changes_status_history_and_last_checked(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "R", today=date(2026, 11, 1))
    capsys.readouterr()
    assert run(tmp_path, "update", "1", "interview", "--note", "Phone screen Friday") == 0
    assert capsys.readouterr().out == (
        "Updated #1: Acme · R (Submitted → Interview, checked 2026-11-30)\n"
    )
    [a] = load_applications(tmp_path / "apps.yaml")
    assert a.status == "interview"
    assert a.last_checked == TODAY
    assert [(h.status, h.date) for h in a.history] == [
        ("submitted", date(2026, 11, 1)), ("interview", TODAY),
    ]
    assert a.notes == "2026-11-30: Phone screen Friday"


def test_update_with_same_status_only_records_the_check(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "R", today=date(2026, 11, 1))
    capsys.readouterr()
    run(tmp_path, "update", "1", "submitted")
    assert "still Submitted, checked 2026-11-30" in capsys.readouterr().out
    [a] = load_applications(tmp_path / "apps.yaml")
    assert len(a.history) == 1
    assert a.last_checked == TODAY


def test_update_unknown_number(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "R")
    assert run(tmp_path, "update", "5", "offer") == 1
    assert "No application #5; there are 1." in capsys.readouterr().err


def test_list_empty(tmp_path, capsys):
    assert run(tmp_path, "list") == 0
    assert capsys.readouterr().out.startswith("No applications yet.")


def test_list_shows_progress_bars(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--job-id", "J1", today=date(2026, 11, 1))
    run(tmp_path, "add", "--company", "Beta", "--role", "Q", today=date(2026, 11, 2))
    run(tmp_path, "update", "2", "rejected", today=date(2026, 11, 20))
    capsys.readouterr()
    run(tmp_path, "list")
    assert capsys.readouterr().out == (
        "#1  Acme · R · job J1\n"
        "    ● Submitted ─ ○ Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer\n"
        "    Submitted · last checked 2026-11-01\n"
        "\n"
        "#2  Beta · Q\n"
        "    ✕ Submitted\n"
        "    Rejected · last checked 2026-11-20\n"
    )


def test_invalid_file_gives_clear_error(tmp_path, capsys):
    (tmp_path / "apps.yaml").write_text("applications:\n- company: A\n  role: R\n  status: pending\n")
    assert run(tmp_path, "list") == 1
    assert "unknown status 'pending'" in capsys.readouterr().err


def three_apps(tmp_path):
    run(tmp_path, "add", "--company", "A", "--role", "R")
    run(tmp_path, "add", "--company", "B", "--role", "R")
    run(tmp_path, "add", "--company", "C", "--role", "R")
    run(tmp_path, "update", "2", "offer")
    run(tmp_path, "update", "3", "interview")


def titles(out):
    return [line for line in out.splitlines() if line.startswith("#")]


def test_status_filter_keeps_file_numbers(tmp_path, capsys):
    three_apps(tmp_path)
    capsys.readouterr()
    run(tmp_path, "list", "--status", "offer")
    assert titles(capsys.readouterr().out) == ["#2  B · R"]


def test_status_filter_can_be_repeated(tmp_path, capsys):
    three_apps(tmp_path)
    capsys.readouterr()
    run(tmp_path, "list", "--status", "offer", "--status", "interview")
    assert titles(capsys.readouterr().out) == ["#2  B · R", "#3  C · R"]


def test_status_filter_with_no_matches(tmp_path, capsys):
    three_apps(tmp_path)
    capsys.readouterr()
    run(tmp_path, "list", "--status", "assessment")
    assert capsys.readouterr().out == "No applications with status assessment.\n"


def test_status_filter_rejects_unknown_status(tmp_path, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, "list", "--status", "hired")
    assert "invalid choice: 'hired'" in capsys.readouterr().err


def closed_apps(tmp_path, settings_text):
    (tmp_path / "settings.yaml").write_text(settings_text)
    run(tmp_path, "add", "--company", "A", "--role", "R")
    run(tmp_path, "add", "--company", "B", "--role", "R")
    run(tmp_path, "add", "--company", "C", "--role", "R")
    run(tmp_path, "update", "1", "rejected")
    run(tmp_path, "update", "3", "withdrawn")


def test_archive_off_keeps_rejected_and_withdrawn_on_main_list(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: false\n")
    capsys.readouterr()
    run(tmp_path, "list")
    out = capsys.readouterr().out
    assert titles(out) == ["#1  A · R", "#2  B · R", "#3  C · R"]
    assert "archived" not in out


def test_archive_on_moves_closed_off_main_list_with_count(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: true\nshow_archived_count: true\n")
    capsys.readouterr()
    run(tmp_path, "list")
    out = capsys.readouterr().out
    assert titles(out) == ["#2  B · R"]
    assert out.endswith(
        "\n\n2 archived (rejected, withdrawn or no response). "
        "See them with: python -m analyzer.track list --archived\n"
    )


def test_archive_count_can_be_hidden(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: true\nshow_archived_count: false\n")
    capsys.readouterr()
    run(tmp_path, "list")
    out = capsys.readouterr().out
    assert titles(out) == ["#2  B · R"]
    assert "archived" not in out


def test_archived_view_shows_only_archived_and_nothing_is_deleted(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: true\n")
    capsys.readouterr()
    run(tmp_path, "list", "--archived")
    assert titles(capsys.readouterr().out) == ["#1  A · R", "#3  C · R"]
    assert len(load_applications(tmp_path / "apps.yaml")) == 3


def test_turning_archive_off_brings_entries_back(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: true\n")
    (tmp_path / "settings.yaml").write_text("archive_closed: false\n")
    capsys.readouterr()
    run(tmp_path, "list")
    assert len(titles(capsys.readouterr().out)) == 3


def test_status_filter_finds_archived_entries(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: true\n")
    capsys.readouterr()
    run(tmp_path, "list", "--status", "rejected")
    assert titles(capsys.readouterr().out) == ["#1  A · R"]


def test_all_archived_main_list(tmp_path, capsys):
    (tmp_path / "settings.yaml").write_text("archive_closed: true\nshow_archived_count: true\n")
    run(tmp_path, "add", "--company", "A", "--role", "R")
    run(tmp_path, "update", "1", "rejected")
    capsys.readouterr()
    run(tmp_path, "list")
    assert capsys.readouterr().out.startswith("No active applications.\n\n1 archived")


def test_archived_view_when_archiving_is_off(tmp_path, capsys):
    closed_apps(tmp_path, "archive_closed: false\n")
    capsys.readouterr()
    run(tmp_path, "list", "--archived")
    assert capsys.readouterr().out == "No archived applications (archiving is off in your settings).\n"


def test_first_run_asks_settings_questions(tmp_path, capsys):
    replies = iter(["y", "y", "n"])
    main(["--file", str(tmp_path / "apps.yaml"), "--settings", str(tmp_path / "new.yaml"), "list"],
         today=TODAY, ask=lambda prompt: next(replies))
    assert "archive_closed: true" in (tmp_path / "new.yaml").read_text()
    assert "First run" in capsys.readouterr().out


RULE_ON = "archive_closed: false\nno_response_rule: true\nno_response_weeks: 6\n"


def test_no_response_rule_marks_stale_applications(tmp_path, capsys):
    (tmp_path / "settings.yaml").write_text(RULE_ON)
    run(tmp_path, "add", "--company", "Old", "--role", "R", "--applied", "2026-10-19")  # 6 weeks ago
    run(tmp_path, "add", "--company", "New", "--role", "R", "--applied", "2026-10-20")  # 1 day short
    capsys.readouterr()
    run(tmp_path, "list")
    out = capsys.readouterr().out
    assert out.startswith(
        "Marked #1 Old · R as No response (no update since 2026-10-19, 6+ weeks).\n\n#1  Old · R\n"
    )
    assert "    No response · last checked 2026-11-30" in out
    old, new = load_applications(tmp_path / "apps.yaml")  # the change is saved
    assert (old.status, old.history[-1].status, old.history[-1].date) == ("no_response", "no_response", TODAY)
    assert new.status == "submitted"


def test_no_response_counts_from_last_status_change_not_last_check(tmp_path, capsys):
    (tmp_path / "settings.yaml").write_text(RULE_ON)
    run(tmp_path, "add", "--company", "A", "--role", "R", "--applied", "2026-09-01")
    run(tmp_path, "update", "1", "interview", today=date(2026, 11, 1))  # a real status change
    run(tmp_path, "update", "1", "interview", today=date(2026, 11, 29))  # just a check
    capsys.readouterr()
    run(tmp_path, "list")
    assert load_applications(tmp_path / "apps.yaml")[0].status == "interview"  # 4 weeks since change
    run(tmp_path, "list", today=date(2026, 12, 13))
    assert load_applications(tmp_path / "apps.yaml")[0].status == "no_response"  # 6 weeks


def test_no_response_rule_leaves_drafts_offers_and_closed_alone(tmp_path):
    (tmp_path / "settings.yaml").write_text(RULE_ON)
    run(tmp_path, "add", "--company", "D", "--role", "R", "--status", "draft", today=date(2026, 1, 1))
    run(tmp_path, "add", "--company", "O", "--role", "R", "--status", "offer", "--applied", "2026-01-01")
    run(tmp_path, "add", "--company", "X", "--role", "R", "--status", "rejected", "--applied", "2026-01-01")
    run(tmp_path, "list")
    assert [a.status for a in load_applications(tmp_path / "apps.yaml")] == ["draft", "offer", "rejected"]


def test_no_response_rule_off_by_setting(tmp_path):
    run(tmp_path, "add", "--company", "A", "--role", "R", "--applied", "2026-01-01")
    run(tmp_path, "list")
    assert load_applications(tmp_path / "apps.yaml")[0].status == "submitted"


def test_no_response_is_archived_when_archiving_is_on(tmp_path, capsys):
    (tmp_path / "settings.yaml").write_text(
        "archive_closed: true\nshow_archived_count: true\nno_response_rule: true\nno_response_weeks: 2\n"
    )
    run(tmp_path, "add", "--company", "A", "--role", "R", "--applied", "2026-11-01")
    run(tmp_path, "add", "--company", "B", "--role", "R")
    capsys.readouterr()
    run(tmp_path, "list")
    out = capsys.readouterr().out
    assert "Marked #1 A · R as No response (no update since 2026-11-01, 2+ weeks)." in out
    assert titles(out) == ["#2  B · R"]
    assert "1 archived" in out
    run(tmp_path, "list", "--archived")
    assert titles(capsys.readouterr().out) == ["#1  A · R"]


# --- saved résumé and posting copies, show, why -------------------------------------------

from analyzer.models import ModelJudgements, PostingExtraction  # noqa: E402


def files(tmp_path):
    resume = tmp_path / "resume.txt"
    resume.write_text("Fictional résumé\nLanguages: Python, Java\n")
    posting = tmp_path / "posting.txt"
    posting.write_text("Fictional posting. Required: Python.")
    return resume, posting


def test_add_with_files_saves_copies(tmp_path, capsys):
    resume, posting = files(tmp_path)
    assert run(tmp_path, "add", "--company", "Acme", "--role", "R",
               "--resume", str(resume), "--posting", str(posting)) == 0
    out = capsys.readouterr().out
    assert "Saved a copy of the résumé: resume.txt" in out
    assert "Saved a copy of the posting: posting.txt" in out
    [a] = load_applications(tmp_path / "apps.yaml")
    assert a.resume_sent == "resume.txt"
    store = tmp_path / "application_files"
    assert (store / a.resume_file.stored).read_bytes() == resume.read_bytes()
    assert (store / a.posting_file.stored).read_bytes() == posting.read_bytes()


def test_add_refuses_a_bad_file_and_adds_nothing(tmp_path, capsys):
    secret = tmp_path / ".env"
    secret.write_text("x")
    link = tmp_path / "resume.txt"
    link.symlink_to(secret)
    assert run(tmp_path, "add", "--company", "Acme", "--role", "R", "--resume", str(link)) == 1
    assert "symbolic link" in capsys.readouterr().err
    assert load_applications(tmp_path / "apps.yaml") == []


def test_attach_backfills_an_existing_entry(tmp_path, capsys):
    resume, posting = files(tmp_path)
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--resume", "old_name.pdf")
    assert "recorded the name only" in capsys.readouterr().out
    assert run(tmp_path, "attach", "1", "--resume", str(resume), "--posting", str(posting)) == 0
    [a] = load_applications(tmp_path / "apps.yaml")
    assert a.resume_file is not None and a.posting_file is not None
    assert a.resume_sent == "resume.txt"
    assert run(tmp_path, "attach", "1") == 1
    assert run(tmp_path, "attach", "9", "--resume", str(resume)) == 1


def test_attach_again_says_it_replaced_the_earlier_file(tmp_path, capsys):
    resume, posting = files(tmp_path)
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--resume", str(resume))
    other = tmp_path / "resume2.txt"
    other.write_text("another version")
    capsys.readouterr()
    run(tmp_path, "attach", "1", "--resume", str(other))
    assert "replaced the résumé recorded before" in capsys.readouterr().out


def test_show_reports_saved_copies_and_a_changed_original(tmp_path, capsys):
    resume, posting = files(tmp_path)
    run(tmp_path, "add", "--company", "Acme", "--role", "R", "--job-id", "J1",
        "--resume", str(resume), "--posting", str(posting), "--notes", "first line")
    resume.write_text("edited after sending")
    capsys.readouterr()
    assert run(tmp_path, "show", "1") == 0
    out = capsys.readouterr().out
    assert "#1  Acme · R" in out and "Job ID: J1" in out
    assert "Résumé: resume.txt" in out
    assert "(intact)" in out
    assert "CHANGED since saved" in out
    assert "unchanged since saved" in out  # the posting
    assert "first line" in out


def test_why_runs_with_a_fake_model(tmp_path, capsys):
    resume, posting = files(tmp_path)
    run(tmp_path, "add", "--company", "Acme", "--role", "R",
        "--resume", str(resume), "--posting", str(posting))
    replies = [
        PostingExtraction(required_skills=["Python"], preferred_skills=[], responsibilities=[],
                          tech_stack=[], eligibility=[]),
    ]

    def fake(system, user, schema):
        assert schema is PostingExtraction  # Python matches in code: no matching call needed
        return replies.pop(0)

    capsys.readouterr()
    assert main(["--file", str(tmp_path / "apps.yaml"), "--settings", str(tmp_path / "settings.yaml"),
                 "why", "1"], today=TODAY, llm_call=fake) == 0
    out = capsys.readouterr().out
    assert "Why #1 may have stood out: Acme · R" in out
    assert '✓ Python — "Languages: Python, Java"' in out


def test_why_without_saved_files_explains_how_to_attach(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "R")
    assert run(tmp_path, "why", "1") == 1
    assert "track attach NUMBER --posting FILE --resume FILE" in capsys.readouterr().err


def test_same_job_id_twice_is_refused(tmp_path, capsys):
    run(tmp_path, "add", "--company", "Acme", "--role", "SWE Intern", "--job-id", "J1")
    capsys.readouterr()
    assert run(tmp_path, "add", "--company", "acme ", "--role", "Software Intern", "--job-id", "j1") == 1
    err = capsys.readouterr().err
    assert "Already recorded as #1: Acme · SWE Intern (job ID J1). Nothing added." in err
    assert "--allow-duplicate" in err
    assert len(load_applications(tmp_path / "apps.yaml")) == 1


def test_different_job_ids_at_one_company_are_fine(tmp_path):
    run(tmp_path, "add", "--company", "Acme", "--role", "SWE Intern", "--job-id", "R1")
    assert run(tmp_path, "add", "--company", "Acme", "--role", "SWE Intern", "--job-id", "R2") == 0
    assert len(load_applications(tmp_path / "apps.yaml")) == 2


def test_same_role_without_job_ids_is_refused_unless_allowed(tmp_path):
    run(tmp_path, "add", "--company", "Acme", "--role", "R")
    assert run(tmp_path, "add", "--company", "Acme", "--role", "r") == 1
    assert run(tmp_path, "add", "--company", "Acme", "--role", "r", "--allow-duplicate") == 0
    assert len(load_applications(tmp_path / "apps.yaml")) == 2


def test_saved_file_has_no_yaml_anchors(tmp_path):
    run(tmp_path, "add", "--company", "Acme", "--role", "R")  # same date in three fields
    text = (tmp_path / "apps.yaml").read_text()
    assert "&id" not in text and "*id" not in text
    assert text.count("2026-11-30") == 3
