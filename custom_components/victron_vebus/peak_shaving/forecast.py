"""The loads' expected power per hour of the day.

Pure calculation without Home Assistant imports.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

# Fewer hourly values than this are too little to call a profile.
MIN_SAMPLES = 24

SOURCE_STATISTICS = "statistics"
SOURCE_PRESENT = "present_power"
SOURCE_NONE = "none"


@dataclass(frozen=True, slots=True)
class LoadForecast:
    """Average power in W per hour of the day (local time)."""

    source: str = SOURCE_NONE
    default: float = 0.0
    by_hour: dict[int, float] = field(default_factory=dict)

    def power(self, hour: int) -> float:
        """Return the expected power during an hour of the day."""
        return self.by_hour.get(hour, self.default)


def load_forecast(
    samples: Iterable[tuple[int, float]], present_power: float | None
) -> LoadForecast:
    """Return the forecast from (hour of the day, average W) samples.

    Each sample is one past hour. With too few of them the present power is
    used for every hour, and without that 0 W.
    """
    by_hour: dict[int, list[float]] = {}
    count = 0
    for hour, power in samples:
        if power < 0:
            continue
        by_hour.setdefault(hour, []).append(power)
        count += 1
    if count >= MIN_SAMPLES:
        averages = {hour: sum(values) / len(values) for hour, values in by_hour.items()}
        return LoadForecast(
            source=SOURCE_STATISTICS,
            default=sum(averages.values()) / len(averages),
            by_hour=averages,
        )
    if present_power is not None:
        return LoadForecast(source=SOURCE_PRESENT, default=max(present_power, 0.0))
    return LoadForecast()
