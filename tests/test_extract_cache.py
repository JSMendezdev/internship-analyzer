import json

from analyzer import extract
from analyzer.cli import analyze_folder
from analyzer.extract import extract_cached
from analyzer.models import ModelJudgement, ModelJudgements, PostingExtraction


def make_extraction(skill="Python"):
    return PostingExtraction(
        required_skills=[skill], preferred_skills=[], responsibilities=[], tech_stack=[], eligibility=[]
    )


class CountingLLM:
    def __init__(self):
        self.extractions = 0

    def __call__(self, system, user, schema):
        if schema is PostingExtraction:
            self.extractions += 1
            return make_extraction("Python" if "Python" in user else "Rust")
        return ModelJudgements(judgements=[ModelJudgement(requirement_index=0, status="missing", reason="r")])


def test_second_call_uses_cache(tmp_path):
    llm, cache = CountingLLM(), tmp_path / "a.extraction.json"
    first, from_cache1 = extract_cached("We need Python.", cache, llm)
    second, from_cache2 = extract_cached("We need Python.", cache, llm)
    assert (from_cache1, from_cache2) == (False, True)
    assert llm.extractions == 1
    assert second == first


def test_changed_posting_text_re_extracts(tmp_path):
    llm, cache = CountingLLM(), tmp_path / "a.extraction.json"
    extract_cached("We need Python.", cache, llm)
    changed, from_cache = extract_cached("We need Rust.", cache, llm)
    assert from_cache is False
    assert llm.extractions == 2
    assert changed.required_skills == ["Rust"]


def test_changed_extraction_instructions_re_extract(tmp_path, monkeypatch):
    llm, cache = CountingLLM(), tmp_path / "a.extraction.json"
    extract_cached("We need Python.", cache, llm)
    monkeypatch.setattr(extract, "SYSTEM", extract.SYSTEM + "\n- a new rule")
    _, from_cache = extract_cached("We need Python.", cache, llm)
    assert from_cache is False
    assert llm.extractions == 2


def test_corrupt_or_old_format_cache_is_ignored(tmp_path):
    llm, cache = CountingLLM(), tmp_path / "a.extraction.json"
    cache.write_text("{not json")
    _, from_cache = extract_cached("We need Python.", cache, llm)
    assert from_cache is False
    cache.write_text(json.dumps({"text_sha256": "x"}))
    _, from_cache = extract_cached("We need Python.", cache, llm)
    assert from_cache is False
    assert llm.extractions == 2


def test_cli_reuses_extraction_but_still_matches(tmp_path, capsys):
    postings = tmp_path / "postings"
    postings.mkdir()
    (postings / "acme.txt").write_text("Acme wants Python.")
    profile = tmp_path / "profile.yaml"
    profile.write_text("skills:\n  - name: Docker\n")
    out, llm = tmp_path / "out", CountingLLM()

    analyze_folder(postings, profile, out, llm)
    analyze_folder(postings, profile, out, llm)

    assert llm.extractions == 1  # second run did not re-extract
    assert (out / "acme.extraction.json").exists()
    assert "(extraction cached)" in capsys.readouterr().out
    assert json.loads((out / "acme.json").read_text())["results"]  # report still written


def test_every_eligibility_kind_is_explained_in_the_extraction_instructions():
    from typing import get_args

    from analyzer.models import EligibilityItem

    kinds = get_args(EligibilityItem.model_fields["kind"].annotation)
    assert {"deadline", "program_dates"} <= set(kinds)
    for kind in kinds:
        assert f'"{kind}"' in extract.SYSTEM, kind  # the model only learns a kind from this text


def test_cache_made_before_deadline_kinds_existed_is_not_reused(tmp_path, monkeypatch):
    llm, cache = CountingLLM(), tmp_path / "a.extraction.json"
    old_rules = extract.SYSTEM.replace('"deadline"', '"old"')
    monkeypatch.setattr(extract, "SYSTEM", old_rules)
    extract_cached("We need Python.", cache, llm)  # saved under the old instructions
    monkeypatch.undo()
    _, from_cache = extract_cached("We need Python.", cache, llm)
    assert from_cache is False
    assert llm.extractions == 2
