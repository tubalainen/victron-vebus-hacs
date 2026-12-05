"""Prices from a Nord Pool sensor as 15-minute slots.

Pure calculation without Home Assistant imports. The sensor of the
custom-components/nordpool integration lists its prices in the attributes
``raw_today`` and ``raw_tomorrow`` as records with ``start``, ``end`` and
``value``. They are turned into slots of 15 minutes (an hourly price fills
four slots) in UTC, so days of 23 and 25 hours need no special handling.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import math
from typing import Any

SLOT = timedelta(minutes=15)
SLOT_HOURS = SLOT / timedelta(hours=1)
# A record longer than this is not a price interval.
_MAX_INTERVAL = timedelta(days=1)
# Factor from the sensor's price unit to a price per kWh.
UNIT_FACTORS: dict[str, float] = {"kWh": 1.0, "MWh": 0.001, "Wh": 1000.0}


@dataclass(frozen=True, slots=True)
class PriceFormula:
    """What a kWh costs: ``spot x multiplier + adder``.

    ``unit_factor`` first converts the sensor's price to a price per kWh. The
    multiplier carries the VAT and the adder the costs per kWh that come on
    top (energy tax, grid fee, the supplier's surcharge), when the sensor
    doesn't include them.
    """

    multiplier: float = 1.0
    adder: float = 0.0
    unit_factor: float = 1.0

    def apply(self, spot: float) -> float:
        """Return the cost of a kWh at a spot price."""
        return spot * self.unit_factor * self.multiplier + self.adder


@dataclass(frozen=True, slots=True)
class PriceSlot:
    """The price per kWh of the 15 minutes from ``start`` (UTC)."""

    start: datetime
    price: float


def slot_start(moment: datetime) -> datetime:
    """Return the start of the 15-minute slot that contains a moment, in UTC."""
    moment = moment.astimezone(UTC)
    return moment.replace(
        minute=moment.minute - moment.minute % 15, second=0, microsecond=0
    )


def _moment(value: Any) -> datetime | None:
    """Return a time of a record as an aware datetime, or None."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        return None
    return value.astimezone(UTC)


def _number(value: Any) -> float | None:
    """Return a price of a record as a finite number, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def price_slots(
    records: Iterable[Mapping[str, Any]] | None, formula: PriceFormula
) -> list[PriceSlot]:
    """Return the records' prices as 15-minute slots, in order of time.

    Records without usable times or without a price are left out; where two
    records cover the same slot the later one counts.
    """
    prices: dict[datetime, float] = {}
    for record in records or ():
        if not isinstance(record, Mapping):
            continue
        start = _moment(record.get("start"))
        end = _moment(record.get("end"))
        value = _number(record.get("value"))
        if start is None or end is None or value is None:
            continue
        if not timedelta(0) < end - start <= _MAX_INTERVAL:
            continue
        price = formula.apply(value)
        slot = slot_start(start)
        while slot < end:
            prices[slot] = price
            slot += SLOT
    return [PriceSlot(start, prices[start]) for start in sorted(prices)]


def horizon(slots: Iterable[PriceSlot], now: datetime) -> list[PriceSlot]:
    """Return the slots from the one that contains ``now`` until the first gap.

    Empty when there is no price for the present slot.
    """
    current = slot_start(now)
    result: list[PriceSlot] = []
    for slot in sorted(slots, key=lambda item: item.start):
        if slot.start < current:
            continue
        if slot.start != current:
            break
        result.append(slot)
        current += SLOT
    return result
