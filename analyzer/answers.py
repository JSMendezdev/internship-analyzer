"""Your reusable application answers, kept in application_answers.yaml (git-ignored).

Application forms ask the same questions again and again (school, graduation date, work
authorization, veteran status). You type each answer once, in your own words, and the kit
page shows them with a Copy button. Nothing here is written for you or sent anywhere.
"""

import os
import tempfile
from pathlib import Path
from typing import List, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_ANSWERS = 40


class AnswersError(Exception):
    pass


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2000)


def load_answers(path: Union[str, Path]) -> List[Answer]:
    path = Path(path)
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or []
        if not isinstance(data, list):
            raise AnswersError(f"{path.name} could not be read: it must be a list of answers.")
        return [Answer.model_validate(item) for item in data]
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise AnswersError(f"{path.name} could not be read: {exc}") from exc


def save_answers(path: Union[str, Path], answers: List[Answer]) -> None:
    """Write the whole list in one step, readable only by you (these answers are personal)."""
    path = Path(path)
    if len(answers) > MAX_ANSWERS:
        raise AnswersError(f"You can keep up to {MAX_ANSWERS} answers.")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".answers-")
    try:
        with os.fdopen(fd, "w") as f:
            yaml.safe_dump([a.model_dump() for a in answers], f, allow_unicode=True, sort_keys=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
