"""Tests of the load forecast (pure calculation)."""

from __future__ import annotations

from custom_components.victron_vebus.peak_shaving.forecast import (
    SOURCE_NONE,
    SOURCE_PRESENT,
    SOURCE_STATISTICS,
    load_forecast,
)


def test_profile_from_statistics() -> None:
    """Enough past hours give an average per hour of the day."""
    samples = [(hour, 100.0 + hour) for hour in range(24)]
    samples += [(hour, 300.0 + hour) for hour in range(12)]
    samples.append((5, -10.0))  # a meter reset, ignored
    forecast = load_forecast(samples, present_power=999)
    assert forecast.source == SOURCE_STATISTICS
    assert forecast.power(3) == 203
    assert forecast.power(20) == 120
    assert forecast.default == sum(forecast.by_hour.values()) / 24


def test_missing_hour_uses_the_average() -> None:
    """An hour of the day without statistics gets the overall average."""
    samples = [(hour, 100.0) for hour in range(12)] * 2
    forecast = load_forecast(samples, None)
    assert forecast.source == SOURCE_STATISTICS
    assert forecast.power(18) == 100


def test_too_few_samples_use_the_present_power() -> None:
    """With little history the present power stands in for every hour."""
    forecast = load_forecast([(1, 50.0)] * 5, present_power=140)
    assert forecast.source == SOURCE_PRESENT
    assert forecast.power(1) == 140
    assert load_forecast([], present_power=-5).power(0) == 0


def test_nothing_known() -> None:
    """Without history and without a reading the forecast is 0 W."""
    forecast = load_forecast([], None)
    assert forecast.source == SOURCE_NONE
    assert forecast.power(12) == 0
