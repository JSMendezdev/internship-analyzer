from datetime import date

from analyzer.applications import Application, StatusChange
from analyzer.tracker import progress_bar, render_entry, render_list


def app(status, history=(), applied=date(2026, 10, 1), **kw):
    return Application(
        company=kw.pop("company", "Acme"), role=kw.pop("role", "SWE Intern"), status=status,
        date_applied=applied,
        history=[StatusChange(status=s, date=date(2026, 10, 1)) for s in history], **kw,
    )


def test_submitted_fills_first_stage_only():
    assert progress_bar(app("submitted", ["submitted"])) == (
        "● Submitted ─ ○ Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer"
    )


def test_skipped_stage_stays_empty():
    a = app("interview", ["submitted", "under_review", "interview"])
    assert progress_bar(a) == "● Submitted ─ ● Under review ─ ○ Assessment ─ ● Interview ─ ○ Offer"


def test_offer_after_every_stage_is_full():
    a = app("offer", ["submitted", "under_review", "assessment", "interview", "offer"])
    assert progress_bar(a) == "● Submitted ─ ● Under review ─ ● Assessment ─ ● Interview ─ ● Offer"


def test_rejected_ends_bar_with_cross_at_stage_reached():
    a = app("rejected", ["submitted", "assessment", "rejected"])
    assert progress_bar(a) == "● Submitted ─ ○ Under review ─ ✕ Assessment"


def test_rejected_right_after_submitting():
    assert progress_bar(app("rejected", ["submitted", "rejected"])) == "✕ Submitted"


def test_withdrawn_ends_bar_like_rejected():
    a = app("withdrawn", ["submitted", "under_review", "interview", "withdrawn"])
    assert progress_bar(a) == "● Submitted ─ ● Under review ─ ○ Assessment ─ ✕ Interview"


def test_withdrawn_draft_was_never_submitted():
    assert progress_bar(app("withdrawn", ["draft", "withdrawn"], applied=None)) == "✕ (not submitted)"


def test_draft_has_empty_bar():
    a = app("draft", ["draft"], applied=None)
    assert progress_bar(a) == "○ Submitted ─ ○ Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer"


def test_hand_written_entry_without_history_counts_date_applied_as_submitted():
    assert progress_bar(app("under_review")) == (
        "● Submitted ─ ● Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer"
    )


def test_no_response_keeps_bar_at_stage_reached():
    a = app("no_response", ["submitted", "no_response"])
    assert progress_bar(a) == "● Submitted ─ ○ Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer"


def test_entry_shows_title_bar_status_and_last_checked():
    a = app("interview", ["submitted", "interview"], job_id="R-1", last_checked=date(2026, 11, 20))
    assert render_entry(3, a) == (
        "#3  Acme · SWE Intern · job R-1\n"
        "    ● Submitted ─ ○ Under review ─ ○ Assessment ─ ● Interview ─ ○ Offer\n"
        "    Interview · last checked 2026-11-20"
    )


def test_list_separates_entries_with_blank_line():
    a = app("draft", applied=None, company="A", role="R")
    b = app("rejected", ["submitted", "rejected"], company="B", role="R", last_checked=date(2026, 11, 2))
    assert render_list([(1, a), (2, b)]) == (
        "#1  A · R\n"
        "    ○ Submitted ─ ○ Under review ─ ○ Assessment ─ ○ Interview ─ ○ Offer\n"
        "    Draft · last checked never\n"
        "\n"
        "#2  B · R\n"
        "    ✕ Submitted\n"
        "    Rejected · last checked 2026-11-02"
    )
