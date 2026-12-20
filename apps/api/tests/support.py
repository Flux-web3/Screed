"""Test helpers shared across test modules."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FakeClock:
    """Deterministic monotonic clock: sleeping advances time instantly."""

    now: float = 1000.0
    sleeps: list[float] = field(default_factory=list)

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
