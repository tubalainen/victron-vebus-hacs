"""Input health checks (docs/ess-controller.md §7.2, §7.7)."""

from __future__ import annotations

from custom_components.victron_vebus.ess_controller.health import (
    Kind,
    Limits,
    Reading,
    Report,
    ShuntHealth,
    SocSync,
    Status,
    VeBusReading,
    check_reading,
    check_vebus,
)

LIMITS = Limits()
VEBUS = VeBusReading(age=1, voltage=26.4, current=-20, link_quality=100)


def test_missing_stale_range() -> None:
    """Unavailable is MISSING; no last_reported for 30 s is STALE."""
    assert check_reading(None, Kind.SOC, 100, LIMITS) is Status.MISSING
    assert check_reading(Reading(None, 100), Kind.SOC, 100, LIMITS) is Status.MISSING
    assert check_reading(Reading(50, 70), Kind.SOC, 100, LIMITS) is Status.OK
    assert check_reading(Reading(50, 69), Kind.SOC, 100, LIMITS) is Status.STALE
    assert check_reading(Reading(50), Kind.SOC, 100, LIMITS) is Status.STALE
    assert check_reading(Reading(101, 100), Kind.SOC, 100, LIMITS) is Status.IMPLAUSIBLE
    assert (
        check_reading(Reading(31, 100), Kind.VOLTAGE, 100, LIMITS) is Status.IMPLAUSIBLE
    )
    assert check_reading(Reading(-6000, 100), Kind.MULTI_POWER, 100, LIMITS) is (
        Status.IMPLAUSIBLE
    )
    assert check_reading(Reading(-6000, 100), Kind.HOUSE_POWER, 100, LIMITS) is (
        Status.OK
    )


def test_frozen_only_with_battery_current() -> None:
    """Re-reported but unchanged for 5 min while 20 A flow: FROZEN (F3)."""
    reading = Reading(55, last_reported=1000, last_changed=600)
    assert check_reading(reading, Kind.SOC, 1000, LIMITS, -20) is Status.FROZEN
    assert check_reading(reading, Kind.SOC, 1000, LIMITS, 0.5) is Status.OK
    assert check_reading(reading, Kind.SOC, 1000, LIMITS, None) is Status.OK
    fresh = Reading(55, last_reported=1000, last_changed=800)
    assert check_reading(fresh, Kind.SOC, 1000, LIMITS, -20) is Status.OK


def test_vebus() -> None:
    """Older than 15 s or link quality below 80 %: STALE."""
    assert check_vebus(VEBUS, LIMITS) is Status.OK
    assert check_vebus(VeBusReading(16, 26, 0, 100), LIMITS) is Status.STALE
    assert check_vebus(VeBusReading(1, 26, 0, 79), LIMITS) is Status.STALE
    assert check_vebus(VeBusReading(1, 26, 0, None), LIMITS) is Status.OK


def test_soc_jump() -> None:
    """A jump of more than 5 % between readings 5 s apart is IMPLAUSIBLE."""
    shunt = ShuntHealth()
    assert shunt.update(0, Reading(60, 0, 0), Reading(26.4, 0, 0), VEBUS).ok
    result = shunt.update(5, Reading(5, 5, 5), Reading(26.4, 5, 5), VEBUS)
    assert result.soc is Status.IMPLAUSIBLE
    # The same reading again isn't compared once more.
    result = shunt.update(10, Reading(5, 10, 5), Reading(26.4, 10, 10), VEBUS)
    assert result.soc is Status.OK
    # A slow change over a long gap isn't a jump.
    result = shunt.update(100, Reading(12, 100, 100), Reading(26.4, 100, 100), VEBUS)
    assert result.soc is Status.OK


def test_voltage_cross_check() -> None:
    """SmartShunt 0.8 V off the Multi for 30 s: voltage IMPLAUSIBLE (F5)."""
    shunt = ShuntHealth()
    for t in range(0, 30, 5):
        result = shunt.update(t, Reading(60, t, t), Reading(25.6, t, t), VEBUS)
        assert result.voltage is Status.OK, t
    result = shunt.update(30, Reading(60, 30, 30), Reading(25.6, 30, 30), VEBUS)
    assert result.voltage is Status.IMPLAUSIBLE
    result = shunt.update(35, Reading(60, 35, 35), Reading(26.3, 35, 35), VEBUS)
    assert result.voltage is Status.OK


def test_soc_voltage_cross_check_only_at_rest() -> None:
    """SoC 80 % at 24.5 V: IMPLAUSIBLE only after 5 min at rest (V9)."""
    shunt = ShuntHealth()
    low = VeBusReading(age=1, voltage=24.5, current=-20, link_quality=100)
    for t in range(0, 600, 5):
        result = shunt.update(t, Reading(80, t, t), Reading(24.5, t, t), low)
    assert result.soc is Status.OK  # discharging at 20 A: no verdict
    rest = VeBusReading(age=1, voltage=24.5, current=1, link_quality=100)
    for t in range(600, 900, 5):
        result = shunt.update(t, Reading(80, t, t), Reading(24.5, t, t), rest)
        assert result.soc is Status.OK, t
    result = shunt.update(900, Reading(80, 900, 900), Reading(24.5, 900, 900), rest)
    assert result.soc is Status.IMPLAUSIBLE
    high = VeBusReading(age=1, voltage=27.0, current=1, link_quality=100)
    shunt = ShuntHealth()
    for t in range(0, 305, 5):
        result = shunt.update(t, Reading(10, t, t), Reading(27.0, t, t), high)
    assert result.soc is Status.IMPLAUSIBLE


def test_soc_sync() -> None:
    """Days since the SoC was last at 100 %."""
    sync = SocSync(started=0)
    assert sync.days_since_full(86400 * 3) == 3
    sync.update(86400 * 3, 100, LIMITS)
    assert sync.days_since_full(86400 * 4) == 1
    sync.update(86400 * 5, 98, LIMITS)
    assert sync.days_since_full(86400 * 5) == 2


def test_report() -> None:
    """Required and optional inputs, and the reason shown."""
    report = Report(
        {
            "soc": Status.OK,
            "voltage": Status.OK,
            "pv_power": Status.STALE,
        },
        frozenset({"soc", "voltage"}),
    )
    assert report.required_ok is True
    assert report.optional_ok is False
    assert report.reason == "pv_power_stale"
    report = Report(
        {"soc": Status.MISSING, "pv_power": Status.STALE},
        frozenset({"soc", "voltage"}),
    )
    assert report.required_ok is False
    assert report.reason == "soc_missing"
    assert Report({}, frozenset()).reason is None
