"""The solar charger's expected power per slot.

Pure calculation without Home Assistant imports. Two sources, in this order:

- a forecast: energy per period from a solar forecast integration, turned
  into the average power of each 15-minute slot;
- the history: the charger's average power per hour of the day.

The history is what the charger delivered, not what the sun offered: a
charger that holds back because the battery is full shows less. It
therefore errs towards too little sun, which makes the plan buy a little
more than needed, never less.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math

from .forecast import MIN_SAMPLES
from .prices import SLOT, SLOT_HOURS, slot_start

SOURCE_FORECAST = "forecast"
SOURCE_HISTORY = "history"
SOURCE_NONE = "none"

# A forecast period is at most this long. The first value after a night would
# otherwise be spread over the whole night.
_MAX_PERIOD = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class SolarForecast:
    """Expected power of the solar charger in W.

    ``by_slot`` holds the forecast per slot start (UTC) between
    ``covered_from`` and ``covered_until``; a slot in that range without a
    value is a slot without sun. Outside it the profile ``by_hour`` (hour of
    the day, local time) is used, and without that 0 W.
    """

    by_slot: Mapping[datetime, float] = field(default_factory=dict)
    covered_from: datetime | None = None
    covered_until: datetime | None = None
    by_hour: Mapping[int, float] = field(default_factory=dict)

    @property
    def source(self) -> str:
        """Return where the values come from first."""
        if self.covered_from is not None:
            return SOURCE_FORECAST
        return SOURCE_HISTORY if self.by_hour else SOURCE_NONE

    def covers(self, start: datetime) -> bool:
        """Return True when the forecast says something about a slot."""
        return (
            self.covered_from is not None
            and self.covered_until is not None
            and self.covered_from <= start < self.covered_until
        )

    def power(self, start: datetime, hour: int) -> float:
        """Return the expected power in the slot at ``start``.

        ``hour`` is the slot's hour of the day in local time.
        """
        if self.covers(start):
            return self.by_slot.get(start, 0.0)
        return self.by_hour.get(hour, 0.0)


def slot_powers(
    periods: Iterable[tuple[datetime, float]], *, keyed_by_end: bool
) -> dict[datetime, float]:
    """Return the average W per 15-minute slot from (moment, Wh) periods.

    Each value is the energy of one period. ``keyed_by_end`` says whether the
    moment is the end of its period (the period started at the moment before
    it) or its start (it ends at the next moment). A period is never longer
    than an hour. Negative values count as nothing.
    """
    ordered = sorted(
        (moment, max(energy, 0.0))
        for moment, energy in periods
        if math.isfinite(energy)
    )
    energy_by_slot: dict[datetime, float] = {}
    for index, (moment, energy) in enumerate(ordered):
        if keyed_by_end:
            end = moment
            begin = end - _MAX_PERIOD
            if index > 0:
                begin = max(begin, ordered[index - 1][0])
        else:
            begin = moment
            end = begin + _MAX_PERIOD
            if index + 1 < len(ordered):
                end = min(end, ordered[index + 1][0])
        length = end - begin
        if length <= timedelta(0):
            continue
        slot = slot_start(begin)
        while slot < end:
            overlap = min(end, slot + SLOT) - max(begin, slot)
            if overlap > timedelta(0):
                energy_by_slot[slot] = energy_by_slot.get(slot, 0.0) + energy * (
                    overlap / length
                )
            slot += SLOT
    return {slot: energy / SLOT_HOURS for slot, energy in energy_by_slot.items()}


def hourly_profile(samples: Iterable[tuple[int, float]]) -> dict[int, float]:
    """Return the average W per hour of the day from (hour, average W) samples.

    Each sample is one past hour. Too few of them give no profile.
    """
    by_hour: dict[int, list[float]] = {}
    count = 0
    for hour, power in samples:
        by_hour.setdefault(hour, []).append(max(power, 0.0))
        count += 1
    if count < MIN_SAMPLES:
        return {}
    return {hour: sum(values) / len(values) for hour, values in by_hour.items()}


def solar_forecast(
    periods: Iterable[tuple[datetime, float]] | None,
    *,
    keyed_by_end: bool = False,
    samples: Iterable[tuple[int, float]] = (),
) -> SolarForecast:
    """Return the forecast from a solar forecast's periods and the history."""
    by_hour = hourly_profile(samples)
    known = list(periods or ())
    moments = sorted(moment for moment, _ in known)
    if not moments:
        return SolarForecast(by_hour=by_hour)
    by_slot = slot_powers(known, keyed_by_end=keyed_by_end)
    first, last = moments[0], moments[-1]
    if keyed_by_end:
        covered_from = slot_start(first - _MAX_PERIOD)
        covered_until = slot_start(last)
        if covered_until < last:
            covered_until += SLOT
    else:
        covered_from = slot_start(first)
        covered_until = slot_start(last + _MAX_PERIOD)
    return SolarForecast(
        by_slot=by_slot,
        covered_from=covered_from,
        covered_until=covered_until,
        by_hour=by_hour,
    )


__all__ = [
    "SOURCE_FORECAST",
    "SOURCE_HISTORY",
    "SOURCE_NONE",
    "SolarForecast",
    "hourly_profile",
    "slot_powers",
    "solar_forecast",
]
