"""Shared text helpers (no Qt): the one slugify implementation.

Profiles, the sandbox, capture filenames and plan slugs each grew their own
variant with slightly different rules; they now delegate here so a name
produced in one place is recognisable in every other.
"""

from __future__ import annotations

import re

_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def slugify(text: str, fallback: str = "profile", limit: int = 48) -> str:
    cleaned = _SLUG_RE.sub("-", str(text or "").strip()).strip("-").lower()
    return (cleaned[: max(1, int(limit))] or fallback).lower()
