"""Semantic versioning + parent lineage helpers.

ModelMesh uses simplified MAJOR.MINOR.PATCH versions. Major bumps imply
schema-breaking changes, minor bumps imply behavior changes, patch bumps
are bug fixes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Literal, Optional

SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

BumpKind = Literal["major", "minor", "patch"]


@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, raw: str) -> "SemVer":
        m = SEMVER_RE.match(raw.strip())
        if not m:
            raise ValueError(f"Invalid semver: {raw!r}. Expected MAJOR.MINOR.PATCH")
        return cls(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    def bump(self, kind: BumpKind) -> "SemVer":
        if kind == "major":
            return SemVer(self.major + 1, 0, 0)
        if kind == "minor":
            return SemVer(self.major, self.minor + 1, 0)
        if kind == "patch":
            return SemVer(self.major, self.minor, self.patch + 1)
        raise ValueError(f"Unknown bump kind: {kind!r}")


def bump_version(current: str, kind: BumpKind = "patch") -> str:
    """Bump a semver string and return the new value as a string."""
    return str(SemVer.parse(current).bump(kind))


def latest(versions: Iterable[str]) -> Optional[str]:
    """Pick the highest semver version from an iterable. ``None`` if empty."""
    parsed: list[SemVer] = []
    for v in versions:
        try:
            parsed.append(SemVer.parse(v))
        except ValueError:
            continue
    if not parsed:
        return None
    parsed.sort(key=lambda s: (s.major, s.minor, s.patch))
    return str(parsed[-1])


class VersionManager:
    """Compute the next version given an existing list of versions."""

    def __init__(self, initial: str = "0.1.0") -> None:
        self.initial = initial

    def next_version(
        self,
        existing_versions: Iterable[str],
        kind: BumpKind = "patch",
    ) -> str:
        latest_v = latest(existing_versions)
        if latest_v is None:
            return self.initial
        return bump_version(latest_v, kind)
