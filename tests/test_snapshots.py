import logging
import os
import re
from datetime import date
from pathlib import Path

import pytest

from analyzer.applications import FileSnapshot
from analyzer.documents import DocumentError, read_document_text, remove_contact_details
from analyzer.snapshots import (
    MAX_SNAPSHOT_BYTES, SnapshotError, original_state, read_snapshot, save_snapshot, saved_copy_state,
)
from tests.pdf_helper import make_pdf

TODAY = date(2026, 12, 2)


def test_snapshot_saves_exact_copy_named_by_fingerprint(tmp_path):
    src = tmp_path / "resume.txt"
    src.write_text("Fictional résumé\nLanguages: Python, Java\n")
    store = tmp_path / "store"
    snap = save_snapshot(src, store, "resumes", TODAY)
    saved = store / snap.stored
    assert saved.read_bytes() == src.read_bytes()
    assert snap.stored == f"resumes/{snap.sha256}.txt"
    assert (snap.size, snap.saved_on, snap.original) == (src.stat().st_size, TODAY, str(src.resolve()))
    assert oct(saved.stat().st_mode & 0o777) == "0o600"  # only the owner can read it


def test_identical_files_are_stored_once(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("same text")
    b.write_text("same text")
    store = tmp_path / "store"
    s1 = save_snapshot(a, store, "resumes", TODAY)
    s2 = save_snapshot(b, store, "resumes", TODAY)
    assert s1.stored == s2.stored
    assert len(list((store / "resumes").iterdir())) == 1


def test_editing_the_original_does_not_change_the_saved_copy_and_is_detected(tmp_path):
    src = tmp_path / "resume.txt"
    src.write_text("version sent")
    store = tmp_path / "store"
    snap = save_snapshot(src, store, "resumes", TODAY)
    assert original_state(snap) == "unchanged"
    src.write_text("edited later")
    assert original_state(snap) == "changed"
    assert read_snapshot(snap, store).read_text() == "version sent"
    src.unlink()
    assert original_state(snap) == "not found"


def test_same_size_edit_is_still_detected(tmp_path):
    src = tmp_path / "resume.txt"
    src.write_text("aaaa")
    snap = save_snapshot(src, tmp_path / "store", "resumes", TODAY)
    src.write_text("bbbb")
    assert original_state(snap) == "changed"


def test_symlink_is_refused(tmp_path):
    secret = tmp_path / ".env"
    secret.write_text("ANTHROPIC_API_KEY=sk-ant-fake")
    link = tmp_path / "resume.txt"
    link.symlink_to(secret)
    with pytest.raises(SnapshotError, match="symbolic link"):
        save_snapshot(link, tmp_path / "store", "resumes", TODAY)
    assert not (tmp_path / "store").exists()


def test_oversized_missing_folder_and_wrong_type_are_refused(tmp_path):
    big = tmp_path / "big.txt"
    with open(big, "wb") as f:
        f.truncate(MAX_SNAPSHOT_BYTES + 1)
    with pytest.raises(SnapshotError, match="the limit is"):
        save_snapshot(big, tmp_path / "store", "resumes", TODAY)
    with pytest.raises(SnapshotError, match="file not found"):
        save_snapshot(tmp_path / "nope.pdf", tmp_path / "store", "resumes", TODAY)
    with pytest.raises(SnapshotError, match="not a regular file"):
        save_snapshot(tmp_path, tmp_path / "store", "resumes", TODAY)
    doc = tmp_path / "resume.docx"
    doc.write_bytes(b"PK")
    with pytest.raises(SnapshotError, match="PDF, .txt or .md"):
        save_snapshot(doc, tmp_path / "store", "resumes", TODAY)


def test_altered_saved_copy_is_refused(tmp_path):
    src = tmp_path / "posting.txt"
    src.write_text("Fictional posting")
    store = tmp_path / "store"
    snap = save_snapshot(src, store, "postings", TODAY)
    (store / snap.stored).write_text("tampered")
    with pytest.raises(SnapshotError, match="altered"):
        read_snapshot(snap, store)
    assert "altered" in saved_copy_state(snap, store)
    (store / snap.stored).unlink()
    assert "missing" in saved_copy_state(snap, store)


def test_saved_path_outside_the_store_is_never_read(tmp_path):
    (tmp_path / ".env").write_text("secret")
    snap = FileSnapshot(original="x", stored="../.env", sha256="0" * 64, size=6, saved_on=TODAY)
    store = tmp_path / "store"
    store.mkdir()
    with pytest.raises(SnapshotError, match="outside"):
        read_snapshot(snap, store)


def test_symlinked_saved_copy_is_never_read(tmp_path):
    store = tmp_path / "store"
    (store / "resumes").mkdir(parents=True)
    (store / "resumes" / "x.txt").symlink_to(store / "resumes" / "y.txt")
    snap = FileSnapshot(original="x", stored="resumes/x.txt", sha256="0" * 64, size=1, saved_on=TODAY)
    with pytest.raises(SnapshotError, match="outside"):
        read_snapshot(snap, store)


def test_pdf_and_text_documents_are_read(tmp_path):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(make_pdf(["Languages: Python, Java", "- Built a test suite"]))
    assert read_document_text(pdf) == "Languages: Python, Java\n- Built a test suite"
    md = tmp_path / "p.md"
    md.write_text("  Posting text \n")
    assert read_document_text(md) == "Posting text"


def test_unreadable_or_empty_documents_give_clear_errors(tmp_path):
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(DocumentError, match="could not read this PDF|no text found"):
        read_document_text(bad)
    empty = tmp_path / "empty.txt"
    empty.write_text("   \n")
    with pytest.raises(DocumentError, match="no text found"):
        read_document_text(empty)


def test_contact_details_are_removed_before_sending():
    text = "Pat Example | (212) 555-0147 | pat.example+jobs@example.edu | 2017–2022 | 635 tests"
    assert remove_contact_details(text) == "Pat Example | [phone] | [email] | 2017–2022 | 635 tests"


def test_pdf_repair_notes_are_not_printed(tmp_path, caplog):
    """Browser-saved PDFs often have slightly wrong offsets; pypdf repairs them and would
    print notes like "Ignoring wrong pointing object". The text must still come through."""
    data = make_pdf(["Languages: Python, Java"])
    # Point "startxref" 3 bytes off, as some browser-saved PDFs do; pypdf repairs it.
    data = re.sub(rb"startxref\n(\d+)", lambda m: b"startxref\n%d" % (int(m.group(1)) + 3), data)
    pdf = tmp_path / "browser.pdf"
    pdf.write_bytes(data)
    with caplog.at_level(logging.DEBUG, logger=""):  # record everything that reaches the root
        assert read_document_text(pdf) == "Languages: Python, Java"
    assert not [r for r in caplog.records if r.name.startswith("pypdf")]
