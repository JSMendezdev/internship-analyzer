"""Skills-gap report: across every analyzed posting, which requirements are missing most often.

Usage: python -m analyzer.gaps [--out output] [--top 15] [--include-responsibilities]

Reads the JSON reports that `python -m analyzer.cli` already wrote. Makes no API calls and
changes no files, so it is free and safe to run as often as you like.
"""

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from analyzer.tokens import canonical

SKILL_CATEGORIES = ("required_skills", "preferred_skills", "tech_stack")
LABEL = {"required_skills": "required", "preferred_skills": "preferred",
         "tech_stack": "tech stack", "responsibilities": "duty"}


@dataclass
class Gap:
    """One requirement (grouped by its canonical words) and where it fell short."""

    wordings: Counter = field(default_factory=Counter)
    missing_in: Set[str] = field(default_factory=set)
    partial_in: Set[str] = field(default_factory=set)
    required_in: Set[str] = field(default_factory=set)  # postings where it is a must-have

    @property
    def name(self) -> str:
        # The wording used most often; on a tie the longer one ("JavaScript" over "JS"), then
        # alphabetical, so the output never changes between runs.
        return min(self.wordings.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))[0]

    def sort_key(self) -> Tuple:
        return (-len(self.missing_in), -len(self.required_in), -len(self.partial_in), self.name.lower())


def _reports(out_dir: Path) -> List[dict]:
    reports = []
    for path in sorted(out_dir.glob("*.json")):
        if path.name.endswith(".extraction.json"):
            continue
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue  # not one of our reports
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            reports.append(data)  # failed postings have no "results" and are skipped
    return reports


def collect_gaps(reports: List[dict], include_responsibilities: bool = False) -> List[Gap]:
    categories = SKILL_CATEGORIES + (("responsibilities",) if include_responsibilities else ())
    gaps: Dict[Tuple[str, ...], Gap] = {}
    for report in reports:
        posting = report.get("posting", "?")
        for r in report["results"]:
            if r.get("category") not in categories or r.get("status") not in ("missing", "partial"):
                continue
            text = r.get("requirement", "").strip()
            key = canonical(text) or (text.lower(),)
            gap = gaps.setdefault(key, Gap())
            gap.wordings[text] += 1
            (gap.missing_in if r["status"] == "missing" else gap.partial_in).add(posting)
            if r["category"] == "required_skills":
                gap.required_in.add(posting)
    for gap in gaps.values():
        gap.partial_in -= gap.missing_in  # missing somewhere outranks partial for the same posting
    return sorted(gaps.values(), key=Gap.sort_key)


def render_gaps(gaps: List[Gap], posting_count: int, top: int) -> str:
    if not gaps:
        return f"No gaps found across {posting_count} posting(s)."
    lines = [
        f"Skills gaps across {posting_count} analyzed posting(s), most common first.",
        "Missing = no profile item supports it. Partial = related, but not stated.",
        "",
    ]
    width = min(max(len(g.name) for g in gaps[:top]), 40)
    for n, gap in enumerate(gaps[:top], start=1):
        name = gap.name if len(gap.name) <= width else gap.name[: width - 1] + "…"
        parts = []
        if gap.missing_in:
            parts.append(f"missing in {len(gap.missing_in)}")
        if gap.partial_in:
            parts.append(f"partial in {len(gap.partial_in)}")
        if gap.required_in:
            parts.append(f"required by {len(gap.required_in)}")
        lines.append(f"{n:>3}. {name:<{width}}  {', '.join(parts)}")
        where = sorted(gap.missing_in | gap.partial_in)
        lines.append(f"     {'':<{width}}  {', '.join(Path(p).stem for p in where)}")
    if len(gaps) > top:
        lines.append(f"\n{len(gaps) - top} more not shown (use --top to see more).")
    lines += [
        "",
        "Learn the top items first, but add a skill to profile.yaml only once you can back it up.",
        "Counts come from one extraction per posting; small samples mean small differences don't matter.",
    ]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Rank missing skills across all analyzed postings")
    parser.add_argument("--out", type=Path, default=Path("output"), help="folder with the analyzer's reports")
    parser.add_argument("--top", type=int, default=15, help="how many gaps to show")
    parser.add_argument("--include-responsibilities", action="store_true",
                        help="also rank duties (e.g. 'write unit tests'), not just skills")
    args = parser.parse_args(argv)
    if not args.out.is_dir():
        print(f"No reports folder at {args.out}. Run: python -m analyzer.cli", file=sys.stderr)
        return 1
    reports = _reports(args.out)
    if not reports:
        print(f"No analyzer reports in {args.out}. Run: python -m analyzer.cli", file=sys.stderr)
        return 1
    print(render_gaps(collect_gaps(reports, args.include_responsibilities), len(reports), max(args.top, 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
