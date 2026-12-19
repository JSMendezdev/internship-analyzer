# Internship Posting Analyzer

**Status: v1.1.** A small Python tool, with a browser interface and a command line, that reads internship postings and checks each requirement against your own profile, ranks your most common skill gaps, and tracks the applications you send.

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

If a posting fails (network problem, rate limit, a model refusal or a cut-off reply), its report becomes `{"posting": ..., "status": "failed", "error": "<one-line reason>"}` and the run continues. A missing or wrong API key would fail every posting the same way, so the run stops after the first and says how many were not attempted. The exit code is 1 if any posting failed.

Entries under `certifications:` in `profile.yaml` can be cited as evidence like skills and projects.

## Use it in your browser

```bash
.venv/bin/python -m analyzer.web
```

Then open <http://127.0.0.1:8737>. On macOS you can instead double-click `start.command`, which starts it and opens the page. Press Ctrl+C in the terminal to stop.

- **Applications:** every application with a progress bar, status filters and the archive. The four summary numbers (Total, Active, Assessment or interview, Offers) are clickable filters, and each card has buttons to open the saved posting, the résumé you sent, and its details page. On the details page you can set, change or remove the posting link at any time. Add one, change its status, add notes, upload the résumé and posting you sent, view the saved copies, and run the "why was I invited?" comparison.
- **Postings:** paste a posting's text to analyze it, then read every requirement with its verdict, the cited evidence and the reason.
- **Skills gaps:** what your postings ask for most that your profile doesn't state.
- **Settings:** the archive and no-response rules, and changing your password.

**Your account.** The first time you open the app it asks you to create one account: a name and a password of at least 10 characters. After that every page needs that login, and five wrong tries in a row pause logins for 30 seconds. Only a salted hash of the password is saved, in `web_account.json` (git-ignored, readable only by you). Forgot it? Delete that file and you'll be asked to create a new account; your applications are not affected. The login keeps other people out of the *pages*. Your data files are protected by your computer's own login, so lock your screen when you step away.

**The sign-in animation.** Behind the sign-in form, a 36-second illustrated loop tells a short story: graduation, the interview, a snowy evening, and an offer accepted in this app. It is drawn in code (SVG and CSS), so there is no video file and nothing is downloaded. It is hidden on small screens and replaced by a still picture if your computer is set to reduce motion.

**Your own video instead.** Put MP4 clips named `1.mp4`, `2.mp4`, ... (up to `9.mp4`) in a folder called `login_video` inside the project folder. The sign-in page then plays them in order, muted, followed by the drawn offer scene, and repeats. Remove the files to go back to the drawing. The folder is git-ignored. The clips can be seen without signing in (they play on the sign-in page), so don't put anything private in them.

**Light and dark.** The switch in the sidebar offers Auto (follow the computer), Light or Dark, remembered in that browser.

The pages call the same functions as the commands below, so both always agree, and you can mix them freely. Buttons that use the Anthropic API say so; everything else is free.

**It is private by design.** It answers only on this computer (`127.0.0.1`), refuses requests addressed to any other name, requires your login for every page, requires a secret token on every form so another website cannot submit one for you, and shows all posting and résumé text as plain text, never as code. Don't change it to listen on `0.0.0.0` or put it on the internet: it is built for one person on one computer, with no encryption in transit.

## To apply list

Add a posting you plan to apply to with the status **Draft**, and optionally an apply-by date. The **To apply** tile on the dashboard lists your drafts with the nearest deadline first and shows the days left. Press **I applied** on a card once you have submitted: it becomes Submitted and is dated today.

## Application kit

On an analyzed posting, press **Application kit**. It gathers what you need to apply, ready to paste:

- **Before you apply:** required skills your profile does not show, and the posting's own conditions (GPA, work authorization, dates) to read for yourself.
- **Skills to list:** the skills from your profile that the posting asks for, in your wording.
- **What to mention:** each requirement paired with the profile item that supports it.
- **Your saved answers:** answers you reuse on every form (school, graduation date, work authorization). Add them once under **Saved answers**; they are kept in `application_answers.yaml` on your computer and are git-ignored.

The kit does not apply for you. It fills in no forms, opens no accounts and sends nothing: you paste, review and press Submit on the company's site yourself. It makes no API call, so it costs nothing.

## What should I learn next?

```bash
.venv/bin/python -m analyzer.gaps
```

Reads the reports already in `output/` (no API calls, changes nothing) and ranks requirements by how many postings are missing them, then how many require them, then how many show them only partly. Spellings are grouped with the alias table (JS = JavaScript; Java stays separate). Options: `--top N` (default 15), `--include-responsibilities` (also rank duties such as "write unit tests"), `--out DIR`.

## Track your applications

A separate command records where you applied and what happened. No portal logins: you type in what you saw. Only `why` (below) makes API calls. Your data goes in `applications.yaml`, which is git-ignored; `applications.example.yaml` is a fictional example.

```bash
.venv/bin/python -m analyzer.track add --company "Acme" --role "SWE Intern" --job-id R-1 \
    --resume ~/Documents/resume_v2.pdf --posting ~/Downloads/acme-posting.pdf
.venv/bin/python -m analyzer.track update 1 interview --note "Phone screen Friday"
.venv/bin/python -m analyzer.track list
```

