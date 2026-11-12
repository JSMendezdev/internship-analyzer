# Status

**MVP v0.1.** The planned MVP scope is built and its tests pass. The known gaps below are open, not resolved.

Tests: 67 passing (`python -m pytest`). They use fakes in place of the API, so they check this project's logic, not the model.

## 1. Built and verified

| Piece | Where | Tests |
|---|---|---|
| Data shapes and profile loader with stable evidence IDs (`skills[0]`, `projects[1]`) | `analyzer/models.py`, `analyzer/profile.py` | `tests/test_profile.py` |
| Whole-word matcher with an explicit alias table (Java ≠ JavaScript, C ≠ C++, SQL ≠ NoSQL) | `analyzer/tokens.py` | `tests/test_tokens.py` |
| One API function with structured output; API errors become one-line messages | `analyzer/llm.py` | `tests/test_llm.py` |
| Extraction of skills, responsibilities, tech stack and eligibility items (GPA, degree, major, work authorization, deadlines, program dates) | `analyzer/extract.py` | `tests/test_extract_cache.py`, `tests/test_cli.py` |
| Extraction cache: reruns skip extraction unless the posting text or the instructions change | `analyzer/extract.py` | `tests/test_extract_cache.py` |
| Matching: exact pass in code, one batched model call per posting, then code validation | `analyzer/match.py` | `tests/test_match.py` |
| Strict matching: `matched` needs a quote that really appears in the cited profile item, otherwise `partial` | `analyzer/match.py` | `tests/test_match.py` |
| CLI: one JSON report per posting; a failed posting gets a one-line error and the run continues | `analyzer/cli.py` | `tests/test_cli.py` |

**Beyond the tests.** The tool has been run against the real API on real internship postings (not included in this repository). Failure handling was also exercised for real with an unreachable server and an invalid key. The three stop-reason branches in `llm.py` were mutation-checked: deleting each check made its test fail.

## 2. Known gaps

- **Fresh extractions of the same posting can differ a lot.** In testing, one unchanged posting gave 25 skill requirements in one extraction and 12 in another. The cache keeps a posting stable only once it is extracted, so counts from different fresh extractions are not comparable.
- **Borderline matches vary between runs.** Matching calls the model every run. With an identical cached extraction, two runs gave different partial/missing counts.
- **Validation checks that evidence is real, not that it fits.** Code confirms the cited profile item exists and, for `matched`, that the quoted words appear in it. It does not confirm the item supports the requirement. A real quote for a more general requirement has passed as `matched` in testing; it should not have.
- **The quote downgrade has not been seen live.** No real run has had a `matched` verdict downgraded by the code check; it is covered by tests only.
- **Strict matching is conservative, and exact matching splits some phrases.** A near-synonym in the profile scores `partial`, not `matched`. "C/C++" becomes "C" and "C++", which are matched separately.
- **Eligibility extraction is the model's judgement.** Items can be missed or over-included, and nothing verifies them. They are listed for you to check yourself.
- **Some failure types are only fake-tested.** Rate limits, timeouts, server errors, refusals and cut-off replies are covered by tests with a fake client but have not occurred against the real API.
- **A bad key fails every posting.** The run does not stop early.
- **No fit score.** The report gives counts of matched, partial and missing requirements, with every line weighted equally. See `ROADMAP.md`.
- **Small live sample, and cost per run was not measured.**
- **SDK version.** `requirements.txt` pins `anthropic==0.125.0`, the version this was built and verified against. Newer major versions of the SDK are untested, and with them the tests do not import.

## 3. Next steps (not started)

- Make fresh extractions more consistent.
- Check that a cited profile item actually states the requirement.
- Reduce run-to-run variation in matching.
- Stop the run early on an authentication failure.
- Measure cost per run.
- Read certifications and education from the profile as citable evidence.
- See `ROADMAP.md` for planned features and the findings from a cross-domain test.
