"""Load profile.yaml into citable ProfileItems with stable IDs."""

from pathlib import Path
from typing import List, Union

import yaml

from analyzer.models import ProfileItem


def _is_placeholder(value: object) -> bool:
    return isinstance(value, str) and value.strip().startswith("<")


def load_profile(path: Union[str, Path]) -> List[ProfileItem]:
    data = yaml.safe_load(Path(path).read_text()) or {}
    items: List[ProfileItem] = []

    for i, skill in enumerate(data.get("skills") or []):
        name = skill.get("name")
        if not name or _is_placeholder(name):
            continue
        level = skill.get("level")
        text = f"{name} ({level})" if level and not _is_placeholder(level) else name
        items.append(ProfileItem(id=f"skills[{i}]", text=text, terms=[name]))

    for i, project in enumerate(data.get("projects") or []):
        name = project.get("name")
        if not name or _is_placeholder(name):
            continue
        techs = [t for t in project.get("technologies") or [] if not _is_placeholder(t)]
        text = f"{name}: {project.get('description', '')}".strip()
        if techs:
            text += f" Technologies: {', '.join(techs)}."
        items.append(ProfileItem(id=f"projects[{i}]", text=text, terms=techs))

    for i, job in enumerate(data.get("experience") or []):
        title = job.get("title")
        if not title or _is_placeholder(title):
            continue
        highlights = [h for h in job.get("highlights") or [] if not _is_placeholder(h)]
        text = f"{title} at {job.get('organization', '')} ({job.get('dates', '')})"
        if highlights:
            text += ": " + " ".join(highlights)
        # Free-text highlights are left to the model; no exact-match terms here.
        items.append(ProfileItem(id=f"experience[{i}]", text=text, terms=[]))

    for i, cert in enumerate(data.get("certifications") or []):
        # Either a plain string ("Example Cloud Fundamentals Certificate") or {name: ...}.
        name = cert.get("name") if isinstance(cert, dict) else cert
        if not isinstance(name, str) or not name.strip() or _is_placeholder(name):
            continue
        items.append(ProfileItem(id=f"certifications[{i}]", text=f"Certification: {name}", terms=[name]))

    return items
