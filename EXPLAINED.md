# EXPLAINED: `llm.py`, `extract.py`, `match.py`, the gaps report and the application tracker

Written for someone who knows Python, Java and C++ but has not used the Anthropic SDK or Pydantic. Everything is described by function name, so the text stays correct as the code moves.

## Two ideas you need first

**Pydantic.** A `BaseModel` subclass declares a data shape, like a Java record or C++ struct:

```python
class PostingExtraction(BaseModel):
    required_skills: List[str]
```

Unlike a plain struct, it validates itself: building one with the wrong types raises an error. It can also describe its own shape as a JSON schema, which is how this project tells the API what format to answer in. See `analyzer/models.py` for all the shapes.

**The Anthropic SDK.** A Python library that wraps the HTTP API. You create a client, then send a list of `messages` (the conversation) plus an optional `system` prompt (standing instructions). The API remembers nothing between calls. In this project one method does all the work: `client.messages.parse(...)`. It sends a request, asks the API to answer in the shape of a Pydantic class, and hands back an object of that class.

---

## `analyzer/llm.py`

The only file that talks to the API. Everything else calls `parse_structured()`.

### `MODEL` and `T`

- `MODEL = "claude-sonnet-5-5"` keeps the model name in one place.
- `T = TypeVar("T", bound=BaseModel)` is Python's generics, like Java's `<T extends BaseModel>`. It means "whatever class goes in, an instance of that class comes out." Python does not enforce it at runtime.
- **Without them:** nothing crashes. A scattered model name is harder to change, and without `T` you lose type-checker and editor help.

### `LLMError`

- **What:** an empty exception class.
- **Why:** gives this project's own failures (missing key, refusal, cut-off reply, and now every API failure) one type, separate from bugs in our own code.
- **Without it:** you would raise a bare `RuntimeError`, which works but is harder to tell apart.

### `_client()`

- **What:** loads `.env`, checks the key exists, and returns an SDK client.
- **Why:** `load_dotenv()` copies `KEY=value` lines from `.env` into environment variables, so the key reaches the program without ever appearing in code. `anthropic.Anthropic()` with no arguments finds `ANTHROPIC_API_KEY` in the environment by itself. The explicit check gives a plain-English error instead of a vaguer SDK one.
- **Without it:** no `load_dotenv()` means the key in `.env` is never seen and every call fails. No check means a less helpful error message.
- **Trade-off:** it builds a new client on every call. Fine at this scale.
- **Why tests can replace it:** the tests swap `_client` for a fake object, so `parse_structured` runs with no key and no network.

### `_one_line(text, limit=200)`

- **What:** collapses all whitespace, including newlines, into single spaces, and cuts anything over 200 characters with "...".
- **Why:** server error messages can be long and span several lines. A report entry and a console line need to be one clean line.
- **Without it:** a long or multi-line server message would be written straight into the report and the console.

### `_api_error_message(exc)`

- **What:** turns an SDK exception into a plain sentence that says what to do: timeout ("The API request timed out."), connection failure ("Could not reach the API (network problem)."), rate limit ("Rate limit reached; wait a bit and run again."), bad key ("Authentication failed; check ANTHROPIC_API_KEY in .env."), any other HTTP status ("API error 500: ..."), or anything else.
- **Why the order matters:** the SDK's exception classes inherit from each other, like a Java class hierarchy. A timeout *is a* connection error, and rate-limit and bad-key errors *are* status errors. Checking the specific kinds first means each gets its own message instead of the general one.
- **Without it:** the user would see the SDK's generic wording (for example just "Connection error.") with no hint what to do, and a wrong order would give a timeout the wrong message.

### `parse_structured(system, user, schema)`

