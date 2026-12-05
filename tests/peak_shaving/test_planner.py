"""Tests of the price planner (pure calculation)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import itertools

import pytest

from custom_components.victron_vebus.peak_shaving import (
    Action,
    Plan,
    PlanConfig,
    SlotInput,
    make_plan,
)

START = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
CAPACITY = 5.12
CONFIG = PlanConfig(capacity_kwh=CAPACITY, min_soc=5, battery_cost=0.25)


def _slots(
    prices: list[float], load_w: float = 100, solar_w: float = 0, hours: float = 0.25
) -> list[SlotInput]:
    return [
        SlotInput(START + timedelta(minutes=15 * index), hours, price, load_w, solar_w)
        for index, price in enumerate(prices)
    ]


def _hourly(prices: list[float]) -> list[float]:
    return [price for price in prices for _ in range(4)]


def _winter_day() -> list[float]:
    """Cheap night, a morning and an evening peak; 36 hours."""

    def price(hour: int) -> float:
        hour %= 24
        if hour < 6:
            return 0.3
        if 17 <= hour < 21:
            return 2.5
        if 7 <= hour < 9:
            return 2.0
        return 1.0

    return _hourly([price(hour) for hour in range(36)])


def _discharged(plan: Plan) -> float:
    return sum(slot.discharge_kwh for slot in plan.slots)


def _charged(plan: Plan) -> float:
    return sum(slot.charge_kwh for slot in plan.slots)


def test_flat_price_no_cycling() -> None:
    """A flat price never pays for a cycle: the battery is left alone."""
    plan = make_plan(_slots([1.0] * 96), 60, CONFIG)
    assert _discharged(plan) == 0
    assert _charged(plan) == 0
    assert plan.saving == pytest.approx(0)
    assert plan.slots[-1].soc == pytest.approx(60)


def test_cheap_then_dear_charges_then_discharges() -> None:
    """A cheap block followed by a dear one: charge, then carry the loads."""
    prices = _hourly([0.3] * 6 + [2.5] * 12)
    plan = make_plan(_slots(prices), 5, CONFIG)
    cheap, dear = plan.slots[:24], plan.slots[24:]
    assert any(slot.action is Action.CHARGE for slot in cheap)
    assert all(slot.discharge_kwh == 0 for slot in cheap)
    assert all(slot.action is Action.SELF_CONSUME for slot in dear)
    assert all(slot.charge_kwh == 0 for slot in dear)
    # The loads above the 50 W buffer come from the battery in the dear block.
    assert all(slot.grid_kwh == pytest.approx(0.0125) for slot in dear)
    assert plan.saving > 0
    # What the dear block needs is charged, and at most one slot more.
    needed = 12 * 0.05 / CONFIG.one_way_efficiency
    stored = _charged(plan) * CONFIG.one_way_efficiency
    assert needed <= stored <= needed + 0.125 * CONFIG.one_way_efficiency


def test_spread_below_break_even_does_nothing() -> None:
    """A spread smaller than the losses and the wear is not worth a cycle."""
    prices = _hourly([0.8] * 6 + [1.0] * 12)
    plan = make_plan(_slots(prices), 50, CONFIG)
    # Break-even: 0.95 x 0.8 / 0.75 + 0.25 / sqrt(0.75) = 1.30 > 1.0.
    assert plan.break_even_price == pytest.approx(0.95 * 0.8 / 0.75 + 0.25 / 0.75**0.5)
    assert plan.break_even_price > 1.0
    assert _discharged(plan) == 0
    assert _charged(plan) == 0


def test_full_battery_is_used_above_break_even() -> None:
    """A full battery carries the loads in the slots above the break-even price."""
    plan = make_plan(_slots(_winter_day()), 100, CONFIG)
    for slot in plan.slots:
        if slot.price > plan.break_even_price:
            assert slot.action is Action.SELF_CONSUME
            assert slot.discharge_kwh > 0
        else:
            assert slot.discharge_kwh == 0


@pytest.mark.parametrize("soc", [0, 3, 5, 30, 80, 100])
def test_limits_hold_in_every_slot(soc: float) -> None:
    """The floor, the ceiling and "no export" hold whatever the start is."""
    plan = make_plan(_slots(_winter_day()), soc, CONFIG)
    assert len(plan.slots) == 144
    previous = soc
    for slot in plan.slots:
        assert slot.grid_kwh >= 0
        assert slot.discharge_kwh >= 0
        assert slot.charge_kwh >= 0
        assert not (slot.discharge_kwh and slot.charge_kwh)
        assert -1e-6 <= slot.soc <= 100 + 1e-6
        if slot.discharge_kwh:
            assert slot.soc >= CONFIG.min_soc - 1e-6
        if slot.charge_kwh:
            assert slot.soc <= CONFIG.charge_max_soc + 1e-6
            assert slot.action is Action.CHARGE
        else:
            assert slot.action is not Action.CHARGE
            # Without charging (and without sun) the battery never gains.
            assert slot.soc <= previous + 1e-6
        previous = slot.soc


def test_below_the_floor_nothing_is_taken() -> None:
    """Below the minimum state of charge the battery isn't discharged."""
    prices = [2.5] * 24
    plan = make_plan(_slots(prices), 3, CONFIG)
    assert _discharged(plan) == 0
    assert all(slot.grid_kwh == pytest.approx(0.025) for slot in plan.slots)


