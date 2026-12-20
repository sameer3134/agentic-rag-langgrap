"""Workspace naming: display name -> isolated Chroma collection."""
from __future__ import annotations

import pytest

from workspace import InvalidUserName, collection_name_for, normalize_user_name, slugify, workspace_slug


@pytest.mark.parametrize(
    "name, collection",
    [
        ("Alice", "crag_alice"),
        ("  Alice B.  ", "crag_alice_b"),
        ("alice_b", "crag_alice_b"),  # documented: names that slug alike share a workspace
        ("O'Brien-Smith", "crag_o_brien_smith"),
        ("José", "crag_jos"),
        ("Bob 42", "crag_bob_42"),
    ],
)
def test_collection_name_for(name, collection):
    assert collection_name_for(name) == collection


def test_slug_is_bounded_and_never_ends_with_separator():
    slug = slugify("a" * 49 + " " + "b" * 40)
    assert len(slug) <= 50
    assert not slug.endswith("_") and not slug.startswith("_")
    assert len(collection_name_for("x" * 64)) <= 55  # inside Chroma's 63-char limit


@pytest.mark.parametrize("bad", [None, "", "   ", "!!!", "李雷", "___"])
def test_rejects_names_without_letters_or_digits(bad):
    with pytest.raises(InvalidUserName):
        collection_name_for(bad)


def test_rejects_overlong_names():
    with pytest.raises(InvalidUserName, match="at most 64"):
        normalize_user_name("a" * 65)
    assert normalize_user_name("a" * 64) == "a" * 64


def test_normalize_and_slug_helpers():
    assert normalize_user_name("  Alice ") == "Alice"
    assert workspace_slug("Alice B") == "alice_b"