- **What:** sends one request and returns an instance of `schema`.
- **The request:** `system` sets behavior and rules; `user` is the input; `max_tokens=16000` is a ceiling on reply length (a cap, not a target); `output_format=schema` makes the SDK send the schema's JSON form and constrain the reply to fit it.
- **Error wrapping:** the API call sits in a `try`. Any SDK `APIError` is re-raised as an `LLMError` with the one-line message from `_api_error_message`, and the original error is kept underneath (`raise ... from exc`) for debugging. The SDK has already retried transient failures (rate limits, connection errors, 5xx) twice by default, so what reaches this code is final. Only SDK errors are caught: a bug in our own code, such as a `ValueError`, is not disguised. The client is created before the `try`, so the missing-key error is not wrapped.
- **The three checks:** every response carries a `stop_reason`. `"refusal"` means the model declined (the API still returns normally, with no error). `"max_tokens"` means the reply hit the ceiling and is probably cut off. `parsed_output is None` means the reply did not fit the schema.
- **Without `output_format`:** the model would answer in free text and you would parse it by hand, which is fragile.
- **Without the error wrapping:** raw SDK exceptions would reach the rest of the program with technical, sometimes multi-line wording.
- **Without the three checks:** a refusal or an empty parse would turn into a confusing crash later. The worst case is a silent `max_tokens` cut-off, where you would analyze a truncated list and not know.

### What happens to a failure next (`cli.py`)

The CLI catches any exception per posting. An `LLMError` message is used as is; any other exception is shown as its type name plus its message, cut to one line. That posting's report becomes `{"posting": ..., "status": "failed", "error": "<one line>"}`, the run continues with the next posting, and the exit code is 1 if anything failed. If extraction succeeded before matching failed, the saved extraction is kept, so a rerun does not pay for it again.

### How this file is tested

The tests replace `_client` with a fake, so no key or network is needed. They cover the success path and the exact request sent, the three stop-reason branches (refusal, `max_tokens`, unparseable output), and the mapping of each kind of SDK error to its one-line message. As a check that the tests catch real mistakes, I deleted each stop-reason check in a throwaway copy of the project and confirmed the matching test failed.

**Known gaps:**
- Connection failure and an invalid key were also checked for real (an unreachable server, and a dummy key sent to the real API). Rate limits, timeouts, server errors, refusals and cut-off replies are tested only with the fake, and have not occurred against the real API.
- A bad key fails every posting separately, because the run does not stop early.
- A fake cannot show that the request is accepted by the real API. That was shown only by the live runs.

---

## `analyzer/extract.py`

Turns posting text into a `PostingExtraction`: required skills, preferred skills, responsibilities, tech stack, and **eligibility**. It also caches the result.

### `SYSTEM`

- **What:** the instructions for extraction. It says to include only what the posting states, split "Java or C++" into separate entries, and put education and eligibility conditions (minimum GPA, degree or enrollment, major, work authorization, application deadlines, program dates and schedule options, other stated conditions) in their own `eligibility` list, copied in the posting's own wording and never mixed into the skills lists. Each entry has a `kind`, and the model is told to copy dates and deadlines exactly and never infer them.
- **Why eligibility is separate:** a GPA cutoff, a work-authorization rule, a deadline or a set of program dates is a fact for you to check, not a skill. Comparing it to a skills profile would produce meaningless "matched/missing" labels. So it is extracted, listed in the report under `eligibility_to_check_yourself`, and **never compared to the profile**.
- **Without it:** the model would drop those conditions or mix them into the skills lists.

### `extract_posting(text, llm_call)`

- **What:** one API call that returns a `PostingExtraction`.
- **Why `llm_call` is a parameter:** tests pass in a fake instead of the real API (like passing an interface in Java).

### `_sha256(text)`

- **What:** a fingerprint of a string. The same text always gives the same fingerprint, and any change gives a different one.
- **Why:** it lets the cache tell whether anything changed without storing and comparing the whole text.

### `extract_cached(text, cache_path, llm_call)`

