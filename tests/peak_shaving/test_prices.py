"""Tests of the price slots (pure calculation)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import itertools
from zoneinfo import ZoneInfo

import pytest

from custom_components.victron_vebus.peak_shaving import (
    SLOT,
    PriceFormula,
    PriceSlot,
    horizon,
    price_slots,
    slot_start,
)

STOCKHOLM = ZoneInfo("Europe/Stockholm")
PLAIN = PriceFormula()


def _records(
    first: datetime, values: list[float | None], minutes: int = 60
) -> list[dict[str, object]]:
    """Records as the nordpool sensor lists them: aware local datetimes."""
    step = timedelta(minutes=minutes)
    start = first.astimezone(UTC)
    return [
        {
            "start": (start + step * index).astimezone(first.tzinfo),
            "end": (start + step * (index + 1)).astimezone(first.tzinfo),
            "value": value,
        }
        for index, value in enumerate(values)
    ]


def test_hourly_price_fills_four_slots() -> None:
    """An hourly price becomes four 15-minute slots, in UTC."""
    first = datetime(2026, 12, 5, 0, 0, tzinfo=STOCKHOLM)
    slots = price_slots(_records(first, [0.5, 1.5]), PLAIN)
    assert len(slots) == 8
    assert slots[0] == PriceSlot(datetime(2026, 12, 4, 23, 0, tzinfo=UTC), 0.5)
    assert [slot.price for slot in slots] == [0.5] * 4 + [1.5] * 4
    assert all(
        after.start - before.start == SLOT
        for before, after in itertools.pairwise(slots)
    )


def test_quarter_hour_prices_map_one_to_one() -> None:
    """Prices per 15 minutes are kept as they are."""
    first = datetime(2026, 12, 5, 0, 0, tzinfo=STOCKHOLM)
    values = [float(index) for index in range(96)]
    slots = price_slots(_records(first, values, minutes=15), PLAIN)
    assert [slot.price for slot in slots] == values


def test_strings_and_bad_records() -> None:
    """ISO strings work; records without times or a price are left out."""
    records = [
        {
            "start": "2026-12-05T00:00:00+01:00",
            "end": "2026-12-05T01:00:00+01:00",
            "value": 1,
        },
        {"start": "2026-12-05T01:00:00", "end": "2026-12-05T02:00:00", "value": 2.0},
        {
            "start": "2026-12-05T02:00:00+01:00",
            "end": "2026-12-05T03:00:00+01:00",
            "value": None,
        },
        {"start": "nonsense", "end": "2026-12-05T04:00:00+01:00", "value": 4.0},
        {
            "start": "2026-12-05T05:00:00+01:00",
            "end": "2026-12-05T04:00:00+01:00",
            "value": 5.0,
        },
        {
            "start": "2026-12-05T06:00:00+01:00",
            "end": "2026-12-05T07:00:00+01:00",
            "value": float("inf"),
        },
        {
            "start": "2026-12-05T07:00:00+01:00",
            "end": "2026-12-05T08:00:00+01:00",
            "value": True,
        },
        "not a record",
    ]
    slots = price_slots(records, PLAIN)  # type: ignore[arg-type]
    assert len(slots) == 4
    assert {slot.price for slot in slots} == {1.0}
    assert price_slots(None, PLAIN) == []


def test_formula_and_unit() -> None:
    """The price is the spot price per kWh x multiplier + adder."""
    first = datetime(2026, 12, 5, 0, 0, tzinfo=STOCKHOLM)
    formula = PriceFormula(multiplier=1.25, adder=0.8, unit_factor=0.001)
    slots = price_slots(_records(first, [400.0]), formula)
    assert slots[0].price == pytest.approx(400 / 1000 * 1.25 + 0.8)
    assert PriceFormula().apply(0.42) == 0.42


def test_later_record_wins() -> None:
    """Where two records cover the same slot, the later one counts."""
    first = datetime(2026, 12, 5, 0, 0, tzinfo=STOCKHOLM)
    records = _records(first, [1.0]) + _records(first, [2.0], minutes=15)
    slots = price_slots(records, PLAIN)
    assert [slot.price for slot in slots] == [2.0, 1.0, 1.0, 1.0]


@pytest.mark.parametrize(
    ("day", "hours"),
    [((2026, 3, 29), 23), ((2026, 10, 25), 25), ((2026, 12, 5), 24)],
)
def test_daylight_saving_days(day: tuple[int, int, int], hours: int) -> None:
    """Days of 23 and 25 hours give that many hours of slots, without gaps."""
    first = datetime(*day, tzinfo=STOCKHOLM)
    slots = price_slots(_records(first, [1.0] * hours), PLAIN)
    assert len(slots) == hours * 4
    assert slots[-1].start - slots[0].start == SLOT * (hours * 4 - 1)
    assert slots[0].start == first.astimezone(UTC)
    next_day = (first + timedelta(days=1)).replace(hour=0)
    assert slots[-1].start + SLOT == next_day.astimezone(UTC)


def test_slot_start() -> None:
    """A moment belongs to the quarter of an hour it falls in."""
    moment = datetime(2026, 12, 5, 13, 44, 59, 5, tzinfo=STOCKHOLM)
    assert slot_start(moment) == datetime(2026, 12, 5, 12, 30, tzinfo=UTC)


def test_horizon() -> None:
    """The horizon starts at the present slot and ends at the first gap."""
    first = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    slots = price_slots(_records(first, [1.0, 2.0]), PLAIN)
    later = price_slots(_records(first + timedelta(hours=3), [3.0]), PLAIN)
    now = first + timedelta(minutes=50)
    result = horizon([*later, *slots], now)
    assert result[0].start == first + timedelta(minutes=45)
    assert len(result) == 5
    assert result[-1].price == 2.0
    # No price for the present slot: nothing to plan.
    assert horizon(slots, first + timedelta(hours=2)) == []
    assert horizon(slots, first - timedelta(minutes=1)) == []
    assert horizon([], now) == []
