"""Input health checks of the ESS controller (docs/ess-controller.md §7.2).

Every input gets one status per cycle: OK, STALE, FROZEN, IMPLAUSIBLE or
MISSING. Pure: no Home Assistant or VE.Bus imports. The wiring turns entity
states into ``Reading`` objects (value, ``last_reported``, ``last_changed``
on the same clock as ``now``) and the coordinator's ``EssInputs`` into a
``VeBusReading``.

Freshness uses ``last_reported``, not ``last_changed``: a sensor whose value
stays the same only updates ``last_reported`` (V10 is still to be verified
for the Victron BLE integration). ``unavailable`` comes late for passive
Bluetooth devices, so the STALE check, not MISSING, catches a lost device.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class Status(StrEnum):
    """Health of one input in one cycle."""

    OK = "ok"
    STALE = "stale"
    FROZEN = "frozen"
    IMPLAUSIBLE = "implausible"
    MISSING = "missing"


class Kind(StrEnum):
    """What an input measures; decides its plausible range."""

    SOC = "soc"
    VOLTAGE = "voltage"
    MULTI_POWER = "multi_power"
    HOUSE_POWER = "house_power"
    TEMPERATURE = "temperature"


# Plausible ranges (§7.2): a 24 V LiFePO4 battery, the Multi's power, the
# house's power.
RANGES: Mapping[Kind, tuple[float, float]] = {
    Kind.SOC: (0.0, 100.0),
    Kind.VOLTAGE: (20.0, 30.0),
    Kind.MULTI_POWER: (-5000.0, 5000.0),
    Kind.HOUSE_POWER: (-30000.0, 30000.0),
    Kind.TEMPERATURE: (-40.0, 85.0),
}


@dataclass(frozen=True, slots=True)
class Limits:
    """Thresholds of the checks (§5.6, §7.2)."""

    stale_timeout_s: float = 30.0
    frozen_timeout_s: float = 300.0
    # The battery current counts as "clearly non-zero" above this (FROZEN).
    frozen_current_a: float = 2.0
    soc_jump: float = 5.0
    soc_jump_window_s: float = 10.0
    voltage_difference: float = 0.5
    voltage_difference_s: float = 30.0
    # At rest (V9): below 0.02C of a 200 Ah battery for 5 minutes.
    rest_current_a: float = 4.0
    rest_time_s: float = 300.0
    rest_high_soc: float = 50.0
    rest_low_voltage: float = 24.8
    rest_low_soc: float = 20.0
    rest_high_voltage: float = 26.8
    vebus_max_age_s: float = 15.0
    vebus_min_link_quality: float = 80.0
    # The SoC counts as synchronised (full) at or above this.
    full_soc: float = 99.5


@dataclass(frozen=True, slots=True)
class Reading:
    """One input as read this cycle. ``value`` None: unavailable/unknown."""

    value: float | None
    last_reported: float | None = None
    last_changed: float | None = None


@dataclass(frozen=True, slots=True)
class VeBusReading:
    """The Multi's own values, over the link the controller writes through."""

    age: float
    voltage: float | None
    current: float | None
    link_quality: float | None


def check_reading(
    reading: Reading | None,
    kind: Kind,
    now: float,
    limits: Limits,
    battery_current: float | None = None,
) -> Status:
    """Run the checks every input gets: missing, stale, range, frozen.

    FROZEN needs the Multi's battery current: a value that hasn't changed
    for ``frozen_timeout_s`` while the current is clearly non-zero is an
    integration re-reporting an old value.
    """
    if reading is None or reading.value is None:
        return Status.MISSING
    if reading.last_reported is None or (
        now - reading.last_reported > limits.stale_timeout_s
    ):
        return Status.STALE
    low, high = RANGES[kind]
    if not low <= reading.value <= high:
        return Status.IMPLAUSIBLE
    if (
        battery_current is not None
        and abs(battery_current) > limits.frozen_current_a
        and reading.last_changed is not None
        and now - reading.last_changed > limits.frozen_timeout_s
    ):
        return Status.FROZEN
    return Status.OK


def check_vebus(vebus: VeBusReading, limits: Limits) -> Status:
    """VE.Bus data older than 15 s or link quality below 80 % is STALE."""
    if vebus.age > limits.vebus_max_age_s:
        return Status.STALE
    if (
        vebus.link_quality is not None
        and vebus.link_quality < limits.vebus_min_link_quality
    ):
        return Status.STALE
    return Status.OK


@dataclass(slots=True)
class Sustained:
    """True once a condition has held without a break for ``hold_s``."""

    hold_s: float
    _since: float | None = None

    def update(self, now: float, condition: bool) -> bool:
        """Feed this cycle's condition; return True if it has lasted."""
        if not condition:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return now - self._since >= self.hold_s