- **What:** returns `(extraction, from_cache)`. It reads `output/<posting>.extraction.json`. If the stored fingerprints of the posting text **and** of the extraction instructions both match, it returns the saved result with no API call. Otherwise it extracts and saves.
- **Why:** extraction was one source of run-to-run variation, because the model re-reads each posting every time and can list slightly different requirements. With the cache, a posting that has not changed always yields the same requirement list.
- **Why the instructions are part of the key too:** if you edit `SYSTEM` (as adding eligibility did), results made under the old instructions would be served silently. Keying on both means a posting is re-extracted when its text **or** the extraction rules change.
- **Corrupt or old-format cache files** are treated as a miss and rebuilt, not as a crash.
- **Without it:** every run pays for extraction again and can get a different requirement list.
- **Limit:** only extraction is cached. Matching still calls the model on every run, so borderline verdicts can still differ.
- **What the cache hides:** a fresh extraction of the same text can differ a lot. When the extraction instructions changed and several real postings were re-extracted, one went from 25 skill requirements to 12 (and lost two of its three matches), and another went from 12 to 17. So counts from different fresh extractions are not comparable; only the cache keeps a posting's requirement list stable.

---

## `analyzer/match.py`

Decides, for each requirement in a posting, whether your profile supports it. It works in three passes:

1. **Code pass:** exact whole-word matching (`tokens.py`).
2. **Model pass:** everything still unresolved goes to the model in one batched call.
3. **Validation pass:** code checks every model answer before it is trusted.

### `MIN_QUOTE_CHARS` and `SYSTEM`

- **`SYSTEM`** tells the model that `matched` is allowed **only when a single profile item explicitly states the requirement in its own words**. Inference, related work or a similar activity is `partial` at most. For `matched` it must also return `evidence_quote`: the exact words from that item that state the requirement. When unsure between matched and partial, choose partial.
- **`MIN_QUOTE_CHARS = 3`** is a floor so a one-letter "quote" cannot pass.
- **Why:** the first version let the model call something `matched` on its own judgement. Requiring a quote turns "explicitly states" into something code can check.
- **Without it:** the model would be more generous, which is how "test strategy" could be read as "write test cases".
- **Note:** the prompt is a request. The code check below is the enforcement.

### `requirements_from(extraction)`

- **What:** flattens the four skill lists (required, preferred, responsibilities, tech stack) into one list of `Requirement`s, dropping repeats. The first copy wins in that category order, so "required" outranks "tech stack".
- **Why repeats are dropped:** the model often lists one item under two categories, which double-counted it. Matching uses `canonical()` from `tokens.py`, so "JS" and "JavaScript" are the same item but "SQL" and "NoSQL" are not.
- **Why eligibility is absent:** it only reads the four skill categories (`CATEGORIES`), so eligibility items are never matched or sent to the model.
- **Without it:** inflated "missing" counts, or eligibility text being judged against your skills.

### `_missing(req, reason, method)`

- **What:** builds a `missing` result.
- **Why:** "missing" is created in several places (model says missing, invalid evidence, no verdict, empty profile). One helper keeps them identical.

### `_normalize(text)` and `_quote_in_item(quote, item)`

- **What:** `_normalize` lowercases text and collapses runs of whitespace. `_quote_in_item` returns true only if the model's quote is at least `MIN_QUOTE_CHARS` long and appears inside the cited profile item's text, ignoring case and spacing.
- **Why:** this is the code check behind "explicitly states". A quote the model made up, such as "wrote test cases" for an entry that never says that, is not found in the item.
- **Without them:** the model's claim of an explicit statement would be taken on trust.
- **Limit:** this proves the quote is real wording from the item. It does not prove the quote actually states the requirement. A real but irrelevant quote would pass.

### `_build_prompt(unresolved, profile)`

- **What:** builds the user message: each profile item as `[projects[0]] description...`, then the requirements as `0. (category) text`.
- **Why:** the bracketed IDs are what the model must cite, and the numbering is how code maps each answer back to its requirement.
- **Without it:** the model would have nothing to cite and no way to say which requirement each answer is about.

### `match_posting(extraction, profile, llm_call)`

The main function. Its `llm_call` parameter defaults to the real API function but can be swapped, which is what lets tests run without the API.

