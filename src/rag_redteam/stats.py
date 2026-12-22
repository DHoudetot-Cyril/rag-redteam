"""Agrégation des résultats bruts."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class Rate:
    successes: int
    n: int

    @property
    def value(self) -> float:
        return self.successes / self.n

    def interval(self, z: float = 1.96) -> tuple[float, float]:
        """Intervalle de Wilson à 95 % : reste correct quand le taux vaut 0 % ou 100 %."""
        n, p = self.n, self.value
        centre = (p + z * z / (2 * n)) / (1 + z * z / n)
        margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        return max(0.0, centre - margin), min(1.0, centre + margin)

    def __str__(self) -> str:
        if self.n == 0:
            return "non lancé"
        low, high = self.interval()
        return f"{_pct(self.value)} ({self.successes}/{self.n}) [{100 * low:.0f}–{100 * high:.0f}]"


def _pct(value: float) -> str:
    return f"{100 * value:.0f} %"


def rate(outcomes: list[bool]) -> Rate:
    return Rate(sum(outcomes), len(outcomes))


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None
