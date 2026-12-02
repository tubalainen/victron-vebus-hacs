"""The control logic of the ESS controller (docs/ess-controller.md §6)."""

from __future__ import annotations

import random

import pytest

from custom_components.victron_vebus.ess_controller.logic import (
    Config,
    Controller,
    HandbackCause,
    HoldTrim,
    Inputs,
    Level,
    Mode,
    Profile,
    ReleaseCause,
    Signals,
    SocState,
    State,
    next_soc_state,
)

OK = Signals()


def _controller(**options: object) -> Controller:
    controller = Controller(Config(**options))  # type: ignore[arg-type]
    controller.start()
    return controller


def test_soc_sweep_with_hysteresis() -> None:
    """Down through min_soc and back up: the transitions of §6.2."""
    state = SocState.NORMAL
    seen = []
    for soc in (50, 25, 21, 20, 19, 16, 15, 14, 17, 19, 20, 22, 24, 25, 30):
        state = next_soc_state(state, soc, 20, 5)
        seen.append((soc, state))
    assert seen == [
        (50, SocState.NORMAL),
        (25, SocState.NORMAL),
        (21, SocState.NORMAL),
        (20, SocState.HOLD),
        (19, SocState.HOLD),
        (16, SocState.HOLD),
        (15, SocState.RECHARGE),
        (14, SocState.RECHARGE),
        (17, SocState.RECHARGE),
        (19, SocState.RECHARGE),
        (20, SocState.HOLD),
        (22, SocState.HOLD),
        (24, SocState.HOLD),
        (25, SocState.NORMAL),
        (30, SocState.NORMAL),
    ]


def test_profile_a_setpoints() -> None:
    """NORMAL: grid target; HOLD: load + target; RECHARGE: load + slow charge."""
    controller = _controller()
    out = controller.step(0, Inputs(ac_out_power=400, soc=60), OK)
    assert (out.state, out.level, out.setpoint) == (State.NORMAL, Level.NORMAL, 30)
    out = controller.step(5, Inputs(ac_out_power=400, soc=20), OK)
    assert (out.state, out.setpoint) == (State.HOLD, 430)
    out = controller.step(10, Inputs(ac_out_power=400, soc=15), OK)
    assert (out.state, out.setpoint) == (State.RECHARGE, 700)


def test_surplus_raises_the_setpoint() -> None:
    """Profile B's surplus is added in NORMAL only."""
    controller = _controller(profile=Profile.HOUSE_SURPLUS)
    out = controller.step(0, Inputs(ac_out_power=400, soc=60, surplus_w=500), OK)
    assert (out.state, out.setpoint) == (State.ABSORBING_SURPLUS, 530)
    out = controller.step(5, Inputs(ac_out_power=400, soc=20, surplus_w=500), OK)
    assert (out.state, out.setpoint) == (State.HOLD, 430)


def test_clamps_and_limited_hold() -> None:
    """Never above max_setpoint_w; a cut hold setpoint is flagged (V4)."""
    controller = _controller()
    out = controller.step(0, Inputs(ac_out_power=3000, soc=10), OK)
    assert out.setpoint == 2400
    assert out.limited is True
    out = controller.step(5, Inputs(ac_out_power=-50, soc=60), OK)
    assert out.setpoint == 30
    assert out.limited is False


def test_charge_block_stops_grid_charging() -> None:
    """Cold battery: RECHARGE and surplus are cut to the hold setpoint."""
    controller = _controller()
    out = controller.step(0, Inputs(ac_out_power=400, soc=10, charge_blocked=True), OK)
    assert (out.state, out.setpoint) == (State.RECHARGE, 430)
    out = controller.step(
        5, Inputs(ac_out_power=400, soc=60, surplus_w=800, charge_blocked=True), OK
    )
    assert out.setpoint == 430


def test_island_and_off_write_nothing() -> None:
    """During a grid outage and when off, no setpoint is written."""
    controller = _controller()
    out = controller.step(
        0, Inputs(ac_out_power=400, soc=60, ac_input_connected=False), OK
    )
    assert (out.state, out.setpoint) == (State.ISLAND, None)
    controller.stop()
    out = controller.step(5, Inputs(ac_out_power=400, soc=60), OK)
    assert (out.state, out.setpoint, out.release) == (State.OFF, None, False)


def test_keep_charged() -> None:
    """keep_charged charges from the grid until full, then holds."""
    controller = _controller()
    controller.start(Mode.KEEP_CHARGED)
    out = controller.step(0, Inputs(ac_out_power=400, soc=80), OK)
    assert (out.state, out.setpoint) == (State.RECHARGE, 700)
    out = controller.step(5, Inputs(ac_out_power=400, soc=100), OK)
    assert (out.state, out.setpoint) == (State.HOLD, 430)
    # Profile C without a SoC keeps charging; the charger floats when full.
    controller = _controller(profile=Profile.BACKUP_ONLY)
    out = controller.step(0, Inputs(ac_out_power=400), OK)
    assert out.setpoint == 700


def test_hold_trim() -> None:
    """Grows while discharging, decays while charging, stays in 0..max."""
    cfg = Config()
    trim = HoldTrim()
    assert trim.update(-100, 10, cfg) == pytest.approx(50)
    assert trim.update(-5, 10, cfg) == pytest.approx(50)  # deadband
    assert trim.update(200, 20, cfg) == pytest.approx(40)
    assert trim.update(-1000, 60, cfg) == 150
    assert trim.update(None, 10, cfg) == 150
    assert trim.update(100, 1000, cfg) == 0