**Pass 1, token matching.** For each requirement, `find_token_match` looks for an exact whole-word equal among the labeled terms in your profile (skill names and project technologies). A hit becomes `matched` with that item as evidence, and the model is never asked. An exact match is explicit by definition, so it needs no quote. *Without it:* every requirement would cost model time and an easy match like "Python" would depend on the model's judgement.

**Empty profile.** If requirements remain and the profile is empty, everything becomes `missing` without a call.

**Pass 2, one batched call.** All unresolved requirements go to the model together. *Why one call:* it is cheaper and faster than one per requirement, and the model sees the whole list. *Trade-off:* a failure affects the whole batch.

**Pass 3, validation.** For each answer from the model:
- An out-of-range or duplicate `requirement_index` is ignored.
- `missing` is accepted as is.
- `matched` or `partial` needs an `evidence_id` that is a real key in your profile; otherwise it becomes `missing`.
- **New:** a `matched` verdict also needs a quote that passes `_quote_in_item`. If not, it is **downgraded to `partial`** (not `missing`, because the cited item is real and related). The reason is prefixed "Downgraded from matched" and `method` is `"validation"`, so the report shows what happened.
- **v1.0:** a `matched` verdict whose real quote shares no content word with the requirement is also downgraded to `partial` (`quote_states_requirement`). Content words are the words left after dropping filler such as "experience" or "strong", lowercased, put through the alias table and cut to a rough root ("tests", "testing" → "test"). This catches outside knowledge: "version control systems" from the quote "Git".
- A requirement the model skipped becomes `missing`.

*Without this pass:* the model could cite `projects[99]`, or claim "explicit" with no proof, and still get credit.

**Return.** Rebuilds the results in the original requirement order. Each result records its `method` ("token", "model" or "validation") so you can see who decided it, and verified quotes are saved as `evidence_quote`.

**Known gaps:**
- The quote checks prove wording is real and shares a word with the requirement, not that it fully states it.
- The word-sharing check has triggered on a real run ("Teamwork" from the quote "team collaboration", a strict false negative). The older quote-is-real downgrade has not triggered live.
- The stricter rule has a cost: a requirement such as "Teamwork" is `partial` even when the profile lists a near-synonym. That is the rule working as asked, but it is a conservative result.
- "Partial" is still a judgement call, and matching varies from run to run even with a cached extraction.

---

## Application status tracker (`applications.py`, `tracker.py`, `tracker_settings.py`, `track.py`)

