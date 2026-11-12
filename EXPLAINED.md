# EXPLAINED: `llm.py`, `extract.py` and `match.py`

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
- A requirement the model skipped becomes `missing`.

*Without this pass:* the model could cite `projects[99]`, or claim "explicit" with no proof, and still get credit.

**Return.** Rebuilds the results in the original requirement order. Each result records its `method` ("token", "model" or "validation") so you can see who decided it, and verified quotes are saved as `evidence_quote`.

**Known gaps:**
- A quote check proves wording is real, not that it states the requirement.
- On the live run after this change, the model followed the stricter prompt by itself, so the code downgrade did not trigger. It is covered by tests only, not seen live.
- The stricter rule has a cost: a requirement such as "Teamwork" is `partial` even when the profile lists a near-synonym. That is the rule working as asked, but it is a conservative result.
- "Partial" is still a judgement call, and matching varies from run to run even with a cached extraction.

---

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
