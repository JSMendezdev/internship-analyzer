import json

from analyzer.gaps import collect_gaps, main, render_gaps


def result(requirement, status, category="required_skills"):
    return {"category": category, "requirement": requirement, "status": status}


def write(out, name, results):
    (out / f"{name}.json").write_text(json.dumps({"posting": f"{name}.txt", "results": results}))


def test_ranks_by_how_many_postings_miss_it(tmp_path):
    write(tmp_path, "a", [result("JavaScript", "missing"), result("Docker", "missing", "preferred_skills")])
    write(tmp_path, "b", [result("JS", "missing", "tech_stack"), result("Python", "matched")])
    write(tmp_path, "c", [result("javascript", "partial"), result("Docker", "partial")])
    gaps = collect_gaps([json.loads(p.read_text()) for p in sorted(tmp_path.glob("*.json"))])
    assert [(g.name, len(g.missing_in), len(g.partial_in)) for g in gaps] == [
        ("JavaScript", 2, 1),  # JS / javascript grouped through the alias table
        ("Docker", 1, 1),
    ]
    assert gaps[0].required_in == {"a.txt", "c.txt"}


def test_java_and_javascript_stay_separate(tmp_path):
    write(tmp_path, "a", [result("Java", "missing"), result("JavaScript", "missing")])
    gaps = collect_gaps([json.loads((tmp_path / "a.json").read_text())])
    assert sorted(g.name for g in gaps) == ["Java", "JavaScript"]


def test_responsibilities_only_when_asked(tmp_path):
    write(tmp_path, "a", [result("Write unit tests", "missing", "responsibilities")])
    reports = [json.loads((tmp_path / "a.json").read_text())]
    assert collect_gaps(reports) == []
    assert [g.name for g in collect_gaps(reports, include_responsibilities=True)] == ["Write unit tests"]


def test_missing_outranks_partial_within_one_posting(tmp_path):
    write(tmp_path, "a", [result("React", "missing"), result("React", "partial", "tech_stack")])
    [gap] = collect_gaps([json.loads((tmp_path / "a.json").read_text())])
    assert (gap.missing_in, gap.partial_in) == ({"a.txt"}, set())


def test_cli_skips_extractions_and_failed_reports(tmp_path, capsys):
    write(tmp_path, "good", [result("React", "missing")])
    (tmp_path / "good.extraction.json").write_text(json.dumps({"required_skills": ["React"]}))
    (tmp_path / "bad.json").write_text(json.dumps({"posting": "bad.txt", "status": "failed", "error": "x"}))
    (tmp_path / "notes.json").write_text("not json")
    assert main(["--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Skills gaps across 1 analyzed posting(s)")
    assert "  1. React  missing in 1, required by 1\n" in out
    assert "good" in out and "bad" not in out


def test_exact_output(tmp_path):
    write(tmp_path, "acme", [result("Go", "missing")])
    write(tmp_path, "beta", [result("Go", "partial", "preferred_skills"), result("Kubernetes", "missing")])
    gaps = collect_gaps([json.loads(p.read_text()) for p in sorted(tmp_path.glob("*.json"))])
    assert render_gaps(gaps, 2, top=1) == (
        "Skills gaps across 2 analyzed posting(s), most common first.\n"
        "Missing = no profile item supports it. Partial = related, but not stated.\n"
        "\n"
        "  1. Go  missing in 1, partial in 1, required by 1\n"
        "         acme, beta\n"
        "\n"
        "1 more not shown (use --top to see more).\n"
        "\n"
        "Learn the top items first, but add a skill to profile.yaml only once you can back it up.\n"
        "Counts come from one extraction per posting; small samples mean small differences don't matter."
    )


def test_no_reports_is_an_error(tmp_path, capsys):
    assert main(["--out", str(tmp_path)]) == 1
    assert "No analyzer reports" in capsys.readouterr().err
    assert main(["--out", str(tmp_path / "nope")]) == 1