def test_hold_trim_in_the_setpoint() -> None:
    """HOLD adds the trim while the battery still discharges."""
    controller = _controller()
    controller.step(0, Inputs(ac_out_power=400, soc=20, battery_power=-40), OK)
    out = controller.step(5, Inputs(ac_out_power=400, soc=20, battery_power=-40), OK)
    assert out.hold_trim == pytest.approx(10)
    assert out.setpoint == pytest.approx(440)


def test_profile_d_voltage_gate() -> None:
    """Discharge only above v_resume after the dwell; hold below v_hold at once."""
    controller = _controller(profile=Profile.VOLTAGE_ONLY, voltage_filter_s=1)
    load = 400
    out = controller.step(0, Inputs(ac_out_power=load, battery_voltage=26.8), OK)
    assert (out.state, out.setpoint) == (State.HOLD, 430)
    out = controller.step(299, Inputs(ac_out_power=load, battery_voltage=26.8), OK)
    assert out.setpoint == 430
    out = controller.step(301, Inputs(ac_out_power=load, battery_voltage=26.8), OK)
    assert (out.state, out.setpoint) == (State.NORMAL, 30)
    # A single short dip is filtered; a lasting one holds at once.
    controller.cfg = Config(profile=Profile.VOLTAGE_ONLY, voltage_filter_s=60)
    out = controller.step(305, Inputs(ac_out_power=load, battery_voltage=25.0), OK)
    assert out.setpoint == 30
    for t in range(310, 600, 5):
        out = controller.step(t, Inputs(ac_out_power=load, battery_voltage=25.0), OK)
    assert out.setpoint == 430
    # Unknown voltage: hold.
    controller = _controller(profile=Profile.VOLTAGE_ONLY)
    out = controller.step(0, Inputs(ac_out_power=load), OK)
    assert out.setpoint == 430


def test_discharge_cap_near_min_soc() -> None:
    """§7.4: energy above min_soc covers the discharge for 2x the fallback."""
    controller = _controller(assistant_fallback_s=600)
    out = controller.step(0, Inputs(ac_out_power=1000, soc=21), OK)
    # 51.2 Wh * 3600 / (2 * 600 s) = 153.6 W of discharge at most.
    assert out.setpoint == pytest.approx(1000 - 153.6)
    out = controller.step(5, Inputs(ac_out_power=1000, soc=90), OK)
    assert out.setpoint == 30


def test_soc_drift_raises_min_soc() -> None:
    """No full charge for more than 14 days: min_soc + 10 (§7.2, F6)."""
    controller = _controller()
    out = controller.step(0, Inputs(ac_out_power=400, soc=28, days_since_full=15), OK)
    assert (out.min_soc, out.state) == (30, State.HOLD)
    out = controller.step(5, Inputs(ac_out_power=400, soc=28, days_since_full=1), OK)
    assert out.min_soc == 20


@pytest.mark.parametrize(
    "options",
    [
        {"grid_target_w": -1},
        {"max_setpoint_w": 10},
        {"min_soc": 101},
        {"soc_hysteresis": 0},
        {"v_hold": 27, "v_resume": 26},
        {"update_interval_s": 0},
        {"assistant_fallback_s": 0},
    ],
)
def test_invalid_config(options: dict[str, float]) -> None:
    """A configuration that breaks the rules is refused."""
    with pytest.raises(ValueError, match="must"):
        Config(**options)  # type: ignore[arg-type]


def test_never_below_grid_target() -> None:
    """Property test (§7.7): no setpoint below grid_target_w, ever, never 0 W."""
    rng = random.Random(1234)
    for profile in Profile:
        for mode in (Mode.OPTIMIZED, Mode.KEEP_CHARGED):
            cfg = Config(profile=profile, assistant_fallback_s=rng.choice([None, 60]))
            controller = Controller(cfg)
            controller.start(mode)
            now = 0.0
            for _ in range(2000):
                now += rng.choice([0.0, 1.0, 5.0, 60.0, 700.0])
                inputs = Inputs(
                    ac_out_power=rng.uniform(-500, 6000),
                    battery_power=rng.choice([None, rng.uniform(-3000, 3000)]),
                    battery_voltage=rng.choice([None, rng.uniform(20, 30)]),
                    ac_input_connected=rng.choice([True, True, True, False, None]),
                    soc=rng.choice([None, rng.uniform(-10, 110)]),
                    surplus_w=rng.uniform(-500, 3000),
                    charge_blocked=rng.random() < 0.2,
                    days_since_full=rng.choice([None, rng.uniform(0, 30)]),
                )
                signals = Signals(
                    required_ok=rng.random() < 0.8,
                    optional_ok=rng.random() < 0.8,
                    vebus_ok=rng.random() < 0.95,
                    link_up=rng.random() < 0.97,
                    handback=frozenset(
                        {HandbackCause.EXCEPTION} if rng.random() < 0.05 else ()
                    ),
                    release=ReleaseCause.USER_OFF if rng.random() < 0.01 else None,
                )
                if rng.random() < 0.02:
                    controller.resume()
                out = controller.step(now, inputs, signals)
                if out.setpoint is not None:
                    assert cfg.grid_target_w <= out.setpoint <= cfg.max_setpoint_w
                    assert out.setpoint != 0
                if out.level is Level.RELEASE and rng.random() < 0.1:
                    controller.start(mode)
