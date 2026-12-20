"""Per-user workspaces: map a display name to an isolated Chroma collection.

Isolation is by namespace, not authentication: anyone who knows a name can use
that workspace. Put real authentication in front of this service before
exposing it to untrusted users.
"""
from __future__ import annotations

import re

from config import COLLECTION_PREFIX, MAX_SLUG_LENGTH, MAX_USER_NAME_LENGTH


class InvalidUserName(ValueError):
    """The supplied name cannot be turned into a workspace."""


def slugify(name: str) -> str:
    """Lowercase, collapse runs of non-alphanumerics to `_`, trim, bound the length."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return slug[:MAX_SLUG_LENGTH].strip("_")


def normalize_user_name(name: str | None) -> str:
    """Trim and validate a display name."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise InvalidUserName("A name is required.")
    if len(cleaned) > MAX_USER_NAME_LENGTH:
        raise InvalidUserName(f"Name must be at most {MAX_USER_NAME_LENGTH} characters.")
    if not slugify(cleaned):
        raise InvalidUserName("Name must contain at least one letter or digit (a-z, 0-9).")
    return cleaned


def workspace_slug(name: str | None) -> str:
    return slugify(normalize_user_name(name))


def collection_name_for(name: str | None) -> str:
    """Chroma collection for a user, e.g. 'Alice B.' -> 'crag_alice_b'."""
    return f"{COLLECTION_PREFIX}{workspace_slug(name)}"