def test_grid_charging_off() -> None:
    """With grid charging off the plan only decides when to discharge."""
    config = PlanConfig(
        capacity_kwh=CAPACITY, min_soc=5, battery_cost=0.25, allow_grid_charge=False
    )
    plan = make_plan(_slots(_winter_day()), 10, config)
    assert _charged(plan) == 0
    assert all(slot.action is not Action.CHARGE for slot in plan.slots)
    # The little that is there goes to the dearest hours.
    used = [slot.price for slot in plan.slots if slot.discharge_kwh > 0]
    assert used
    assert min(used) >= 2.0


def test_costs_add_up() -> None:
    """The plan's cost is what its slots cost; the saving is the difference."""
    plan = make_plan(_slots(_winter_day()), 30, CONFIG)
    bought = sum(slot.grid_kwh * slot.price for slot in plan.slots)
    wear = _discharged(plan) * CONFIG.battery_cost
    stored = (plan.slots[-1].soc - plan.soc_start) / 100 * CAPACITY
    assert plan.cost == pytest.approx(bought + wear - plan.stored_value * stored)
    # Held all the time, the grid carries every load and nothing else changes.
    assert plan.baseline_cost == pytest.approx(
        sum(0.025 * slot.price for slot in plan.slots)
    )
    assert plan.saving == pytest.approx(plan.baseline_cost - plan.cost)
    assert plan.saving > 0


def test_plan_is_never_worse_than_holding() -> None:
    """Holding is always possible, so the saving is never negative."""
    for soc in (5, 50, 100):
        for prices in (_winter_day(), [1.0] * 96, _hourly([2.0, 0.1] * 12)):
            assert make_plan(_slots(prices), soc, CONFIG).saving >= -1e-9


def test_negative_prices() -> None:
    """Negative prices: stored energy is worth nothing less than zero."""
    prices = _hourly([-0.5] * 4 + [1.5] * 8)
    plan = make_plan(_slots(prices), 50, CONFIG)
    assert plan.stored_value == 0
    assert all(slot.discharge_kwh == 0 for slot in plan.slots[:16])
    assert any(slot.action is Action.CHARGE for slot in plan.slots[:16])


def test_sun_fills_a_held_battery() -> None:
    """The sun charges the battery in every action, up to full."""
    plan = make_plan(_slots([1.0] * 8, load_w=0, solar_w=400), 99, CONFIG)
    assert plan.slots[0].soc > 99
    assert plan.slots[-1].soc == pytest.approx(100)
    assert all(slot.grid_kwh == 0 for slot in plan.slots)


