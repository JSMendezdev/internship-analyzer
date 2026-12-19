"""The application kit: what you need for one posting, gathered and ready to paste.

It applies to nothing and sends nothing. It only rearranges an analysis that already exists,
so it costs no API call, and it keeps the project's rule: nothing is shown as yours unless a
profile item was cited for it.
"""

from typing import List, Optional

# Conditions that most often end an application early; listed first and marked.
READ_CAREFULLY = ("gpa", "work_authorization", "degree", "major", "deadline")


def _evidence(result: dict) -> Optional[str]:
    """The cited profile wording for a result, or None when nothing was cited."""
    if not result.get("evidence_id"):
        return None
    return result.get("evidence_quote") or result.get("evidence_text") or None


def build_kit(report: dict) -> dict:
    """Turn one saved analysis into the parts of the kit page."""
    results = [r for r in report.get("results") or [] if isinstance(r, dict) and r.get("requirement")]

    missing_required = [r["requirement"] for r in results
                        if r.get("category") == "required_skills" and r.get("status") == "missing"]

    conditions = [e for e in report.get("eligibility_to_check_yourself") or []
                  if isinstance(e, dict) and e.get("text")]
    conditions.sort(key=lambda e: e.get("kind") not in READ_CAREFULLY)  # stable: keeps posting order

    points: List[dict] = []
    seen = set()
    for status in ("matched", "partial"):
        for r in results:
            evidence = _evidence(r)
            key = (r["requirement"].casefold(), r.get("evidence_id"))
            if r.get("status") != status or evidence is None or key in seen:
                continue
            seen.add(key)
            points.append({"status": status, "requirement": r["requirement"], "evidence": evidence})

    # Skills to paste: your own wording from profile.yaml, and only for full matches.
    skills: List[str] = []
    for r in results:
        if (r.get("status") == "matched" and str(r.get("evidence_id") or "").startswith("skills[")
                and r.get("evidence_text") and r["evidence_text"] not in skills):
            skills.append(r["evidence_text"])

    return {
        "missing_required": missing_required,
        "conditions": [{"kind": e.get("kind", "other"), "text": e["text"],
                        "careful": e.get("kind") in READ_CAREFULLY} for e in conditions],
        "points": points,
        "points_text": "\n".join(f"- {p['requirement']}: {p['evidence']}"
                                 for p in points if p["status"] == "matched"),
        "skills": skills,
        "skills_text": ", ".join(skills),
    }
