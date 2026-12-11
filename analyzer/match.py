"""Compare a posting's requirements to the profile.

Pass 1 (code): whole-token equality against labeled profile terms.
Pass 2 (model): every still-unresolved requirement for the posting, in ONE batched call.
Pass 3 (code): validate each model verdict; anything without a real profile ID becomes missing,
and a "matched" verdict is kept only if its quote is real AND shares a content word with the
requirement (so "version control systems" cannot be matched by the quote "Git").
"""

import re
from typing import Callable, Dict, List, Optional

from analyzer.llm import parse_structured
from analyzer.models import (
    CATEGORIES,
    MatchResult,
    ModelJudgements,
    PostingExtraction,
    ProfileItem,
    Requirement,
)
from analyzer.tokens import ALIASES, canonical, find_token_match, tokenize

MIN_QUOTE_CHARS = 3

# Words that say nothing about WHICH skill is meant. A quote that shares only these with the
# requirement ("experience", "strong", "with") does not state that requirement.
FILLER_WORDS = frozenset(
    """a an and or the of in on to for with by as at from into using use via etc is are be
    experience experienced knowledge knowledgeable skill skills ability able strong solid good
    excellent proficiency proficient familiarity familiar understanding basic working work
    including related relevant other one more least plus year years""".split()
)


def _stem(word: str) -> str:
    """A deliberately crude stem so "tests"/"testing"/"tested" all become "test"."""
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def content_words(text: str) -> set:
    """The words of `text` that name something, normalized for comparison."""
    words = set()
    for token in tokenize(text):
        token = ALIASES.get(token, token)
        if token in FILLER_WORDS or len(token) < 2:
            continue
        words.add(_stem(token))
    return words


def quote_states_requirement(quote: str, requirement: str) -> bool:
    """True if the quote shares at least one content word with the requirement.

    This is a floor, not a proof: it cannot tell that a quote fully states a requirement, but it
    reliably catches the case seen live, where the model matched a general requirement to a
    specific skill using outside knowledge ("version control systems" from "Git").
    """
    return bool(content_words(quote) & content_words(requirement))

SYSTEM = """You compare internship requirements to a candidate profile.
For each requirement, return one judgement with:
- status "matched": ONLY when a single profile item explicitly states the requirement in its own words.
  Inference, "related work" or a similar activity is never matched.
- status "partial": a profile item is related, or the requirement could be inferred from it, but the item does not state it.
- status "missing": no profile item supports it.
- evidence_id: the exact ID in square brackets of the one profile item you relied on, or null for missing.
- evidence_quote: for "matched" only, copy character for character the words from that item that state
  the requirement; otherwise null.
- reason: one short sentence.
Rules:
- Use only what the profile items literally say. Never assume a skill the candidate did not list.
- A similar name is not the same skill (Java is not JavaScript; SQL is not NoSQL).
- If unsure between matched and partial, choose partial. If unsure between partial and missing, choose missing.
- Return exactly one judgement per requirement_index."""


def requirements_from(extraction: PostingExtraction) -> List[Requirement]:
    """All requirements in category order, keeping only the first of any repeats.

    The model often lists one item under two categories (e.g. required skill and tech
    stack). The first occurrence wins, so "required" outranks "tech stack".
    """
    seen = set()
    requirements: List[Requirement] = []
    for cat in CATEGORIES:
        for text in getattr(extraction, cat):
            key = canonical(text) or (text.strip().lower(),)
            if key in seen:
                continue
            seen.add(key)
            requirements.append(Requirement(category=cat, text=text))
    return requirements


def _missing(req: Requirement, reason: str, method: str) -> MatchResult:
    return MatchResult(
        category=req.category, requirement=req.text, status="missing", reason=reason, method=method
    )


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _quote_in_item(quote: Optional[str], item: ProfileItem) -> bool:
    """True if `quote` is real wording from the item (ignoring case and spacing)."""
    q = _normalize(quote or "")
    return len(q) >= MIN_QUOTE_CHARS and q in _normalize(item.text)


def _build_prompt(unresolved: List[Requirement], profile: List[ProfileItem]) -> str:
    items = "\n".join(f"[{p.id}] {p.text}" for p in profile)
    reqs = "\n".join(f"{i}. ({r.category}) {r.text}" for i, r in enumerate(unresolved))
    return f"<profile>\n{items}\n</profile>\n\n<requirements>\n{reqs}\n</requirements>"


def match_posting(
    extraction: PostingExtraction,
    profile: List[ProfileItem],
    llm_call: Callable = parse_structured,
) -> List[MatchResult]:
    requirements = requirements_from(extraction)
    results: Dict[int, MatchResult] = {}
    unresolved: List[int] = []

    for i, req in enumerate(requirements):
        item = find_token_match(req.text, profile)
        if item:
            results[i] = MatchResult(
                category=req.category,
                requirement=req.text,
                status="matched",
                evidence_id=item.id,
                evidence_text=item.text,
                reason=f"Exact match with listed term in {item.id}.",
                method="token",
            )
        else:
            unresolved.append(i)

    if unresolved and not profile:
        for i in unresolved:
            results[i] = _missing(requirements[i], "Profile is empty.", "validation")
    elif unresolved:
        batch = [requirements[i] for i in unresolved]
        judged = llm_call(SYSTEM, _build_prompt(batch, profile), ModelJudgements)
        by_id = {p.id: p for p in profile}
        seen = set()
        for j in judged.judgements:
            if not 0 <= j.requirement_index < len(batch) or j.requirement_index in seen:
                continue
            seen.add(j.requirement_index)
            idx = unresolved[j.requirement_index]
            req = requirements[idx]
            if j.status == "missing":
                results[idx] = _missing(req, j.reason, "model")
            elif j.evidence_id in by_id:
                item = by_id[j.evidence_id]
                status, reason, method = j.status, j.reason, "model"
                quote = j.evidence_quote if _quote_in_item(j.evidence_quote, item) else None
                if status == "matched" and quote is None:
                    # "matched" needs a verifiable quote; otherwise it is inference at best.
                    status, method = "partial", "validation"
                    reason = f"Downgraded from matched: no exact quote from {item.id} states this. {j.reason}"
                elif status == "matched" and not quote_states_requirement(quote, req.text):
                    # A real quote that names something else is outside knowledge, not evidence.
                    status, method = "partial", "validation"
                    reason = (f"Downgraded from matched: the quote {quote!r} shares no words with the "
                              f"requirement, so {item.id} does not state it. {j.reason}")
                results[idx] = MatchResult(
                    category=req.category,
                    requirement=req.text,
                    status=status,
                    evidence_id=item.id,
                    evidence_text=item.text,
                    evidence_quote=quote,
                    reason=reason,
                    method=method,
                )
            else:
                results[idx] = _missing(
                    req,
                    f"Model said {j.status} but cited no valid profile item ({j.evidence_id!r}).",
                    "validation",
                )
        for k, idx in enumerate(unresolved):
            if k not in seen:
                results[idx] = _missing(requirements[idx], "Model returned no verdict.", "validation")

    return [results[i] for i in range(len(requirements))]
