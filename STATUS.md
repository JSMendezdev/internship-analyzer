# Status

**v1.1.** The analyzer, the skills-gap report, the application tracker and a browser interface are built and their tests pass. The known gaps below are open, not resolved.

Tests: 226 passing (`python -m pytest`). They use fakes in place of the API, so they check this project's logic, not the model.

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
| CLI: one JSON report per posting; a failed posting gets a one-line error and the run continues; a missing or wrong key stops the run after the first posting | `analyzer/cli.py` | `tests/test_cli.py` |
| Quote must share a content word with the requirement, otherwise `matched` becomes `partial` | `analyzer/match.py` | `tests/test_match.py` |
| Certifications in the profile are citable evidence | `analyzer/profile.py` | `tests/test_profile.py` |
| Skills-gap report across all analyzed postings, no API calls | `analyzer/gaps.py` | `tests/test_gaps.py` |
| Application tracker: add/update/list with progress bars, filters, archive, no-response rule, duplicate refusal | `analyzer/applications.py`, `tracker.py`, `tracker_settings.py`, `track.py` | `tests/test_applications.py`, `test_tracker_view.py`, `test_track_cli.py`, `test_tracker_settings.py` |
| Browser interface (`python -m analyzer.web`): applications, postings, skills gaps, settings. One account created on first run and required for every page (scrypt password hash, lockout after 5 wrong tries); Auto/Light/Dark switch. Local only: binds to 127.0.0.1, checks the Host header, requires a secret token on every form, strict Content-Security-Policy, all text escaped | `analyzer/web/` | `tests/test_web.py` |
| Exact saved copies of résumés and postings (SHA-256 named, tamper-checked) and the "why was I invited?" comparison | `analyzer/snapshots.py`, `documents.py`, `why.py` | `tests/test_snapshots.py`, `tests/test_why.py` |

**Beyond the tests.** The tool has been run against the real API on real internship postings (not included in this repository). Failure handling was also exercised for real with an unreachable server and an invalid key. The three stop-reason branches in `llm.py` were mutation-checked: deleting each check made its test fail.

**iPhone app (`ios/`):** 12 core tests pass (`cd ios/TrackerCore && swift test`). Every screen was checked by hand in the iOS simulator, including Delete all my data and the Face ID lock. Not run on a real iPhone; the lock's passcode fallback is untested.

## 2. Known gaps

- **Browser interface: partly hand-checked.** Every page was opened in a real browser, and adding an application was done through the real form. File uploads and the two buttons that call the API are covered by tests with a fake model only. Creating the account and the theme switch were also tried by hand; signing out, the lockout and changing the password are covered by tests only. The login protects the pages, not the data files, and the app must not be exposed to a network.

- **Fresh extractions of the same posting can differ a lot.** In testing, one unchanged posting gave 25 skill requirements in one extraction and 12 in another. The cache keeps a posting stable only once it is extracted, so counts from different fresh extractions are not comparable.
- **Borderline matches vary between runs.** Matching calls the model every run. With an identical cached extraction, two runs gave different partial/missing counts.
- **Validation checks that evidence is real and shares a word with the requirement, not that it fully fits.** Since v1.0 a real quote with no word in common with the requirement ("Git" for "version control systems") is downgraded. The check is strict: a real match worded differently can be downgraded too.
- **The quote downgrade has not been seen live.** No real run has had a `matched` verdict downgraded by the code check; it is covered by tests only.
- **Strict matching is conservative, and exact matching splits some phrases.** A near-synonym in the profile scores `partial`, not `matched`. "C/C++" becomes "C" and "C++", which are matched separately.
- **Eligibility extraction is the model's judgement.** Items can be missed or over-included, and nothing verifies them. They are listed for you to check yourself.
- **Some failure types are only fake-tested.** Rate limits, timeouts, server errors, refusals and cut-off replies are covered by tests with a fake client but have not occurred against the real API.
- **No fit score.** The report gives counts of matched, partial and missing requirements, with every line weighted equally. See `ROADMAP.md`.
- **Small live sample, and cost per run was not measured.**
- **SDK version.** `requirements.txt` pins `anthropic==0.125.0`, the version this was built and verified against. Newer major versions of the SDK are untested, and with them the tests do not import.

## 3. Next steps (not started)

- Make fresh extractions more consistent.
- Check more fully that a cited profile item states the requirement (v1.0 only checks for a shared word).
- Reduce run-to-run variation in matching.
- Measure cost per run.
- Read education from the profile as citable evidence.
- See `ROADMAP.md` for planned features and the findings from a cross-domain test.
