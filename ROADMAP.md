# Roadmap

Deferred beyond the MVP.

| Feature | Description | Status |
|---|---|---|
| Posting clustering | Group similar postings (e.g. by required skills and tech stack) so related roles can be reviewed together. | planned, not started |
| Aggregate skills-gap report | Across all postings, rank the most frequently missing or partial requirements and suggest what to learn next. | planned, not started |

## v0.2 plans

### Found in cross-domain test (non-software jobs), not started

Found when the analyzer was run unchanged on a batch of non-software job postings. Ranked by impact.

| # | Item | Description | Status |
|---|---|---|---|
| 1 | Credential synonyms and a "credential" category | Let different names for one credential (for example "license", "card" and "registration") count as the same thing: alias table (`tokens.py`), "also called" names in the profile loader (`profile.py`), eligibility kinds (`models.py`) and extraction instructions (`extract.py`). Stop splitting credentials between the skill list and the "check yourself" list. | found in cross-domain test (non-software jobs), not started |
| 2 | Requirement types fit for jobs | Add `credential`, `experience_required`, `schedule` and `pay` kinds in `models.py`; reword the internship-oriented instructions in `extract.py`. Weekly shift times were filed as `program_dates`. | found in cross-domain test (non-software jobs), not started |
| 3 | Weighted fit rating with knockouts | A scoring step between `match.py` and the report in `cli.py`: must-haves outweigh preferred items, which outweigh duties; a missing must-have flags the posting as not eligible. The share of requirements scored matched-or-partial did not track hand ratings. | found in cross-domain test (non-software jobs), not started |
| 4 | Finding: identical wording scored differently | The same requirement sentence scored `matched` in one posting and `partial` in another, because the model pass re-judges each requirement every time. | found in cross-domain test (non-software jobs), not started |
