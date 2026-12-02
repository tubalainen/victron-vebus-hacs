"""Profile B: soaking up the house's export (docs/ess-controller.md §6.3).

Pure: no Home Assistant or VE.Bus imports. Slow on purpose: the export
signal is averaged over ``surplus_filter_s`` and the result moves by at most
``surplus_step_w`` per cycle up and three times that down, so Ferroamp (ACE
and its battery) always reacts first and the Multi only takes what is left.

Feedback: when the Multi takes ``surplus_w`` more from the grid, the house
exports that much less, and Ferroamp's house load (if it includes the
Multi) grows by as much. The draft's pseudocode used the measured export,
which would make the Multi take only part of the surplus or switch on and
off around the threshold. Here the Multi's own share is added back: the
filter averages the gross export (measured export + the surplus applied
when it was measured) and the PV check compares with the house load minus
that share.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

# Decreases are this many times faster than increases (§6.3).
DOWN_FACTOR = 3.0


@dataclass(frozen=True, slots=True)
class SurplusConfig:
    """Profile B options (§5.6)."""

    surplus_threshold_w: float = 200.0
    surplus_filter_s: float = 60.0
    surplus_step_w: float = 100.0
    max_charge_w: float = 1000.0
    ferroamp_idle_w: float = 100.0
    # +1 if the house grid power is positive on import (as expected), -1 if
    # it is positive on export (the checkbox in Reconfigure step 3).
    grid_power_sign: float = 1.0


@dataclass(frozen=True, slots=True)
class SurplusInputs:
    """One cycle of profile B inputs.

    ``inputs_ok``: the Ferroamp inputs are healthy (§7.2); when False the
    surplus ramps down to 0 (F7). ``ferroamp_battery_power`` is positive
    while Ferroamp's battery charges.
    """

    house_grid_power: float | None
    ferroamp_pv_power: float | None
    ferroamp_battery_power: float | None
    house_load_power: float | None
    soc: float | None
    ac_out_power: float
    charge_blocked: bool = False
    inputs_ok: bool = True


@dataclass(slots=True)
class MovingAverage:
    """Mean of the samples of the last ``window_s`` seconds."""

    window_s: float
    _samples: deque[tuple[float, float]] = field(default_factory=deque)

    def add(self, now: float, value: float) -> None:
        """Add a sample."""
        self._samples.append((now, value))
        self._trim(now)

    def value(self, now: float) -> float | None:
        """Return the mean, None without samples in the window."""
        self._trim(now)
        if not self._samples:
            return None
        return sum(v for _, v in self._samples) / len(self._samples)

    def span(self, now: float) -> float:
        """Return how many seconds the samples in the window cover."""
        self._trim(now)
        if not self._samples:
            return 0.0
        return now - self._samples[0][0]

    def clear(self) -> None:
        """Forget every sample."""
        self._samples.clear()

    def _trim(self, now: float) -> None:
        while self._samples and now - self._samples[0][0] > self.window_s:
            self._samples.popleft()


@dataclass(slots=True)
class Surplus:
    """The part of the house's export the Multi takes, ``surplus_w`` ≥ 0."""

    cfg: SurplusConfig = field(default_factory=SurplusConfig)
    surplus_w: float = 0.0
    _export: MovingAverage | None = None

    def reset(self) -> None:
        """Start from 0 W."""
        self.surplus_w = 0.0
        if self._export is not None:
            self._export.clear()

    def update(self, now: float, inp: SurplusInputs) -> float:
        """Advance one cycle and return the surplus to add to the setpoint."""
        cfg = self.cfg
        if self._export is None:
            self._export = MovingAverage(cfg.surplus_filter_s)
        if inp.inputs_ok and inp.house_grid_power is not None:
            measured_export = -cfg.grid_power_sign * inp.house_grid_power
            self._export.add(now, measured_export + self.surplus_w)
        elif not inp.inputs_ok:
            # Old samples would be taken for current ones on recovery.
            self._export.clear()
        target = self._target(now, inp)
        step = cfg.surplus_step_w
        delta = max(-DOWN_FACTOR * step, min(target - self.surplus_w, step))
        self.surplus_w = max(0.0, self.surplus_w + delta)
        return self.surplus_w

    def _target(self, now: float, inp: SurplusInputs) -> float:
        cfg = self.cfg
        assert self._export is not None
        average = self._export.value(now)
        if (
            not inp.inputs_ok
            or inp.charge_blocked
            or average is None
            # A full window first, so a passing cloud doesn't move the Multi.
            or self._export.span(now) < cfg.surplus_filter_s / 2
            or inp.soc is None
            or inp.soc >= 100
            or inp.ferroamp_battery_power is None
            or inp.ferroamp_pv_power is None
            or inp.house_load_power is None
        ):
            return 0.0
        export = max(0.0, average)
        own_load = inp.house_load_power - self.surplus_w
        if not (
            export > cfg.surplus_threshold_w
            # Ferroamp's battery charging or idle: never buy its energy (V5).
            and inp.ferroamp_battery_power >= -cfg.ferroamp_idle_w
            # The export comes from PV.
            and inp.ferroamp_pv_power > own_load
        ):
            return 0.0
        return max(
            0.0,
            min(
                export - cfg.surplus_threshold_w / 2,
                max(inp.ac_out_power, 0.0) + cfg.max_charge_w,
            ),
        )