`add` options: `--status` (default `submitted`), `--job-id`, `--link`, `--applied YYYY-MM-DD` (default today, none for drafts), `--resume FILE`, `--posting FILE`, `--report` (path to that posting's analyzer report), `--notes`. Adding the same application twice (same company and job ID, or same company and role when there is no job ID) is refused with the existing entry's number; `--allow-duplicate` overrides. `update` sets the new status and today's "last checked" date; `--note` adds a dated line to the notes. Each application keeps its `#number` (its place in the file), and nothing is ever deleted.

Statuses: `draft`, `submitted`, `under_review`, `assessment`, `interview`, `offer`, `rejected`, `withdrawn`, `no_response`. Anything else is refused with an error.

`list` draws a progress bar per application:

```
#1  Example Robotics · Software Engineering Intern · job R-1001
    ● Submitted ─ ● Under review ─ ○ Assessment ─ ● Interview ─ ○ Offer
    Interview · last checked 2026-11-20

#2  Sample Bank · Technology Intern
    ● Submitted ─ ○ Under review ─ ✕ Assessment
    Rejected · last checked 2026-10-20
```

`●` reached, `○` not reached or skipped, `✕` rejected or withdrawn at that stage.

- `list --status offer` shows one status; repeat `--status` for several.
- `list --archived` shows the archive.

**Settings** (`tracker_settings.yaml`, git-ignored) are asked the first time you run the tracker, or created with defaults if it is not run from a terminal. Edit the file to change them, or delete it to be asked again:
- `archive_closed` (default `false`): move `rejected`, `withdrawn` and `no_response` applications off the main list into the archive view.
- `show_archived_count` (default `true`): print how many are archived under the main list.
- `no_response_rule` (default `false`) and `no_response_weeks` (default `6`): when you list, mark an application `no_response` if it is still waiting (submitted, under review, assessment or interview) and its status has not changed for that many weeks. Each change is printed and saved.

### Saved résumé and posting copies

`--resume` and `--posting` save an **exact copy** of each file (PDF, `.txt` or `.md`, up to 5 MB) in `application_files/` next to `applications.yaml`. That folder is git-ignored, and the copies are readable only by you. Each copy is named by its SHA-256 fingerprint, so editing your original later can't change what is on record, and the same résumé sent to several jobs is stored once. Links (symlinks) are refused. If `--resume` names a file that doesn't exist, only the name is recorded, as before.

```bash
.venv/bin/python -m analyzer.track attach 1 --resume resume_v2.pdf --posting acme-posting.pdf   # add to an existing entry
.venv/bin/python -m analyzer.track show 1   # everything about #1, where its copies are, and whether your originals changed
```

### Why was I invited?

```bash
.venv/bin/python -m analyzer.track why 1
```

Compares #1's saved posting with the saved résumé, using the analyzer's own steps with your résumé in place of `profile.yaml` (the résumé is what the employer saw). It prints how many required and preferred items your résumé clearly shows, then:
- **Likely stood out:** requirements your résumé states, required items first, each with the résumé line it relies on;
- **Partly shown:** related but not stated, so be ready to explain;
- **Not on your résumé:** gaps to prepare an honest answer for;
- **Check yourself:** eligibility conditions, never matched.

Every "stood out" point cites a résumé line, and code checks that any quoted words really are in that line; no summary is written by the model, so nothing is invented. It is a comparison of two documents, not the employer's stated reason. Email addresses and phone numbers are removed from the résumé text before it is sent. Costs one or two API calls; the posting's extraction is cached in `application_files/cache/`.

Use `--file` and `--settings` to point at other files. Saving rewrites `applications.yaml`, so comments typed into it by hand are not kept.



## iPhone app (early version)

`ios/` holds a private, on-device tracker for iPhone: the same statuses and summary numbers as the desktop tracker, no account, no internet use, an optional Face ID lock, and a two-tap **Delete all my data**. It is source code to build with Xcode, not an App Store app. See [ios/README.md](ios/README.md) for what is and is not checked.

## Run the tests

```bash
.venv/bin/python -m pytest
```

229 tests. They use fakes in place of the API, so they need no key and cost nothing.

## Key design decisions

- **The model cannot make up skills.** Every profile item has an ID such as `projects[0]`. To call a requirement `matched`, the model must cite an ID and quote the item's exact words. Code checks the ID exists, the quote really appears in that item, and the quote shares a meaningful word with the requirement (so "version control systems" is not matched by the skill "Git"); if not, the verdict is downgraded.
- **Exact matches are decided by code, not the model.** Whole-word comparison with an explicit alias table runs first, so "Java" can never match "JavaScript", and easy matches cost nothing.
- **One batched model call per posting** for everything code could not settle, instead of one call per requirement.
- **Structured output.** The API is asked for a fixed data shape (Pydantic models), so there is no fragile parsing of free text.
- **Extraction is cached** by a fingerprint of the posting text and the extraction instructions, so an unchanged posting is not re-extracted (or re-billed).
- **Eligibility is listed, not matched.** A GPA cutoff or a work-authorization rule is a fact for you to check, not a skill.
- **One function calls the API** (`analyzer/llm.py`), and the rest of the code takes it as a parameter. That is what lets the tests run with fakes.

`EXPLAINED.md` walks through the code function by function.

## Known limits

- Results vary. A fresh extraction of the same posting can produce a noticeably different requirement list, and borderline matches can change between runs.
- Code proves the quoted evidence is real and shares a word with the requirement, not that it fully supports it. The word check is strict, so a real match worded differently ("teamwork" vs "team collaboration") scores `partial`.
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
- `analyzer/gaps.py`: the skills-gap report across all postings
- `analyzer/web/`: the browser interface (`__init__.py` has every page; `templates/` the HTML; `static/` the stylesheet)
- `analyzer/applications.py`, `tracker.py`, `tracker_settings.py`, `track.py`: the application tracker
- `analyzer/snapshots.py`, `documents.py`, `why.py`: saved copies and the "why was I invited?" comparison
- `tests/`: 229 tests, no API calls

## Licence

Free to use, change and share under the [MIT licence](LICENSE).