@dataclass(slots=True)
class SocJump:
    """IMPLAUSIBLE when the SoC moves more than 5 % between close readings."""

    _value: float | None = None
    _time: float | None = None

    def update(self, now: float, soc: float, limits: Limits) -> bool:
        """Return True if this reading jumped from the previous one."""
        jumped = (
            self._value is not None
            and self._time is not None
            and now - self._time <= limits.soc_jump_window_s
            and abs(soc - self._value) > limits.soc_jump
        )
        self._value, self._time = soc, now
        return jumped


@dataclass(slots=True)
class SocSync:
    """When the SoC last reached 100 % (synchronised; §7.2).

    Instant Readout doesn't carry "time since last full charge", so the
    controller tracks it. ``last_full`` is restored by the wiring; when it
    is unknown the tracker counts from its creation.
    """

    started: float
    last_full: float | None = None

    def update(self, now: float, soc: float | None, limits: Limits) -> None:
        """Record a full battery."""
        if soc is not None and soc >= limits.full_soc:
            self.last_full = now

    def days_since_full(self, now: float) -> float:
        """Return the days since the SoC was last at 100 %."""
        since = self.last_full if self.last_full is not None else self.started
        return max(0.0, now - since) / 86400


@dataclass(frozen=True, slots=True)
class ShuntResult:
    """Status of the SmartShunt's SoC and voltage this cycle."""

    soc: Status
    voltage: Status

    @property
    def ok(self) -> bool:
        """Return True if both can be used."""
        return self.soc is Status.OK and self.voltage is Status.OK


@dataclass(slots=True)
class ShuntHealth:
    """The SmartShunt checks, including the cross-checks against VE.Bus."""

    limits: Limits = field(default_factory=Limits)
    _jump: SocJump = field(default_factory=SocJump)
    _voltage_off: Sustained | None = None
    _rest: Sustained | None = None
    _last_soc_changed: float | None = None

    def update(
        self,
        now: float,
        soc: Reading | None,
        voltage: Reading | None,
        vebus: VeBusReading,
    ) -> ShuntResult:
        """Check the SmartShunt's SoC and voltage for this cycle."""
        limits = self.limits
        if self._voltage_off is None:
            self._voltage_off = Sustained(limits.voltage_difference_s)
        if self._rest is None:
            self._rest = Sustained(limits.rest_time_s)
        current = vebus.current
        soc_status = check_reading(soc, Kind.SOC, now, limits, current)
        voltage_status = check_reading(voltage, Kind.VOLTAGE, now, limits, current)

        # Only a new reading is compared with the previous one.
        if (
            soc_status is Status.OK
            and soc is not None
            and soc.value is not None
            and soc.last_changed != self._last_soc_changed
        ):
            self._last_soc_changed = soc.last_changed
            if self._jump.update(now, soc.value, limits):
                soc_status = Status.IMPLAUSIBLE

        if (
            voltage_status is Status.OK
            and voltage is not None
            and voltage.value is not None
            and vebus.voltage is not None
        ):
            off = abs(voltage.value - vebus.voltage) > limits.voltage_difference
            if self._voltage_off.update(now, off):
                voltage_status = Status.IMPLAUSIBLE
        else:
            self._voltage_off.update(now, False)

        at_rest = self._rest.update(
            now, current is not None and abs(current) < limits.rest_current_a
        )
        if (
            at_rest
            and soc_status is Status.OK
            and soc is not None
            and soc.value is not None
            and vebus.voltage is not None
            and (
                (
                    soc.value > limits.rest_high_soc
                    and vebus.voltage < limits.rest_low_voltage
                )
                or (
                    soc.value < limits.rest_low_soc
                    and vebus.voltage > limits.rest_high_voltage
                )
            )
        ):
            soc_status = Status.IMPLAUSIBLE
        return ShuntResult(soc_status, voltage_status)


@dataclass(frozen=True, slots=True)
class Report:
    """All statuses of one cycle, split by what the profile requires."""

    statuses: Mapping[str, Status]
    required: frozenset[str]

    @property
    def required_ok(self) -> bool:
        """Return True if every required input is OK."""
        return all(self.statuses.get(name) is Status.OK for name in self.required)

    @property
    def optional_ok(self) -> bool:
        """Return True if every optional input is OK."""
        return all(
            status is Status.OK
            for name, status in self.statuses.items()
            if name not in self.required
        )

    @property
    def reason(self) -> str | None:
        """Return the first bad input as ``<input>_<status>``, required first."""
        for name in sorted(self.statuses, key=lambda n: (n not in self.required, n)):
            status = self.statuses[name]
            if status is not Status.OK:
                return f"{name}_{status.value}"
        return None
