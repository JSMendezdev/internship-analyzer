# Roadmap

| Feature | Description | Status |
|---|---|---|
| Aggregate skills-gap report | Across all postings, rank the most frequently missing or partial requirements. | built in v1.0 (`python -m analyzer.gaps`). It ranks gaps but gives no model-written learning advice, which could be outdated or invented. |
| Application tracker | Record applications by hand, show progress bars, archive closed ones, save exact copies of the résumé and posting sent, and compare them ("why was I invited?"). | built in v1.0 (`python -m analyzer.track`) |
| Browser interface | A local web app over the same functions as the command line. | built in v1.1 (`python -m analyzer.web`) |
| Posting clustering | Group similar postings (e.g. by required skills and tech stack) so related roles can be reviewed together. | deferred: little value with a handful of postings; revisit with 30+ |

### To apply list, built 2026-12-19

- Done: apply-by date on an application; "To apply" tile listing drafts by nearest deadline; "I applied" button.
- Later: the same list in the iPhone app; a reminder when a deadline is close.

### Application kit, built 2026-12-19

- Done: kit page per analyzed posting (blockers, skills to list, what to mention, saved answers, link to the tracker); saved answers page.
- Later: suggest which saved résumé fits a posting best (needs one API comparison per résumé).
- Later: draft a "why this role" paragraph from the cited evidence (API call; must stay within the profile).
- Not planned: filling in or submitting company forms automatically. Sites differ, block automation, and require the applicant to certify the answers personally.

## Later

- Editing an application's details in the browser (today only status, notes and files can change there).
- Comparing fit (the analyzer report) with outcomes across applications.
- Saving the "why" report to a file; `.docx` résumés.
- Smarter word matching so near-synonyms ("teamwork" / "team collaboration") can count, without letting outside knowledge back in.
- More consistent fresh extractions.

### Found in cross-domain test (non-software jobs), not started

Found when the analyzer was run unchanged on a batch of non-software job postings. Ranked by impact.

| # | Item | Description | Status |
|---|---|---|---|
| 1 | Credential synonyms and a "credential" category | Let different names for one credential (for example "license", "card" and "registration") count as the same thing: alias table (`tokens.py`), "also called" names in the profile loader (`profile.py`), eligibility kinds (`models.py`) and extraction instructions (`extract.py`). Stop splitting credentials between the skill list and the "check yourself" list. | not started |
| 2 | Requirement types fit for jobs | Add `credential`, `experience_required`, `schedule` and `pay` kinds in `models.py`; reword the internship-oriented instructions in `extract.py`. Weekly shift times were filed as `program_dates`. | not started |
| 3 | Weighted fit rating with knockouts | A scoring step between `match.py` and the report in `cli.py`: must-haves outweigh preferred items, which outweigh duties; a missing must-have flags the posting as not eligible. | not started |
| 4 | Finding: identical wording scored differently | The same requirement sentence scored `matched` in one posting and `partial` in another, because the model pass re-judges each requirement every time. | not started |
