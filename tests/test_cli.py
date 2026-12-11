import json

from analyzer.cli import analyze_folder
from analyzer.models import EligibilityItem, ModelJudgement, ModelJudgements, PostingExtraction


def fake_llm(system, user, schema):
    if "BROKEN" in user:
        raise RuntimeError("boom")
    if schema is PostingExtraction:
        return PostingExtraction(
            required_skills=["Python", "Docker"], preferred_skills=[], responsibilities=[], tech_stack=[],
            eligibility=[EligibilityItem(kind="gpa", text="at least 2.5 GPA")],
        )
    return ModelJudgements(judgements=[ModelJudgement(requirement_index=0, status="missing", reason="r")])


def setup(tmp_path):
    postings = tmp_path / "postings"
    postings.mkdir()
    profile = tmp_path / "profile.yaml"
    profile.write_text("skills:\n  - name: Python\n")
    return postings, profile, tmp_path / "out"


def test_writes_one_report_per_posting(tmp_path):
    postings, profile, out = setup(tmp_path)
    (postings / "acme.txt").write_text("Acme wants Python and Docker.")
    assert analyze_folder(postings, profile, out, fake_llm) == 0
    report = json.loads((out / "acme.json").read_text())
    assert report["summary"] == {"matched": 1, "partial": 0, "missing": 1}
    assert report["results"][0]["evidence_id"] == "skills[0]"


def test_one_failure_does_not_stop_the_run(tmp_path):
    postings, profile, out = setup(tmp_path)
    (postings / "a_bad.txt").write_text("BROKEN")
    (postings / "b_good.txt").write_text("fine")
    assert analyze_folder(postings, profile, out, fake_llm) == 1
    assert "error" in json.loads((out / "a_bad.json").read_text())
    assert "results" in json.loads((out / "b_good.json").read_text())


def test_no_postings_returns_error(tmp_path):
    postings, profile, out = setup(tmp_path)
    assert analyze_folder(postings, profile, out, fake_llm) == 1


def test_eligibility_is_listed_separately_and_not_matched(tmp_path, capsys):
    postings, profile, out = setup(tmp_path)
    (postings / "acme.txt").write_text("Acme wants Python and Docker. 2.5 GPA required.")
    analyze_folder(postings, profile, out, fake_llm)
    report = json.loads((out / "acme.json").read_text())
    assert report["eligibility_to_check_yourself"] == [{"kind": "gpa", "text": "at least 2.5 GPA"}]
    assert all("GPA" not in r["requirement"] for r in report["results"])  # not in skill matches
    assert sum(report["summary"].values()) == len(report["results"]) == 2  # counts exclude eligibility
    assert "check yourself [gpa]: at least 2.5 GPA" in capsys.readouterr().out


def test_extraction_schema_with_eligibility_is_valid_for_the_api():
    from anthropic.lib._parse._transform import transform_schema

    transform_schema(PostingExtraction)


def test_llm_failure_gets_a_one_line_failed_report_and_run_continues(tmp_path, capsys):
    from analyzer.llm import LLMError

    def flaky(system, user, schema):
        if "RATELIMITED" in user:
            raise LLMError("Rate limit reached; wait a bit and run again.")
        return fake_llm(system, user, schema)

    postings, profile, out = setup(tmp_path)
    (postings / "a_limited.txt").write_text("RATELIMITED")
    (postings / "b_ok.txt").write_text("fine")
    assert analyze_folder(postings, profile, out, flaky) == 1
    report = json.loads((out / "a_limited.json").read_text())
    assert report == {
        "posting": "a_limited.txt",
        "status": "failed",
        "error": "Rate limit reached; wait a bit and run again.",
    }
    assert "results" in json.loads((out / "b_ok.json").read_text())  # next posting still ran
    assert "a_limited.txt: FAILED - Rate limit reached" in capsys.readouterr().out


def test_unexpected_errors_are_one_line_with_their_type(tmp_path):
    def broken(system, user, schema):
        raise ValueError("bad\nthing\n  happened")

    postings, profile, out = setup(tmp_path)
    (postings / "a.txt").write_text("x")
    assert analyze_folder(postings, profile, out, broken) == 1
    assert json.loads((out / "a.json").read_text())["error"] == "ValueError: bad thing happened"


def test_symlinked_posting_is_skipped_and_never_sent(tmp_path):
    secret = tmp_path / "outside.env"
    secret.write_text("ANTHROPIC_API_KEY=TOPSECRET")
    sent = []

    def recording(system, user, schema):
        sent.append(user)
        return fake_llm(system, user, schema)

    postings, profile, out = setup(tmp_path)
    (postings / "a_link.txt").symlink_to(secret)
    (postings / "b_real.txt").write_text("Acme wants Python.")
    assert analyze_folder(postings, profile, out, recording) == 1
    assert not any("TOPSECRET" in u for u in sent)  # the linked file was never read
    assert "symbolic link" in json.loads((out / "a_link.json").read_text())["error"]
    assert "results" in json.loads((out / "b_real.json").read_text())  # the run continued


