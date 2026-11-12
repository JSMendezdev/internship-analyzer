"""Code-based first matching pass: normalized whole-token equality plus an alias table.

No substring or fuzzy matching. Two terms match only when their canonical token
sequences are identical, so "Java" never matches "JavaScript".
"""

import re
from typing import List, Optional, Tuple

from analyzer.models import ProfileItem

# Explicit aliases: normalized form -> canonical form. Keys may be multi-token.
ALIASES = {
    "js": "javascript",
    "ecmascript": "javascript",
    "ts": "typescript",
    "py": "python",
    "python3": "python",
    "golang": "go",
    "node": "node.js",
    "nodejs": "node.js",
    "reactjs": "react",
    "react.js": "react",
    "vuejs": "vue",
    "vue.js": "vue",
    "postgres": "postgresql",
    "k8s": "kubernetes",
    "amazon web services": "aws",
    "google cloud platform": "gcp",
    "google cloud": "gcp",
    "ml": "machine learning",
    "c sharp": "c#",
    "cpp": "c++",
    "html5": "html",
    "css3": "css",
}

# Keeps + # . inside tokens so "c++", "c#", "node.js" and ".net" survive intact.
_TOKEN = re.compile(r"\.?[a-z0-9][a-z0-9+#.]*")


def tokenize(text: str) -> List[str]:
    tokens = _TOKEN.findall(text.lower())
    return [t.rstrip(".") for t in tokens if t.rstrip(".")]


def canonical(text: str) -> Tuple[str, ...]:
    tokens = tokenize(text)
    phrase = " ".join(tokens)
    if phrase in ALIASES:
        return tuple(tokenize(ALIASES[phrase]))
    out: List[str] = []
    for t in tokens:
        out.extend(tokenize(ALIASES[t]) if t in ALIASES else [t])
    return tuple(out)


def terms_match(a: str, b: str) -> bool:
    ca, cb = canonical(a), canonical(b)
    return bool(ca) and ca == cb


def find_token_match(requirement: str, profile: List[ProfileItem]) -> Optional[ProfileItem]:
    """Return the first profile item with a labeled term equal to the requirement."""
    for item in profile:
        if any(terms_match(requirement, term) for term in item.terms):
            return item
    return None
