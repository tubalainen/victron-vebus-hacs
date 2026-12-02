"""Control logic and fail-safe levels of the ESS controller.

docs/ess-controller.md §6 (control algorithm) and §7.3 (fail-safe levels).
Pure: no Home Assistant or VE.Bus imports. The wiring feeds one ``Inputs``
and one ``Signals`` per cycle into ``Controller.step`` and writes the
setpoint of the returned ``Output``.

The rule that holds at every level (§2, S1): a setpoint is never below
``grid_target_w``, so the Multi always stays a load. 0 W is never produced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Profile(StrEnum):
    """What kind of installation this is (§5.2)."""

    SINGLE_PHASE_LOAD = "a"
    HOUSE_SURPLUS = "b"
    BACKUP_ONLY = "c"
    VOLTAGE_ONLY = "d"


class Mode(StrEnum):
    """What the user asked for (select.ess_controller_mode)."""

    OFF = "off"
    OPTIMIZED = "optimized"
    KEEP_CHARGED = "keep_charged"


class SocState(StrEnum):
    """The SoC state machine of ``optimized`` mode (§6.2)."""

    NORMAL = "normal"
    HOLD = "hold"
    RECHARGE = "recharge"


class Level(StrEnum):
    """Fail-safe level (§7.3), from normal to the Multi left to itself."""

    NORMAL = "normal"
    DEGRADED = "degraded"
    SAFE_HOLD = "safe_hold"
    HANDBACK = "handback"
    RELEASE = "release"


class State(StrEnum):
    """What sensor.ess_controller_state shows (§5.5, §7.9)."""

    OFF = "off"
    NORMAL = "normal"
    ABSORBING_SURPLUS = "absorbing_surplus"
    HOLD = "hold"
    RECHARGE = "recharge"
    ISLAND = "island"
    DEGRADED = "degraded"
    SAFE_HOLD = "safe_hold"
    HANDBACK = "handback"


class HandbackCause(StrEnum):
    """Why the controller stopped trusting its own logic (§7.3 HANDBACK)."""

    EXCEPTION = "exception"
    WATCHDOG = "watchdog"
    READBACK_MISMATCH = "readback_mismatch"
    WRITE_FAILURES = "write_failures"
    ALARM = "alarm"
    DEVICE_RESET = "device_reset"
    VEBUS_STALE = "vebus_stale"
    LINK_RESTORED = "link_restored"
    BASELINE_CHANGED = "baseline_changed"


class ReleaseCause(StrEnum):
    """Why control is handed to the Multi (§7.3 RELEASE)."""

    STOPPING = "stopping"
    UNLOADING = "unloading"
    USER_OFF = "user_off"
    LINK_LOST = "link_lost"


@dataclass(frozen=True, slots=True)
class Config:
    """Runtime options (§5.6) and the profile."""

    profile: Profile = Profile.SINGLE_PHASE_LOAD
    grid_target_w: float = 30.0
    min_soc: float = 20.0
    soc_hysteresis: float = 5.0
    slow_charge_w: float = 300.0
    max_setpoint_w: float = 2400.0
    update_interval_s: float = 5.0
    degraded_timeout_s: float = 600.0
    v_hold: float = 25.6
    v_resume: float = 26.4
    auto_resume: bool = True
    max_hold_trim_w: float = 150.0
    min_dwell_s: float = 300.0
    voltage_filter_s: float = 60.0
    # §7.4: the discharge cap needs the usable energy and the assistant's
    # fallback time measured by the self-test; None disables the cap.
    battery_capacity_wh: float = 5120.0
    assistant_fallback_s: float | None = None
    # §7.2: SoC not synchronised (no full charge) for this long raises
    # min_soc by soc_drift_raise.
    soc_drift_days: float = 14.0
    soc_drift_raise: float = 10.0
    # hold_trim (§6.2, V3): W added per second per W of discharge, and W
    # removed per second while the battery charges.
    hold_trim_gain: float = 0.05
    hold_trim_decay_w_per_s: float = 0.5
    # Battery power within this band counts as neither charging nor
    # discharging for hold_trim (measurement noise).
    hold_trim_deadband_w: float = 10.0
    # Fail-safe timers (§7.3).
    degraded_exit_cycles: int = 3
    safe_hold_exit_s: float = 60.0
    handback_auto_resume_s: float = 300.0

    def __post_init__(self) -> None:
        """Refuse a configuration that would break the rules of §2."""
        if self.grid_target_w < 0:
            raise ValueError("grid_target_w must not be negative (§2)")
        if self.max_setpoint_w < self.grid_target_w:
            raise ValueError("max_setpoint_w must be at least grid_target_w")
        if not 0 <= self.min_soc <= 100:
            raise ValueError("min_soc must be within 0..100 %")
        if self.soc_hysteresis <= 0:
            raise ValueError("soc_hysteresis must be positive")
        if self.v_hold >= self.v_resume:
            raise ValueError("v_hold must be below v_resume")
        if self.update_interval_s <= 0:
            raise ValueError("update_interval_s must be positive")
        if self.assistant_fallback_s is not None and self.assistant_fallback_s <= 0:
            raise ValueError("assistant_fallback_s must be positive")


def clamp(value: float, low: float, high: float) -> float:
    """Return ``value`` limited to ``low``..``high``."""
    return max(low, min(value, high))


def next_soc_state(
    state: SocState, soc: float, min_soc: float, hysteresis: float
) -> SocState:
    """Advance the SoC state machine of §6.2.

    NORMAL → HOLD at ``min_soc``; → RECHARGE at ``min_soc - hysteresis``.
    RECHARGE → HOLD once back at ``min_soc``; HOLD → NORMAL at
    ``min_soc + hysteresis``.
    """
    if state is SocState.RECHARGE:
        if soc >= min_soc:
            return SocState.HOLD
        return SocState.RECHARGE
    if soc <= min_soc - hysteresis:
        return SocState.RECHARGE
    if state is SocState.HOLD:
        if soc >= min_soc + hysteresis:
            return SocState.NORMAL
        return SocState.HOLD
    if soc <= min_soc:
        return SocState.HOLD
    return SocState.NORMAL


@dataclass(slots=True)
class HoldTrim:
    """Slow integrator that makes HOLD really stop the discharge (V3).

    Grows while the battery (VE.Bus battery power, RAM 14) discharges,
    decays slowly while it charges, bounded to 0..max_hold_trim_w.
    """

    value: float = 0.0

    def update(self, battery_power: float | None, dt: float, cfg: Config) -> float:
        """Integrate one cycle and return the trim."""
        if battery_power is not None and dt > 0:
            if battery_power < -cfg.hold_trim_deadband_w:
                self.value += cfg.hold_trim_gain * -battery_power * dt
            elif battery_power > cfg.hold_trim_deadband_w:
                self.value -= cfg.hold_trim_decay_w_per_s * dt
        self.value = clamp(self.value, 0.0, cfg.max_hold_trim_w)
        return self.value


@dataclass(slots=True)
class VoltageGate:
    """Voltage-based discharge permission: profile D and SAFE_HOLD (V8).

    Uses the Multi's own VE.Bus battery voltage, filtered over
    ``voltage_filter_s``. Below ``v_hold`` discharging stops at once (fail
    towards the grid); it is allowed again above ``v_resume`` only after
    ``min_dwell_s`` in hold, so moving the load to the grid, which raises
    the voltage, can't make it oscillate. Starts in hold.
    """

    filtered: float | None = None
    discharging: bool = False
    since: float | None = None
    _last: float | None = None

    def reset(self) -> None:
        """Start again in hold."""
        self.filtered = None
        self.discharging = False
        self.since = None
        self._last = None

    def update(self, now: float, voltage: float | None, cfg: Config) -> bool:
        """Return True if the battery may be discharged."""
        if self.since is None:
            self.since = now
        if voltage is None:
            # Without the voltage nothing can be judged: hold.
            if self.discharging:
                self.discharging = False
                self.since = now
            return False
        if self.filtered is None or self._last is None:
            self.filtered = voltage
        else:
            dt = max(0.0, now - self._last)
            alpha = dt / (cfg.voltage_filter_s + dt) if dt > 0 else 0.0
            self.filtered += alpha * (voltage - self.filtered)
        self._last = now
        if self.discharging and self.filtered < cfg.v_hold:
            self.discharging = False
            self.since = now
        elif (
            not self.discharging
            and self.filtered > cfg.v_resume
            and now - self.since >= cfg.min_dwell_s
        ):
            self.discharging = True
            self.since = now
        return self.discharging


@dataclass(frozen=True, slots=True)
class Signals:
    """What decides the fail-safe level this cycle (from health and wiring).

    ``required_ok``: every input the profile requires is OK (SmartShunt SoC
    and voltage; always True for profile D). ``optional_ok``: every optional
    input is OK (PV, Ferroamp, temperature, SoC synchronised). ``vebus_ok``:
    the VE.Bus data is fresh and the link quality good. ``link_up``: the MK3
    connection is open. ``reason``: the first bad input, for the
    failsafe_reason sensor.
    """

    required_ok: bool = True
    optional_ok: bool = True
    vebus_ok: bool = True
    link_up: bool = True
    handback: frozenset[HandbackCause] = frozenset()
    release: ReleaseCause | None = None
    reason: str | None = None


@dataclass(slots=True)
class FailSafe:
    """The fail-safe levels of §7.3 and their exits."""

    level: Level = Level.NORMAL
    reason: str | None = None
    causes: frozenset[HandbackCause] = frozenset()
    _degraded_since: float | None = None
    _escalated: bool = False
    _ok_cycles: int = 0
    _required_ok_since: float | None = None
    _cause_last_seen: float | None = None
    _link_lost: bool = False
    _resume_requested: bool = False

    def reset(self) -> None:
        """Start again at NORMAL (the user turned the controller on)."""
        self.level = Level.NORMAL
        self.reason = None
        self.causes = frozenset()
        self._degraded_since = None
        self._escalated = False
        self._ok_cycles = 0
        self._required_ok_since = None
        self._cause_last_seen = None
        self._link_lost = False
        self._resume_requested = False

    def request_resume(self) -> None:
        """Ask to leave HANDBACK, or SAFE_HOLD / DEGRADED without auto_resume.

        Takes effect at the next update if the cause is gone by then.
        """
        self._resume_requested = True

    def update(self, now: float, signals: Signals, cfg: Config) -> Level:
        """Return the level for this cycle."""
        resume, self._resume_requested = self._resume_requested, False
        if self.level is Level.RELEASE and not self._link_lost:
            # Left only by an explicit action: reset() (S5).
            return self.level
        if signals.release is not None:
            self._enter(Level.RELEASE, signals.release.value)
            return self.level
        if not signals.link_up:
            self._link_lost = True
            self._enter(Level.RELEASE, ReleaseCause.LINK_LOST.value)
            return self.level

        causes = set(signals.handback)
        if self._link_lost:
            # Back after a lost link: hold, never resume normal control
            # without an explicit action (K3, C3).
            self._link_lost = False
            causes.add(HandbackCause.LINK_RESTORED)
        if not signals.vebus_ok:
            causes.add(HandbackCause.VEBUS_STALE)
        if causes:
            self.causes = self.causes | causes
            self._cause_last_seen = now
            self._enter(Level.HANDBACK, sorted(causes)[0])
            return self.level
        if self.level is Level.HANDBACK:
            seen = self._cause_last_seen
            gone_for = 0.0 if seen is None else now - seen
            if not (
                resume or (cfg.auto_resume and gone_for >= cfg.handback_auto_resume_s)
            ):
                return self.level
            self.causes = frozenset()
            self._required_ok_since = None
            self._ok_cycles = 0

        # Required inputs → SAFE_HOLD.
        if signals.required_ok:
            if self._required_ok_since is None:
                self._required_ok_since = now
        else:
            self._required_ok_since = None
        if signals.optional_ok:
            self._ok_cycles += 1
        else:
            self._ok_cycles = 0
            if self._degraded_since is None:
                self._degraded_since = now

        if not signals.required_ok:
            self._enter(Level.SAFE_HOLD, signals.reason)
            return self.level
        if (
            not signals.optional_ok
            and self._degraded_since is not None
            and now - self._degraded_since > cfg.degraded_timeout_s
        ):
            self._escalated = True
            self._enter(Level.SAFE_HOLD, signals.reason)
            return self.level

        if self.level is Level.SAFE_HOLD:
            required_back = (
                self._required_ok_since is not None
                and now - self._required_ok_since >= cfg.safe_hold_exit_s
            )
            optional_back = (
                not self._escalated or self._ok_cycles >= cfg.degraded_exit_cycles
            )
            if not (required_back and optional_back and (cfg.auto_resume or resume)):
                return self.level
            self._escalated = False

        if not signals.optional_ok:
            self._enter(Level.DEGRADED, signals.reason)
            return self.level
        if self.level is Level.DEGRADED and not (
            self._ok_cycles >= cfg.degraded_exit_cycles and (cfg.auto_resume or resume)
        ):
            return self.level
        self._degraded_since = None
        self._enter(Level.NORMAL, None)
        return self.level

    def _enter(self, level: Level, reason: str | None) -> None:
        self.level = level
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Inputs:
    """The values of one cycle, already health-checked.

    ``soc`` is None when the SoC can't be used (not OK, or profile D).
    ``surplus_w`` comes from ``surplus.Surplus`` (0 outside profile B).
    ``charge_blocked``: grid charging must stop (cold battery, a stale
    temperature sensor or a voltage spike, §7.10).
    """

    ac_out_power: float
    battery_power: float | None = None
    battery_voltage: float | None = None
    ac_input_connected: bool | None = True
    soc: float | None = None
    surplus_w: float = 0.0
    charge_blocked: bool = False
    days_since_full: float | None = None


@dataclass(frozen=True, slots=True)
class Output:
    """The result of one cycle.

    ``setpoint``: write this (positive = import), None to write nothing.
    ``release``: write the release setpoint once and stop refreshing.
    ``limited``: the hold setpoint was cut by max_setpoint_w, so the battery
    still supplies part of the load (V4: raise a repair issue).
    """

    state: State
    level: Level
    setpoint: float | None
    release: bool = False
    reason: str | None = None
    soc_state: SocState = SocState.NORMAL
    hold_trim: float = 0.0
    min_soc: float = 0.0
    limited: bool = False


@dataclass(slots=True)
class Controller:
    """One ESS controller: call ``step`` every ``update_interval_s``."""

    cfg: Config
    mode: Mode = Mode.OFF
    soc_state: SocState = SocState.NORMAL
    trim: HoldTrim = field(default_factory=HoldTrim)
    gate: VoltageGate = field(default_factory=VoltageGate)
    failsafe: FailSafe = field(default_factory=FailSafe)
    _last: float | None = None
    _prev_level: Level | None = None

    def start(self, mode: Mode = Mode.OPTIMIZED) -> None:
        """Turn the controller on: an explicit user action (S5)."""
        self.mode = mode
        self.soc_state = SocState.NORMAL
        self.trim = HoldTrim()
        self.gate.reset()
        self.failsafe.reset()
        self._last = None
        self._prev_level = None

    def stop(self) -> None:
        """Turn the controller off; the wiring writes the release setpoint."""
        self.mode = Mode.OFF

    def resume(self) -> None:
        """Leave HANDBACK once its cause is gone (the resume button, §5.5)."""
        self.failsafe.request_resume()

    def effective_min_soc(self, days_since_full: float | None) -> float:
        """Return min_soc, raised while the SoC isn't synchronised (§7.2)."""
        if days_since_full is not None and days_since_full > self.cfg.soc_drift_days:
            return min(100.0, self.cfg.min_soc + self.cfg.soc_drift_raise)
        return self.cfg.min_soc

    def step(self, now: float, inp: Inputs, signals: Signals) -> Output:
        """Run one cycle and return what to write."""
        cfg = self.cfg
        if self.mode is Mode.OFF:
            self._last = now
            return Output(State.OFF, Level.RELEASE, None)
        dt = 0.0 if self._last is None else max(0.0, now - self._last)
        self._last = now
        trim = self.trim.update(inp.battery_power, dt, cfg)
        level = self.failsafe.update(now, signals, cfg)
        if level is Level.SAFE_HOLD and self._prev_level is not Level.SAFE_HOLD:
            # Entering SAFE_HOLD starts in hold, with the full dwell time.
            self.gate.reset()
        self._prev_level = level
        reason = self.failsafe.reason
        min_soc = self.effective_min_soc(inp.days_since_full)

        def out(
            state: State,
            setpoint: float | None,
            *,
            release: bool = False,
            limited: bool = False,
        ) -> Output:
            return Output(
                state,
                level,
                setpoint,
                release=release,
                reason=reason,
                soc_state=self.soc_state,
                hold_trim=trim,
                min_soc=min_soc,
                limited=limited,
            )

        if level is Level.RELEASE:
            return out(State.OFF, None, release=True)
        if inp.ac_input_connected is False:
            # Grid outage: the setpoint has no effect (G1).
            return out(State.ISLAND, None)

        load = max(inp.ac_out_power, 0.0)
        hold = load + cfg.grid_target_w + trim

        if level is Level.HANDBACK:
            setpoint, limited = self._final(hold, hold)
            return out(State.HANDBACK, setpoint, limited=limited)

        if self.mode is Mode.KEEP_CHARGED or cfg.profile is Profile.BACKUP_ONLY:
            # Never discharges with the grid present (§6.2); the charger's
            # own float handles a full battery when the SoC is unknown.
            full = inp.soc is not None and inp.soc >= 100
            setpoint = hold if full else load + cfg.slow_charge_w
            state = State.HOLD if full else State.RECHARGE
            if level is Level.SAFE_HOLD:
                state = State.SAFE_HOLD
        elif level is Level.SAFE_HOLD or cfg.profile is Profile.VOLTAGE_ONLY:
            allowed = self.gate.update(now, inp.battery_voltage, cfg)
            setpoint = cfg.grid_target_w if allowed else hold
            state = (
                State.SAFE_HOLD
                if level is Level.SAFE_HOLD
                else (State.NORMAL if allowed else State.HOLD)
            )
        elif inp.soc is None:
            # Can't happen with healthy required inputs; hold to be safe.
            setpoint, state = hold, State.HOLD
        else:
            self.soc_state = next_soc_state(
                self.soc_state, inp.soc, min_soc, cfg.soc_hysteresis
            )
            if self.soc_state is SocState.RECHARGE:
                setpoint, state = load + cfg.slow_charge_w, State.RECHARGE
            elif self.soc_state is SocState.HOLD:
                setpoint, state = hold, State.HOLD
            else:
                surplus = max(inp.surplus_w, 0.0)
                setpoint = cfg.grid_target_w + surplus
                state = State.ABSORBING_SURPLUS if surplus > 0 else State.NORMAL
            setpoint = self._discharge_cap(setpoint, load, inp.soc, min_soc)

        if inp.charge_blocked:
            # No grid charging, the battery not discharged either (§7.10).
            setpoint = min(setpoint, hold)
        if level is Level.DEGRADED and state in (
            State.NORMAL,
            State.ABSORBING_SURPLUS,
        ):
            state = State.DEGRADED
        setpoint, limited = self._final(setpoint, hold)
        return out(state, setpoint, limited=limited)

    def _discharge_cap(
        self, setpoint: float, load: float, soc: float, min_soc: float
    ) -> float:
        """Bound the damage of a hang near min_soc (§7.4).

        The battery energy above min_soc must cover the discharge power for
        twice the assistant's fallback time.
        """
        cfg = self.cfg
        if cfg.assistant_fallback_s is None:
            return setpoint
        energy_wh = max(0.0, soc - min_soc) / 100 * cfg.battery_capacity_wh
        max_discharge = energy_wh * 3600 / (2 * cfg.assistant_fallback_s)
        return max(setpoint, load - max_discharge)

    def _final(self, setpoint: float, hold: float) -> tuple[float, bool]:
        """Clamp to grid_target_w..max_setpoint_w (§2) and flag a cut hold."""
        cfg = self.cfg
        limited = hold > cfg.max_setpoint_w and setpoint >= cfg.max_setpoint_w
        return clamp(setpoint, cfg.grid_target_w, cfg.max_setpoint_w), limited
