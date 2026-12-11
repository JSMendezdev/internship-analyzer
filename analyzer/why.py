""""Why was I invited?": compare an application's saved posting with the saved résumé.

It reuses the analyzer's own steps, with the résumé in place of profile.yaml, because the
résumé is what the employer actually saw:
  1. extract the posting's requirements (cached by the posting's text);
  2. match each requirement against résumé lines: exact skill names in code first, then
     one model call for the rest, then code checks every "matched" quote really is in the line;
  3. rank what the résumé clearly shows (required before preferred), and list the gaps.

No narrative is generated, so nothing can be invented: every "stood out" point cites a
résumé line. It is a comparison of two documents, not the employer's stated reason.
"""

import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from analyzer.applications import Application
from analyzer.documents import read_document_text, remove_contact_details
from analyzer.extract import extract_cached
from analyzer.llm import parse_structured
from analyzer.match import match_posting
from analyzer.models import CATEGORIES, EligibilityItem, MatchResult, ProfileItem
from analyzer.snapshots import SnapshotError, read_snapshot

BULLETS = "•●▪‣◦*-–"
# "Languages: Python, SQL, Java" -> labeled terms, so exact skill names match in code.
_LABELED_LIST = re.compile(r"^([A-Za-z][A-Za-z &/]{0,40}):\s*(.+,.+)$")

CATEGORY_TITLES = {
    "required_skills": "Required",
    "preferred_skills": "Preferred",
    "tech_stack": "Tech stack",
    "responsibilities": "What the role does",
}
# Ranking: what the posting requires counts most, then what it prefers.
RANK = ["required_skills", "preferred_skills", "tech_stack", "responsibilities"]
assert sorted(RANK) == sorted(CATEGORIES)


def resume_items(text: str) -> List[ProfileItem]:
    """Split résumé text into citable lines.

    A bullet that wraps onto following lines is joined back into one item (a PDF breaks
    lines by width), so a quote that spans the wrap can still be checked.
    """
    items: List[Tuple[str, bool]] = []  # (text, started with a bullet)
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        is_bullet = line[0] in BULLETS
        if is_bullet:
            line = line[1:].strip()
            if not line:
                continue
        if items and not is_bullet:
            prev, prev_bullet = items[-1]
            if prev_bullet and not prev.endswith("."):
                items[-1] = (f"{prev} {line}", True)
                continue
        items.append((line, is_bullet))

    out: List[ProfileItem] = []
    for n, (line, _) in enumerate(items, start=1):
        terms: List[str] = []
        m = _LABELED_LIST.match(line)
        if m:
            terms = [t.strip() for t in m.group(2).split(",") if t.strip()]
        out.append(ProfileItem(id=f"résumé line {n}", text=line, terms=terms))
    return out


class WhyReport:
    def __init__(self, app: Application, results: List[MatchResult], eligibility: List[EligibilityItem]):
        self.app = app
        self.results = results
        self.eligibility = eligibility

    def by(self, status: str) -> List[MatchResult]:
        picked = [r for r in self.results if r.status == status]
        return sorted(picked, key=lambda r: RANK.index(r.category))

    def counts(self) -> Dict[str, Tuple[int, int]]:
        """category -> (clearly shown on the résumé, total in the posting)"""
        out = {}
        for cat in RANK:
            in_cat = [r for r in self.results if r.category == cat]
            if in_cat:
                out[cat] = (sum(r.status == "matched" for r in in_cat), len(in_cat))
        return out


def build_why_report(
    app: Application, store: Path, cache_dir: Path, llm_call: Callable = parse_structured
) -> WhyReport:
    if app.posting_file is None or app.resume_file is None:
        missing = [n for n, f in (("posting", app.posting_file), ("résumé", app.resume_file)) if f is None]
        raise SnapshotError(
            f"no saved {' or '.join(missing)} for this application; add with: "
            "python -m analyzer.track attach NUMBER --posting FILE --resume FILE"
        )
    posting_text = read_document_text(read_snapshot(app.posting_file, store))
    resume_text = remove_contact_details(read_document_text(read_snapshot(app.resume_file, store)))
    items = resume_items(resume_text)

    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache = cache_dir / f"{app.posting_file.sha256}.extraction.json"
    extraction, _ = extract_cached(posting_text, cache, llm_call)
    results = match_posting(extraction, items, llm_call)
    return WhyReport(app, results, extraction.eligibility)


def _evidence(r: MatchResult, width: int = 110) -> str:
    text = r.evidence_quote or r.evidence_text or ""
    if len(text) > width:
        text = text[: width - 1].rstrip() + "…"
    return f'"{text}" ({r.evidence_id})'


def render_why(report: WhyReport, number: int) -> str:
    app = report.app
    job = f" ({app.job_id})" if app.job_id else ""
    lines = [
        f"Why #{number} may have stood out: {app.company} · {app.role}{job}",
        f"Compared the saved posting ({Path(app.posting_file.original).name}) "
        f"with the saved résumé ({Path(app.resume_file.original).name}).",
        "This compares the two documents. It is not the employer's stated reason.",
        "",
        "Your résumé clearly shows:",
    ]
    for cat, (shown, total) in report.counts().items():
        lines.append(f"  {CATEGORY_TITLES[cat]}: {shown} of {total}")

    def section(title: str, status: str, mark: str, with_evidence: bool) -> None:
        picked = report.by(status)
        lines.extend(["", title])
        if not picked:
            lines.append("  (none)")
            return
        current: Optional[str] = None
        for r in picked:
            if r.category != current:
                current = r.category
                lines.append(f"  {CATEGORY_TITLES[current]}")
            detail = f" — {_evidence(r)}" if with_evidence else ""
            lines.append(f"    {mark} {r.requirement}{detail}")

    section("Likely stood out (stated on your résumé):", "matched", "✓", True)
    section("Partly shown (related, but not stated outright; be ready to explain):", "partial", "~", True)
    section("Not on your résumé (prepare an honest answer):", "missing", "✗", False)
    if report.eligibility:
        lines.extend(["", "Check yourself (eligibility, never matched):"])
        lines.extend(f"    - [{e.kind}] {e.text}" for e in report.eligibility)
    return "\n".join(lines)
