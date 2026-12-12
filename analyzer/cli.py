"""Analyze every posting in a folder against profile.yaml.

Usage: python -m analyzer.cli [--postings postings] [--profile profile.yaml] [--out output]
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, List, Optional

from analyzer.extract import extract_cached
from analyzer.llm import LLMError, LLMFatalError, parse_structured, redact_secrets
from analyzer.match import match_posting
from analyzer.profile import load_profile


# A real posting is a few KB. Anything far larger is probably the wrong file, and sending it
# would cost API credits for nothing. 100 KB is roughly 25,000 tokens.
MAX_POSTING_BYTES = 100_000


class PostingFileError(Exception):
    """A file in the postings folder that the analyzer refuses to read."""


def _check_posting_file(path: Path) -> None:
    """Only read ordinary files of a sensible size from the postings folder.

    A symbolic link named like a posting could point anywhere on the computer (for example
    at .env), and its contents would then be sent to the API. So links are never followed.
    """
    if path.is_symlink():
        raise PostingFileError("skipped: this is a symbolic link; only regular files are read")
    if not path.is_file():
        raise PostingFileError("skipped: not a regular file")
    size = path.stat().st_size
    if size > MAX_POSTING_BYTES:
        raise PostingFileError(f"skipped: file is {size:,} bytes; the limit is {MAX_POSTING_BYTES:,}")


def _failure_message(exc: Exception) -> str:
    """One line for the report: our own errors are already worded; others get their type name.
    Any API key in the text is replaced before the message is printed or saved."""
    text = " ".join(str(exc).split())
    own = isinstance(exc, (LLMError, PostingFileError))
    return redact_secrets(text if own else f"{type(exc).__name__}: {text}")


def analyze_posting(path: Path, profile: list, out_dir: Path, llm_call: Callable = parse_structured):
    """Analyze one posting file and write its report to out_dir.

    Returns (report, from_cache, error). `error` is the exception for a failed posting (its
    report is then a one-line "failed" record), or None on success. Shared by the command
    line and the web interface, so both produce identical reports.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    from_cache, error = False, None
    try:
        _check_posting_file(path)
        extraction, from_cache = extract_cached(
            path.read_text(), out_dir / f"{path.stem}.extraction.json", llm_call
        )
        results = match_posting(extraction, profile, llm_call)
    except Exception as exc:  # one bad posting should not stop a run
        error = exc
        report = {"posting": path.name, "status": "failed", "error": _failure_message(exc)}
    else:
        counts = Counter(r.status for r in results)
        report = {
            "posting": path.name,
            "extraction": extraction.model_dump(),
            "eligibility_to_check_yourself": [e.model_dump() for e in extraction.eligibility],
            "summary": {s: counts.get(s, 0) for s in ("matched", "partial", "missing")},
            "results": [r.model_dump() for r in results],
        }
    (out_dir / f"{path.stem}.json").write_text(json.dumps(report, indent=2))
    return report, from_cache, error


def analyze_folder(
    postings_dir: Path, profile_path: Path, out_dir: Path, llm_call: Callable = parse_structured
) -> int:
    profile = load_profile(profile_path)
    if not profile:
        print(f"Warning: {profile_path} has no filled-in items; everything will be 'missing'.")

    files = sorted(postings_dir.glob("*.txt"))
    if not files:
        print(f"No .txt postings found in {postings_dir}.")
        return 1

    failures = 0
    for n, path in enumerate(files):
        report, from_cache, error = analyze_posting(path, profile, out_dir, llm_call)
        if error is not None:
            failures += 1
            print(f"{path.name}: FAILED - {report['error']}")
            if isinstance(error, LLMFatalError):
                # A missing or wrong key fails every request the same way, so stop here
                # rather than send one doomed request per posting.
                left = len(files) - n - 1
                if left:
                    print(f"Stopped: the same error would repeat; {left} posting(s) not attempted.")
                return 1
            continue
        s = report["summary"]
        note = " (extraction cached)" if from_cache else ""
        print(f"{path.name}: {s['matched']} matched, {s['partial']} partial, {s['missing']} missing{note}")
        for e in report["eligibility_to_check_yourself"]:
            print(f"    check yourself [{e['kind']}]: {e['text']}")

    return 1 if failures else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Internship Posting Analyzer")
    parser.add_argument("--postings", type=Path, default=Path("postings"))
    parser.add_argument("--profile", type=Path, default=Path("profile.yaml"))
    parser.add_argument("--out", type=Path, default=Path("output"))
    args = parser.parse_args(argv)
    return analyze_folder(args.postings, args.profile, args.out)


if __name__ == "__main__":
    sys.exit(main())