def test_oversized_posting_is_skipped_without_an_api_call(tmp_path):
    from analyzer.cli import MAX_POSTING_BYTES

    def must_not_be_called(system, user, schema):
        raise AssertionError("API called for an oversized file")

    postings, profile, out = setup(tmp_path)
    (postings / "huge.txt").write_text("x" * (MAX_POSTING_BYTES + 1))
    assert analyze_folder(postings, profile, out, must_not_be_called) == 1
    assert "the limit is" in json.loads((out / "huge.json").read_text())["error"]


def test_api_key_never_appears_in_printed_or_saved_errors(tmp_path, capsys, monkeypatch):
    from analyzer.llm import LLMError

    key = "sk-ant-api03-FAKEKEYFORTESTS1234567890"
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)

    def leaky(system, user, schema):
        if "a" in user:
            raise ValueError(f"request with key {key} failed")  # an unexpected error quoting the key
        raise LLMError("upstream said: sk-ant-other-KEY-SHAPED-9876")  # any key-shaped text

    postings, profile, out = setup(tmp_path)
    (postings / "a.txt").write_text("a")
    (postings / "b.txt").write_text("b")
    analyze_folder(postings, profile, out, leaky)
    shown = capsys.readouterr().out
    saved = (out / "a.json").read_text() + (out / "b.json").read_text()
    for text in (shown, saved):
        assert "sk-ant-" not in text and key not in text
        assert "[REDACTED]" in text


def test_redaction_also_catches_a_key_of_any_shape(monkeypatch):
    from analyzer.llm import redact_secrets

    monkeypatch.setenv("ANTHROPIC_API_KEY", "custom-proxy-token-ABC123")
    assert redact_secrets("token custom-proxy-token-ABC123 rejected") == "token [REDACTED] rejected"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "short")  # too short to replace safely
    assert redact_secrets("a short message") == "a short message"


def test_matching_failure_keeps_the_saved_extraction(tmp_path):
    def fails_on_matching(system, user, schema):
        if schema is PostingExtraction:
            return fake_llm(system, user, schema)
        raise RuntimeError("network down")

    postings, profile, out = setup(tmp_path)
    (postings / "a.txt").write_text("x")
    assert analyze_folder(postings, profile, out, fails_on_matching) == 1
    assert (out / "a.extraction.json").exists()  # not paid for twice on the next run


def test_deadlines_and_program_dates_are_listed_with_eligibility_and_not_matched(tmp_path, capsys):
    import pytest
    from pydantic import ValidationError

    def with_dates(system, user, schema):
        if schema is PostingExtraction:
            return PostingExtraction(
                required_skills=["Python"], preferred_skills=[], responsibilities=[], tech_stack=[],
                eligibility=[
                    EligibilityItem(kind="deadline", text="Application Deadline: November 13, 2026"),
                    EligibilityItem(kind="program_dates", text="Option 1: May 24, 2027 – August 6, 2027"),
                    EligibilityItem(kind="program_dates", text="Option 2: June 7, 2027 – August 20, 2027"),
                ],
            )
        return fake_llm(system, user, schema)

    postings, profile, out = setup(tmp_path)
    (postings / "acme.txt").write_text("x")
    analyze_folder(postings, profile, out, with_dates)
    report = json.loads((out / "acme.json").read_text())
    kinds = [e["kind"] for e in report["eligibility_to_check_yourself"]]
    assert kinds == ["deadline", "program_dates", "program_dates"]
    assert len(report["results"]) == 1  # only "Python" is matched; dates and deadlines never are
    shown = capsys.readouterr().out
    assert "check yourself [deadline]: Application Deadline: November 13, 2026" in shown
    assert "check yourself [program_dates]: Option 2: June 7, 2027" in shown
    with pytest.raises(ValidationError):  # kinds are a closed list
        EligibilityItem(kind="salary", text="x")


def test_bad_key_stops_the_run_after_the_first_posting(tmp_path, capsys):
    from analyzer.llm import LLMFatalError

    calls = []

    def bad_key(system, user, schema):
        calls.append(user)
        raise LLMFatalError("Authentication failed; check ANTHROPIC_API_KEY in .env.")

    postings, profile, out = setup(tmp_path)
    for name in ("a", "b", "c"):
        (postings / f"{name}.txt").write_text(f"posting {name}")
    assert analyze_folder(postings, profile, out, bad_key) == 1
    assert len(calls) == 1  # no request for b or c
    assert "Authentication failed" in json.loads((out / "a.json").read_text())["error"]
    assert not (out / "b.json").exists()
    assert "2 posting(s) not attempted" in capsys.readouterr().out
