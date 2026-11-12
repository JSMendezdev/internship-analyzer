"""Posting text -> PostingExtraction via the model."""

import hashlib
import json
from pathlib import Path
from typing import Callable, Tuple

from analyzer.llm import parse_structured
from analyzer.models import PostingExtraction

SYSTEM = """You extract structured data from internship postings.
Rules:
- Only include items the posting actually states. Do not infer or add anything.
- Skills and tech stack entries are short names (e.g. "Python", "Docker", "REST APIs"), one per entry.
  Split combined phrases like "Java or C++" into separate entries.
- required_skills: skills the posting says are required or must-have.
- preferred_skills: skills described as preferred, nice-to-have, a plus, or bonus.
- responsibilities: short phrases describing what the intern will do.
- tech_stack: tools, languages, frameworks and platforms the team uses.
- eligibility: education and eligibility conditions the posting states, one per entry, each with a kind:
  "gpa" (minimum GPA), "degree" (degree or enrollment status), "major" (required or preferred majors),
  "work_authorization" (work authorization or visa conditions), "deadline" (a stated application deadline,
  or an application-timing statement such as "reviewed on a rolling basis"), "program_dates" (the
  internship's start and end dates, available periods or schedule options; one entry per option),
  "other" (any other stated condition for applying, such as transcript submission, a minimum time
  commitment or a full-time availability rule). Copy the posting's own wording, dates and numbers exactly;
  do not paraphrase. Only include dates and deadlines the posting states; never infer them.
  These belong only in eligibility, never in the skills lists.
- Use an empty list when the posting says nothing for a field."""


def extract_posting(text: str, llm_call: Callable = parse_structured) -> PostingExtraction:
    return llm_call(SYSTEM, f"<posting>\n{text}\n</posting>", PostingExtraction)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_cached(
    text: str, cache_path: Path, llm_call: Callable = parse_structured
) -> Tuple[PostingExtraction, bool]:
    """Return (extraction, from_cache). Re-extracts only if the posting text or the
    extraction instructions changed, or the cache file is missing or unreadable."""
    text_hash, prompt_hash = _sha256(text), _sha256(SYSTEM)
    try:
        cached = json.loads(cache_path.read_text())
        if cached["text_sha256"] == text_hash and cached["prompt_sha256"] == prompt_hash:
            return PostingExtraction.model_validate(cached["extraction"]), True
    except Exception:  # missing, corrupt or old-format cache: just extract again
        pass
    extraction = extract_posting(text, llm_call)
    cache_path.write_text(
        json.dumps(
            {"text_sha256": text_hash, "prompt_sha256": prompt_hash, "extraction": extraction.model_dump()},
            indent=2,
        )
    )
    return extraction, False
