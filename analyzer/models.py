"""Data shapes shared across the analyzer."""

from typing import List, Literal, Optional

from pydantic import BaseModel

Status = Literal["matched", "partial", "missing"]
Category = Literal["required_skills", "preferred_skills", "responsibilities", "tech_stack"]
CATEGORIES: List[str] = ["required_skills", "preferred_skills", "responsibilities", "tech_stack"]


class EligibilityItem(BaseModel):
    """An education or eligibility condition, copied from the posting. Never matched to the profile."""

    kind: Literal["gpa", "degree", "major", "work_authorization", "deadline", "program_dates", "other"]
    text: str


class PostingExtraction(BaseModel):
    """What the model pulls out of one posting. Also the structured-output schema."""

    required_skills: List[str]
    preferred_skills: List[str]
    responsibilities: List[str]
    tech_stack: List[str]
    eligibility: List[EligibilityItem]


class ProfileItem(BaseModel):
    """One citable piece of the user's profile, e.g. id="projects[0]"."""

    id: str
    text: str
    # Explicitly labeled terms (skill names, project technologies) used by the token matcher.
    terms: List[str] = []


class Requirement(BaseModel):
    category: Category
    text: str


class MatchResult(BaseModel):
    category: Category
    requirement: str
    status: Status
    evidence_id: Optional[str] = None
    evidence_text: Optional[str] = None
    evidence_quote: Optional[str] = None
    reason: str
    method: Literal["token", "model", "validation"]


class ModelJudgement(BaseModel):
    """One verdict from the batched model call; validated by code before use."""

    requirement_index: int
    status: Status
    evidence_id: Optional[str] = None
    evidence_quote: Optional[str] = None
    reason: str


class ModelJudgements(BaseModel):
    judgements: List[ModelJudgement]
