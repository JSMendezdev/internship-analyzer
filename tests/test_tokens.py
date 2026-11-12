import pytest

from analyzer.models import ProfileItem
from analyzer.tokens import canonical, find_token_match, terms_match


@pytest.mark.parametrize(
    "a,b",
    [
        ("Java", "JavaScript"),
        ("C", "C++"),
        ("C", "C#"),
        ("SQL", "NoSQL"),
        ("SQL", "SQL Server"),
        ("React", "React Native"),
        ("Go", "Google"),
    ],
)
def test_no_partial_or_substring_matches(a, b):
    assert not terms_match(a, b)
    assert not terms_match(b, a)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Python", "python"),
        ("  Node.js ", "node.js"),
        ("JS", "JavaScript"),
        ("Golang", "Go"),
        ("Postgres", "PostgreSQL"),
        ("Amazon Web Services", "AWS"),
        ("C++", "cpp"),
        ("Machine-Learning", "ML"),
    ],
)
def test_normalization_and_aliases(a, b):
    assert terms_match(a, b)


def test_special_characters_kept_in_tokens():
    assert canonical("C++") == ("c++",)
    assert canonical("C#") == ("c#",)
    assert canonical(".NET") == (".net",)


def test_empty_never_matches():
    assert not terms_match("", "")
    assert not terms_match("!!", "??")


def test_find_token_match_uses_labeled_terms_only():
    profile = [
        ProfileItem(id="skills[0]", text="JavaScript", terms=["JavaScript"]),
        ProfileItem(id="experience[0]", text="Intern: wrote Java services", terms=[]),
    ]
    assert find_token_match("Java", profile) is None
    assert find_token_match("JS", profile).id == "skills[0]"