def test_sun_carries_the_loads_before_the_battery() -> None:
    """In self-consumption the sun covers the loads before the battery does."""
    prices = [3.0] * 8
    with_sun = make_plan(_slots(prices, load_w=200, solar_w=1000), 50, CONFIG)
    assert _discharged(with_sun) == 0
    assert with_sun.slots[-1].soc > 50


def _day(prices: list[float], sun: tuple[int, int] | None) -> list[SlotInput]:
    """Slots of a day with 300 W of loads and 800 W of sun between two hours."""
    return [
        SlotInput(
            START + timedelta(minutes=15 * index),
            0.25,
            price,
            300,
            800 if sun is not None and sun[0] <= index // 4 < sun[1] else 0,
        )
        for index, price in enumerate(prices)
    ]


def test_sun_ahead_replaces_grid_charging() -> None:
    """What the sun will deliver isn't bought at night, however cheap."""
    prices = _hourly([0.3] * 6 + [2.5] * 18)
    without = make_plan(_day(prices, None), 20, CONFIG)
    with_sun = make_plan(_day(prices, (6, 14)), 20, CONFIG)
    assert _charged(without) > 2
    assert _charged(with_sun) == 0
    assert with_sun.cost < without.cost
    assert [slot.solar_w for slot in with_sun.slots[20:28]] == [0] * 4 + [800] * 4
    assert all(slot.solar_w == 0 for slot in without.slots)


def test_flat_price_with_sun_ahead_uses_the_battery() -> None:
    """At a flat price the battery is used when the sun will refill it for free."""
    prices = [1.0] * 96
    without = make_plan(_day(prices, None), 60, CONFIG)
    with_sun = make_plan(_day(prices, (8, 16)), 60, CONFIG)
    assert _discharged(without) == 0
    assert _discharged(with_sun) > 1
    assert _charged(with_sun) == 0
    assert with_sun.slots[-1].soc == pytest.approx(100)


def test_short_first_slot() -> None:
    """The rest of the present slot is planned with its real length."""
    slots = _slots([2.5] * 8)
    slots[0] = SlotInput(START, 0.05, 2.5, 100)
    plan = make_plan(slots, 50, CONFIG)
    assert plan.slots[0].hours == 0.05
    assert plan.slots[0].discharge_kwh == pytest.approx(plan.slots[1].discharge_kwh / 5)


def test_previous_action_is_kept_when_it_costs_the_same() -> None:
    """Equal plans: the one that continues the present action is chosen."""
    # Loads below the grid buffer: self-consume and hold do the same.
    slots = _slots([1.0] * 8, load_w=20)
    for previous in (Action.SELF_CONSUME, Action.HOLD):
        plan = make_plan(slots, 50, CONFIG, previous)
        assert {slot.action for slot in plan.slots} == {previous}


def test_plan_does_not_flip_between_slots() -> None:
    """The plan changes action only a few times over a day and a half."""
    plan = make_plan(_slots(_winter_day()), 30, CONFIG)
    changes = sum(
        1
        for before, after in itertools.pairwise(plan.slots)
        if before.action is not after.action
    )
    assert changes <= 8


def test_no_slots() -> None:
    """An empty horizon is an error, not an empty plan."""
    with pytest.raises(ValueError, match="no slots"):
        make_plan([], 50, CONFIG)


@pytest.mark.parametrize(
    "arguments",
    [
        {"capacity_kwh": 0},
        {"capacity_kwh": 5, "round_trip_efficiency": 0},
        {"capacity_kwh": 5, "round_trip_efficiency": 1.2},
        {"capacity_kwh": 5, "min_soc": 100},
        {"capacity_kwh": 5, "min_soc": 50, "charge_max_soc": 40},
        {"capacity_kwh": 5, "battery_cost": -1},
        {"capacity_kwh": 5, "max_grid_charge_w": -1},
    ],
)
def test_config_is_checked(arguments: dict[str, float]) -> None:
    """Values the calculation can't work with are refused."""
    with pytest.raises(ValueError, match="must"):
        PlanConfig(**arguments)