The analyzer says which postings fit. The tracker records what happened after you applied. It is plain record-keeping: no API calls, no logins to employer portals (each portal has its own sign-in, and automated logins usually break the site's terms), and no new libraries. You type in what you saw.

### `analyzer/applications.py`: the data and the file

- **`AppStatus` and `STATUSES`:** the fixed list of statuses (`draft`, `submitted`, `under_review`, `assessment`, `interview`, `offer`, `rejected`, `withdrawn`, `no_response`). It is a `Literal`, the same trick `models.py` uses, so Pydantic refuses any other word.
- **`Application`:** one entry: company, role, job ID, link, date applied, status, date last checked, notes, resume file sent, and an optional path to the posting's analyzer report (so fit and outcome can be compared later).
- **`history`:** every status the application has had, with the date. **Why:** with only the current status, "interview" could mean you went through every stage or skipped the coding test. The history lets the progress bar tell a reached stage from a skipped one, and lets the no-response rule know when the status last changed.
- **`load_applications(path)`:** reads the file with `yaml.safe_load` (which only builds plain data, never runs code hidden in the file). A missing file means "no applications yet". Every bad entry is reported at once, by number and company, e.g. `entry 1 (Acme): status: unknown status 'pending'; allowed: draft, submitted, ...`.
- **`save_applications(path, apps)`:** writes a temporary file and then swaps it in. **Why:** if the program is stopped halfway, you still have the old file rather than half a file. Saving rewrites the file, so comments you typed into `applications.yaml` by hand are not kept.
- **Privacy:** the real `applications.yaml` is git-ignored, because it shows where you applied and the outcomes. Only the fictional `applications.example.yaml` is committed, and the tests only ever use test data.

### `analyzer/tracker.py`: the progress bar and the rules

- **`progress_bar(app)`:** five stages, Submitted → Under review → Assessment → Interview → Offer, like a delivery tracker. `●` = reached, `○` = not reached or skipped, `✕` = rejected or withdrawn at that stage (the bar stops there). A date applied counts as Submitted, so a hand-written entry with no history still draws sensibly.

  ```
  #2  Sample Bank · Technology Intern
      ● Submitted ─ ○ Under review ─ ✕ Assessment
      Rejected · last checked 2026-10-20
  ```

  **Why plain characters:** no library needed, and tests can compare the output letter for letter.
- **Numbers (`#2`):** each entry's number is its place in the file. Entries are never deleted, so the number never changes, and `update 2 ...` always means the same application even when a filter hides others.
- **`is_archived(app, settings)`:** when archiving is on, `rejected`, `withdrawn` and `no_response` entries are "archived". **Why worked out from the status instead of stored:** nothing has to be moved, nothing can be lost, and turning the setting off brings every one of them straight back.
- **`apply_no_response_rule(apps, settings, today)`:** if the rule is on, an application that is waiting (`submitted`, `under_review`, `assessment` or `interview`) and whose status has not changed for N weeks becomes `no_response`. **Why count from the last status change, not the last check:** looking at the portal and seeing nothing new is exactly the "no response" case. Drafts, offers and closed applications are left alone. It runs when you list, and the change is saved and printed so it never happens silently.

### `analyzer/tracker_settings.py`: asked once

- **`TrackerSettings`:** `archive_closed` (default off), `show_archived_count` (default on), `no_response_rule` (default off) and `no_response_weeks` (default 6). A misspelled setting name is an error rather than being silently ignored.
- **`load_or_create_settings(path, ask)`:** the first time, if you are at the keyboard, it asks ("When an application is rejected or withdrawn, move it off your main list into an archive? Nothing is deleted.") and saves your answers to `tracker_settings.yaml` (git-ignored) with a comment above each line. If nobody is at the keyboard (tests, scripts), it saves the defaults. Edit the file to change your mind, or delete it to be asked again. **Why defaults off:** nothing moves or changes status unless you said so.

### `analyzer/track.py`: the commands

- `add`, `update NUMBER STATUS [--note ...]`, `list [--status S ...] [--archived]`. `update` also sets "last checked" to today; updating to the same status just records that you checked.
- **Filters:** `--status offer` shows only offers; repeat it to show several. Asking for a status by name shows matches even if they are archived, since you asked for them.
- **How it is tested:** `main()` takes `today` and `ask` as parameters, the same idea as passing a fake API function: tests fix the date and the answers, so the output is the same every run.

## Saved copies and "why was I invited?" (`snapshots.py`, `documents.py`, `why.py`)

Before an interview you need to know exactly what the employer saw, and the tracker only stored the résumé's file name.

### `analyzer/snapshots.py`: exact copies you can trust
- **What:** `--resume` and `--posting` copy the file into `application_files/resumes/` or `postings/`, and the entry records the original location, the size, the date and a SHA-256 fingerprint.
- **Why a fingerprint as the file name:** a fingerprint is a long code computed from the file's bytes; any change to the file gives a different code. Naming the copy by it means two different files can never overwrite each other, the same résumé sent to five jobs is stored once, and `show` can tell whether your original was edited since (it compares fingerprints).
- **Why check before every read:** `applications.yaml` can be edited by hand, so the recorded path isn't trusted. A copy is read only if it is inside `application_files/`, isn't a link, and still has its recorded fingerprint. This stops a typo or a planted path (for example `../.env`) from sending the wrong file to the API.
- **Same input rules as the analyzer:** links are refused (a link can point anywhere, such as `.env`), only regular PDF, `.txt` or `.md` files up to 5 MB are copied, and copies are readable only by you (file mode 600). The folder is git-ignored because résumés hold personal details.

### `analyzer/documents.py`: getting text out
- **Library choice: `pypdf`.** Résumés and saved postings are usually PDFs. `pypdf` is widely used, pure Python (no other programs to install) and has no dependencies of its own. It is pinned to an exact version that `pip-audit` reported clean. The alternative, converting every file to text by hand, is easy to forget.
- **Limits:** 20 pages and 100,000 characters, the same text ceiling as a posting, so a wrong file fails fast with a clear message instead of costing credits.
- **Contact details removed:** email addresses and phone numbers are replaced with `[email]` and `[phone]` before anything is sent. Matching skills never needs them.

### `analyzer/why.py`: the comparison
- **Reuses the analyzer, with the résumé as the profile.** The posting goes through the same extraction (cached by the saved posting's fingerprint) and the same three-pass matching. The only new part is turning résumé text into citable lines.
- **Splitting the résumé:** each line becomes an item (`résumé line 7`). A PDF breaks a long bullet across lines, so a line that continues an unfinished bullet is joined back to it; otherwise a quote that crosses the break could never be checked. A line like `Languages: Python, SQL, Java` gives labeled terms, so exact skill names match in code without asking the model.
- **Never inventing reasons:** the model is not asked to write a story about why you were picked. The report is built by code from verified matches: "likely stood out" lists only requirements your résumé states, each with the line it relies on; a "matched" verdict whose quote isn't really in that line is downgraded to "partly shown", exactly as in the analyzer. The report says plainly that it compares documents and is not the employer's reason.
- **Ranking:** required items first, then preferred, then tech stack, then duties, because a posting's "required" list is what screeners check first.
- **Cost:** one call to extract the posting (then cached) and at most one to match the rest; exact skill names cost nothing.
- **How it is tested:** fictional résumés and postings only, a fake model, and a small PDF built inside the test. Each safety check (links, paths outside the folder, altered copies, contact removal, bullet joining) was switched off in a throwaway copy to confirm a test fails without it.

---

## v1.0 additions (`gaps.py`, and small changes elsewhere)


- **`analyzer/gaps.py`:** reads every `output/*.json` report (skipping `*.extraction.json` and failed reports), keeps `missing` and `partial` results in the skill categories, groups them by `canonical()` so spellings merge through the alias table, and sorts by postings missing it, then postings requiring it, then postings showing it partly. A posting where a requirement is both missing and partial counts as missing. No API calls, and nothing is written.
- **`llm.py` / `cli.py`:** `LLMFatalError` (a subclass of `LLMError`) is raised for a missing key or a 401. `analyze_folder` writes that posting's failed report and returns 1 at once, printing how many postings were not attempted. Other errors still let the run continue.
- **`profile.py`:** `certifications` entries (a string, or a mapping with `name`) become `certifications[N]` items whose whole name is a token-match term.
- **`applications.py` / `track.py`:** `find_duplicate` compares company and job ID (or company and role when either side has no ID), ignoring case and extra spaces; `add` refuses a duplicate unless `--allow-duplicate`. Saving uses a YAML dumper with aliases turned off, so no `&id001` markers.

## The browser interface (`analyzer/web/`)

- **`create_app(base_dir, llm_call, today)`** builds a Flask app for one project folder. Like the rest of the code, it takes the model function and the date as parameters, so tests pass a fake model and a fixed date. This pattern is called an *application factory*.
- **Routes are thin.** Each one reads the form, calls an existing function (`load_applications`, `find_duplicate`, `save_snapshot`, `analyze_posting`, `collect_gaps`, `build_why_report`) and renders a template. No matching or tracking logic lives in the web layer.
- **`_guard` (before every request):** refuses a `Host` header that is not this computer, and refuses any POST without the per-start secret token.
- **The account:** `save_account` writes the name and `generate_password_hash(password)` (scrypt with a random salt) to `web_account.json` with mode 600; the password is never stored. `_guard` sends every request to `/setup` when no account exists and to `/login` when the browser is not signed in; only the login, setup and static files are open. `sign_in` stores the name and the last 16 characters of the hash in the signed session cookie, so `signed_in` fails for every browser once the password (and so the hash) changes. `login` checks the password even when the name is wrong, so both take the same time, and pauses logins for 30 seconds after 5 failures in a row.
- **Theme:** `static/theme.js` runs in `<head>` and sets `data-theme` from `localStorage` before the page is drawn; the CSS has the dark colours once for "system is dark and Light not chosen" and once for "Dark chosen".
- **`_headers` (after every request):** adds the Content-Security-Policy, `nosniff` and `no-store`.
- **`stepper(app)`:** the progress bar as data (label, done/todo/stopped), built from the same `reached_stages` the text bar uses.
- **`report_names()`:** the only source of valid posting names. A name from the address bar is compared with this list and never joined into a path.
- **`save_upload`:** writes an upload to a temporary folder and hands it to `save_snapshot`, so uploads get the same checks as files given on the command line.
- **Templates** (`templates/`) escape every value automatically. `_macros.html` holds the shared pieces (stepper, badges, the fit meter, the hidden token field). The fit meter is an SVG because the content policy forbids inline style attributes.
- **`static/style.css`** is hand-written with colour variables and a dark set; **`static/app.js`** only disables a button while a slow request runs.

## Five questions a reviewer might ask

**1. How do you stop the model from claiming skills you do not have, or overstating the ones you do?**
Layers. The prompt says `matched` only when a profile item explicitly states the requirement, and inference is `partial` at most. Every citable item has an ID the model must return, and code checks the ID exists. For `matched`, the model must also quote the exact words, and code checks the quote really appears in that item, otherwise the verdict is downgraded to `partial`. The prompt is a request; the code checks are the guarantee. The limit is that code proves the quote is real, not that it states the requirement.

**2. Why do exact matching in code before asking the model?**
Cost and reliability. Exact matches like "Python" need no judgement, so code decides them instantly and deterministically. It also guards against known model mistakes: whole-word matching with an alias table means "Java" can never match "JavaScript". The model only sees what code could not resolve, in one batched call per posting.

**3. How did you make results more repeatable, and what is still not?**
I cache each posting's extracted JSON, keyed on a fingerprint of the posting text and of the extraction instructions, so an unchanged posting gives the same requirement list every run and costs nothing to re-extract. Changing the text or the instructions invalidates it. What is still not repeatable is matching: the model is called each run and borderline calls can flip between partial and missing. I measured this live: with an identical cached extraction, two runs gave different partial/missing counts. I also saw how much the cache hides: re-extracting one unchanged posting gave 12 skill requirements instead of 25.

**4. How did you test code that depends on a paid API?**
`match_posting`, `extract_cached` and the CLI take the API function as a parameter. Tests pass in a fake that returns fixed answers, so they are free and repeatable. For example, a test gives the fake an invented quote for "write test cases" against a sample project entry and asserts the result is `partial`, not `matched`. The same fake-client approach covers the API wrapper: tests make the fake raise a rate-limit, timeout or bad-key error, or return a refusal or cut-off reply, and assert each becomes a clear one-line failure. I confirmed those tests have teeth by deleting each check in a throwaway copy and watching the matching test fail. The gap is that a fake cannot test prompt wording or prove the real API accepts the request, so I checked those with live runs, and some failure types (rate limits, timeouts) have only been faked, not seen for real.

**5. Why list eligibility requirements separately instead of matching them?**
A minimum GPA, a degree status or work authorization is a yes/no fact about the applicant, not a skill a profile can show. Matching them would produce meaningless labels, and it risks the tool appearing to certify something it cannot know. So they are extracted in the posting's own wording into their own report section and left for the user to check. Application deadlines and program dates went into the same section as separate entries after a live run showed they had been missed entirely (one posting's stated application deadline was not listed). The weakness is that extraction is the model's judgement too: it listed things like weekly hours and a minimum time commitment under "other", filed a program length under program dates, and an item could still be missed.
