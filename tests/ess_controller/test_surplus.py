"""Profile B: soaking up the house's surplus (docs/ess-controller.md §6.3)."""

from __future__ import annotations

from custom_components.victron_vebus.ess_controller.surplus import (
    MovingAverage,
    Surplus,
    SurplusConfig,
    SurplusInputs,
)


def _inputs(grid: float | None = -1500, **changes: object) -> SurplusInputs:
    values: dict[str, object] = {
        "house_grid_power": grid,
        "ferroamp_pv_power": 5000.0,
        "ferroamp_battery_power": 500.0,
        "house_load_power": 2000.0,
        "soc": 60.0,
        "ac_out_power": 400.0,
    }
    values.update(changes)
    return SurplusInputs(**values)  # type: ignore[arg-type]


def _house(
    surplus: Surplus, start: float, end: float, gross: float, **kw: object
) -> list[float]:
    """Run a house exporting ``gross`` W before the Multi takes its share."""
    seen = []
    t = start
    while t <= end:
        grid = -(gross - surplus.surplus_w)
        seen.append(surplus.update(t, _inputs(grid, **kw)))
        t += 5
    return seen


def test_moving_average() -> None:
    """Mean over the window; old samples drop out."""
    average = MovingAverage(60)
    assert average.value(0) is None
    average.add(0, 100)
    average.add(30, 200)
    assert average.value(30) == 150
    assert average.span(30) == 30
    assert average.value(61) == 200
    average.clear()
    assert average.span(61) == 0


def test_ramps_up_slowly_and_settles_without_oscillating() -> None:
    """Waits for a filled window, +100 W per cycle, settles at export - 100."""
    surplus = Surplus()
    seen = _house(surplus, 0, 25, 1500)
    assert set(seen) == {0}  # half a window first
    seen = _house(surplus, 30, 400, 1500)
    steps = [b - a for a, b in zip([0.0, *seen], seen, strict=False)]
    assert max(steps) <= 100
    # The Multi's own share is added back: it takes 1400 W and stays there.
    assert seen[-1] == 1400
    assert seen[-10:] == [1400] * 10


def test_capped_by_load_and_max_charge() -> None:
    """Never more than AC out + max_charge_w."""
    surplus = Surplus()
    seen = _house(surplus, 0, 600, 5000)
    assert seen[-1] == 400 + 1000


def test_below_the_threshold_nothing_happens() -> None:
    """An export below surplus_threshold_w doesn't move the Multi."""
    surplus = Surplus()
    assert set(_house(surplus, 0, 600, 190)) == {0}


def test_falls_three_times_faster_never_below_zero() -> None:
    """Export 2 kW → 0 in one step: down 300 W per cycle to 0 (F8)."""
    surplus = Surplus()
    _house(surplus, 0, 600, 2000)
    assert surplus.surplus_w == 1400
    seen = _house(surplus, 605, 900, 0)
    steps = [b - a for a, b in zip([1400.0, *seen], seen, strict=False)]
    assert min(steps) >= -300
    assert seen[-1] == 0
    assert min(seen) >= 0


def test_conditions() -> None:
    """Ferroamp's battery discharging, PV below load, full or blocked: 0 W."""
    for changes in (
        {"ferroamp_battery_power": -200.0},
        {"ferroamp_pv_power": 1000.0},
        {"soc": 100.0},
        {"soc": None},
        {"charge_blocked": True},
        {"ferroamp_pv_power": None},
    ):
        surplus = Surplus()
        assert set(_house(surplus, 0, 600, 1500, **changes)) == {0}, changes
    # Ferroamp's battery idle within ferroamp_idle_w still counts.
    surplus = Surplus()
    assert _house(surplus, 0, 600, 1500, ferroamp_battery_power=-50.0)[-1] == 1400


def test_house_load_includes_the_multi() -> None:
    """PV just above the house's own load keeps working as the Multi draws."""
    surplus = Surplus()
    seen = []
    for t in range(0, 600, 5):
        load = 3000 + surplus.surplus_w  # Ferroamp sees the Multi as load
        grid = -(1500 - surplus.surplus_w)
        seen.append(
            surplus.update(
                t, _inputs(grid, ferroamp_pv_power=3500.0, house_load_power=load)
            )
        )
    assert seen[-1] == 1400


def test_inputs_lost_ramp_down() -> None:
    """Ferroamp data lost: down to 0 (F7), and a fresh window afterwards."""
    surplus = Surplus()
    _house(surplus, 0, 600, 1500)
    seen = _house(surplus, 605, 700, 1500, inputs_ok=False)
    assert seen[-1] == 0
    assert set(_house(surplus, 705, 730, 1500)) == {0}


def test_grid_power_sign() -> None:
    """A grid power that is positive on export can be flipped."""
    surplus = Surplus(SurplusConfig(grid_power_sign=-1))
    seen = []
    for t in range(0, 600, 5):
        seen.append(surplus.update(t, _inputs(1500 - surplus.surplus_w)))
    assert seen[-1] == 1400
    surplus.reset()
    assert surplus.surplus_w == 0
