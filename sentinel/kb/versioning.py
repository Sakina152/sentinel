"""Effective-date versioning.

Rates change. A question asked today must be checked against today's rate
card, and an FD opened in May must be checked against May's card (that's what
the premature-withdrawal policy says). So every product file is a version
with an `effective_from` date, and lookups are always "as of" a date.
"""

from __future__ import annotations

import bisect
from datetime import date
from typing import Generic, Sequence, TypeVar

from sentinel.kb.models import Versioned

T = TypeVar("T", bound=Versioned)


class NoVersionInEffectError(LookupError):
    pass


class VersionHistory(Generic[T]):
    def __init__(self, versions: Sequence[T]) -> None:
        if not versions:
            raise ValueError("a version history needs at least one version")
        ordered = sorted(versions, key=lambda v: v.effective_from)
        dates = [v.effective_from for v in ordered]
        if len(set(dates)) != len(dates):
            raise ValueError(f"two versions share an effective date: {dates}")
        self._versions = ordered
        self._dates = dates

    @property
    def versions(self) -> list[T]:
        return list(self._versions)

    def latest(self) -> T:
        return self._versions[-1]

    def as_of(self, on: date) -> T:
        """The version in force on `on`: the latest one with effective_from <= on."""
        i = bisect.bisect_right(self._dates, on)  # O(log n)
        if i == 0:
            raise NoVersionInEffectError(
                f"no version in effect on {on}; earliest starts {self._dates[0]}")
        return self._versions[i - 1]
