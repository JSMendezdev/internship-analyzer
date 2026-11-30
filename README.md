# Internship Posting Analyzer

**Status: MVP v0.1.** A small Python command-line tool that reads internship postings and checks each requirement against your own profile.

For every posting it:

1. extracts the required skills, preferred skills, responsibilities, tech stack and eligibility rules, using the Anthropic (Claude) API;
2. marks every requirement `matched`, `partial` or `missing` against your `profile.yaml`, citing the profile item used as evidence;
3. lists eligibility items (minimum GPA, degree, major, work authorization, deadlines, program dates) separately for you to check yourself.

The tool never credits you with a skill that is not in your profile. A verdict with no real profile item behind it becomes `missing`.

## You need your own API key, and it costs money

This tool calls the Anthropic API. You need your own key from the [Claude Console](https://platform.claude.com/), and **every run that calls the API is billed to your account**. A posting costs two calls the first time (extract, then match) and one call on later runs (match only). Cost per run was not measured for this project, so set a spend limit in the Console and start with one posting. The tests do not call the API and are free.

## Setup

Requires Python 3.10 or newer (tested on 3.14).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
cp profile.example.yaml profile.yaml
```

Put your key in `.env` as `ANTHROPIC_API_KEY=...`. Both `.env` and `profile.yaml` are git-ignored. Never commit either.

## Run it with the samples

`postings/` contains three short **fictional** postings, and `profile.example.yaml` describes a **fictional** student. With your key in `.env`:

```bash
.venv/bin/python -m analyzer.cli
```

Options: `--postings DIR`, `--profile FILE`, `--out DIR`.

Each posting prints a one-line summary and writes `output/<name>.json` containing:

- every requirement with its status, the cited profile item, the quoted wording for `matched`, a one-line reason, and whether code or the model decided it;
- `eligibility_to_check_yourself`: eligibility items copied from the posting, each with a `kind` (`gpa`, `degree`, `major`, `work_authorization`, `deadline`, `program_dates` or `other`). These are never compared to your profile.

To use your own data, edit `profile.yaml` and put one posting per `.txt` file in `postings/`.

If a posting fails (network problem, rate limit, bad key, a model refusal or a cut-off reply), its report becomes `{"posting": ..., "status": "failed", "error": "<one-line reason>"}` and the run continues. The exit code is 1 if any posting failed.

## Run the tests

```bash
.venv/bin/python -m pytest
```

71 tests. They use fakes in place of the API, so they need no key and cost nothing.

## Key design decisions

- **The model cannot make up skills.** Every profile item has an ID such as `projects[0]`. To call a requirement `matched`, the model must cite an ID and quote the item's exact words. Code checks the ID exists and the quote really appears in that item; if not, the verdict is downgraded.
- **Exact matches are decided by code, not the model.** Whole-word comparison with an explicit alias table runs first, so "Java" can never match "JavaScript", and easy matches cost nothing.
- **One batched model call per posting** for everything code could not settle, instead of one call per requirement.
- **Structured output.** The API is asked for a fixed data shape (Pydantic models), so there is no fragile parsing of free text.
- **Extraction is cached** by a fingerprint of the posting text and the extraction instructions, so an unchanged posting is not re-extracted (or re-billed).
- **Eligibility is listed, not matched.** A GPA cutoff or a work-authorization rule is a fact for you to check, not a skill.
- **One function calls the API** (`analyzer/llm.py`), and the rest of the code takes it as a parameter. That is what lets the tests run with fakes.

`EXPLAINED.md` walks through the code function by function.

## Known limits

- Results vary. A fresh extraction of the same posting can produce a noticeably different requirement list, and borderline matches can change between runs.
- Code proves the quoted evidence is real, not that it actually supports the requirement.
- Strict matching is conservative: a near-synonym in your profile scores `partial`.
- Eligibility items come from the model's reading and can be missed or over-included.
- There is no overall fit score, only counts.
- It was tested on a small number of real postings, and only for software internships.

`STATUS.md` has the full list. `ROADMAP.md` lists planned work.

## Layout

- `analyzer/llm.py`: the only code that calls the API
- `analyzer/extract.py`: posting text to requirements and eligibility items, with the cache
- `analyzer/tokens.py`: exact whole-word matching and the alias table
- `analyzer/match.py`: matching, the batched model call, evidence and quote validation
- `analyzer/profile.py`, `analyzer/models.py`: profile loading and data shapes
- `analyzer/cli.py`: the command-line entry point
- `tests/`: 71 tests, no API calls
