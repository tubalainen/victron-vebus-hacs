"""Tests of the solar forecast per slot (pure calculation)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.victron_vebus.peak_shaving.prices import SLOT, SLOT_HOURS
from custom_components.victron_vebus.peak_shaving.solar import (
    SOURCE_FORECAST,
    SOURCE_HISTORY,
    SOURCE_NONE,
    SolarForecast,
    hourly_profile,
    slot_powers,
    solar_forecast,
)

DAY = datetime(2026, 6, 20, tzinfo=UTC)


def _at(hour: int, minute: int = 0) -> datetime:
    return DAY + timedelta(hours=hour, minutes=minute)


def _energy(powers: dict[datetime, float]) -> float:
    """Return the Wh in a set of slot powers."""
    return sum(power * SLOT_HOURS for power in powers.values())


def test_hourly_periods_named_by_their_start() -> None:
    """An hour's energy is the same power in its four slots."""
    powers = slot_powers([(_at(10), 400.0), (_at(11), 800.0)], keyed_by_end=False)
    assert powers == {
        **{_at(10, minute): 400.0 for minute in (0, 15, 30, 45)},
        **{_at(11, minute): 800.0 for minute in (0, 15, 30, 45)},
    }


def test_periods_named_by_their_end() -> None:
    """Forecast.Solar: the value at a moment is the energy up to that moment."""
    periods = [(_at(3, 23), 0.0), (_at(4), 74.0), (_at(5), 300.0)]
    powers = slot_powers(periods, keyed_by_end=True)
    # 03:23-04:00 is 37 minutes at 120 W: 7 of them in the slot from 03:15.
    assert powers[_at(3, 15)] == pytest.approx(74 * 7 / 37 / SLOT_HOURS)
    assert powers[_at(3, 30)] == pytest.approx(120.0)
    assert powers[_at(3, 45)] == pytest.approx(120.0)
    assert powers[_at(4)] == pytest.approx(300.0)
    assert powers[_at(4, 45)] == pytest.approx(300.0)
    assert _at(5) not in powers
    assert _energy(powers) == pytest.approx(374.0)


def test_a_period_is_at_most_an_hour() -> None:
    """The first value after a night isn't spread over the night."""
    evening, morning = _at(20), _at(28)
    by_end = slot_powers([(evening, 50.0), (morning, 100.0)], keyed_by_end=True)
    assert by_end[morning - SLOT] == pytest.approx(100.0)
    assert morning - timedelta(hours=2) not in by_end
    by_start = slot_powers([(evening, 50.0), (morning, 100.0)], keyed_by_end=False)
    assert by_start[evening + 3 * SLOT] == pytest.approx(50.0)
    assert evening + timedelta(hours=1) not in by_start
    assert _energy(by_end) == pytest.approx(150.0)
    assert _energy(by_start) == pytest.approx(150.0)


def test_short_periods_named_by_their_start() -> None:
    """Half-hour values keep their own length."""
    powers = slot_powers(
        [(_at(10), 100.0), (_at(10, 30), 200.0), (_at(11), 0.0)], keyed_by_end=False
    )
    assert powers[_at(10)] == pytest.approx(200.0)
    assert powers[_at(10, 45)] == pytest.approx(400.0)
    assert powers[_at(11)] == 0.0


def test_values_that_are_not_energy() -> None:
    """Negative values count as nothing; a value that isn't a number is skipped."""
    powers = slot_powers(
        [(_at(10), -5.0), (_at(11), float("nan")), (_at(12), 100.0)],
        keyed_by_end=False,
    )
    assert powers[_at(10)] == 0.0
    assert _at(11) not in powers
    assert powers[_at(12)] == pytest.approx(100.0)
    # Two values at the same moment: the second has no length.
    assert slot_powers([(_at(10), 1.0), (_at(10), 2.0)], keyed_by_end=True) == {
        _at(9, minute): 1.0 for minute in (0, 15, 30, 45)
    }


def test_no_sources() -> None:
    """Without a forecast and a history the sun gives nothing."""
    forecast = solar_forecast(None)
    assert forecast.source == SOURCE_NONE
    assert forecast.power(_at(12), 12) == 0.0
    assert SolarForecast().covers(_at(12)) is False


def test_history_alone() -> None:
    """The charger's average per hour of the day, from enough past hours."""
    samples = [(hour, 100.0 * hour) for hour in range(24)] + [(12, 0.0), (13, -50.0)]
    forecast = solar_forecast([], samples=samples)
    assert forecast.source == SOURCE_HISTORY
    assert forecast.power(_at(12), 12) == pytest.approx(600.0)
    # Negative power counts as none.
    assert forecast.power(_at(13), 13) == pytest.approx(650.0)
    assert forecast.power(_at(3), 3) == pytest.approx(300.0)


def test_too_little_history() -> None:
    """Fewer than a day of past hours is no profile."""
    assert hourly_profile([(hour, 100.0) for hour in range(23)]) == {}
    assert solar_forecast(None, samples=[(12, 500.0)]).source == SOURCE_NONE


def test_forecast_first_then_history() -> None:
    """Inside the forecast a slot without a value has no sun; outside, history."""
    samples = [(hour, 50.0) for hour in range(24)]
    periods = [(_at(4), 0.0), (_at(5), 200.0), (_at(20), 100.0), (_at(21), 0.0)]
    forecast = solar_forecast(periods, keyed_by_end=True, samples=samples)
    assert forecast.source == SOURCE_FORECAST
    assert forecast.covered_from == _at(3)
    assert forecast.covered_until == _at(21)
    assert forecast.power(_at(4, 30), 4) == pytest.approx(200.0)
    # Covered, and nothing forecast: no sun, whatever the history says.
    assert forecast.power(_at(12), 12) == 0.0
    # After the forecast's last value: the history.
    assert forecast.power(_at(21), 21) == pytest.approx(50.0)
    assert forecast.power(_at(2, 45), 2) == pytest.approx(50.0)


def test_cover_of_a_forecast_named_by_start() -> None:
    """The last value covers the period that starts at it."""
    forecast = solar_forecast([(_at(10), 100.0), (_at(11), 200.0)])
    assert forecast.covered_from == _at(10)
    assert forecast.covered_until == _at(12)
    assert forecast.power(_at(11, 45), 11) == pytest.approx(200.0)
    assert forecast.power(_at(12), 12) == 0.0


def test_cover_ends_after_a_last_value_inside_a_slot() -> None:
    """A last moment that isn't on a slot boundary still covers its slot."""
    forecast = solar_forecast(
        [(_at(19), 100.0), (_at(19, 40), 20.0)], keyed_by_end=True
    )
    assert forecast.covered_until == _at(19, 45)
    assert forecast.power(_at(19, 30), 19) == pytest.approx(20 * 10 / 40 / SLOT_HOURS)
