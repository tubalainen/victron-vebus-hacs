"""Plan when the battery charges, holds and carries the loads, from prices.

Pure calculation without Home Assistant imports. The plan covers the known
prices in slots (normally 15 minutes) and gives one action per slot:

- ``self_consume``: the battery carries the loads above a small grid buffer;
- ``hold``: the battery is not discharged, the grid carries the loads;
- ``charge``: as hold, and the battery is charged from the grid.

Energy is never exported. A cycle is only planned when it pays for the
conversion losses and the battery wear (docs/peak-shaving.md §4).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
import math

# The stored energy is planned on a grid of this many steps (0.25 % each); the
# value between two grid points is interpolated. A coarser grid blurs the
# point where the stored energy is just enough, and the plan then charges
# more than it needs (at 100 steps about 8 % of the capacity too much).
LEVELS = 400
# Changing action costs as much as this many kWh at the mean price. It only
# decides between plans that cost the same, so the plan doesn't flip between
# equal actions from slot to slot.
SWITCH_PENALTY_KWH = 0.002
# Energy left in the battery at the end of the horizon is valued a little
# below what replacing it costs at the cheapest known price. Without the
# discount, charging more than the horizon needs costs exactly what it is
# valued at, and the plan would fill the battery on speculation.
STORED_VALUE_FACTOR = 0.95
_EPSILON = 1e-9


class Action(StrEnum):
    """What the battery does during a slot."""

    SELF_CONSUME = "self_consume"
    HOLD = "hold"
    CHARGE = "charge"


_ACTIONS: tuple[Action, ...] = (Action.SELF_CONSUME, Action.HOLD, Action.CHARGE)
_SELF_CONSUME, _HOLD, _CHARGE = range(3)


@dataclass(frozen=True, slots=True)
class PlanConfig:
    """The battery and what a cycle costs.

    ``battery_cost`` is per kWh taken out of the battery, in the currency of
    the prices: Victron's "battery price / (battery cycle life x battery
    capacity in kWh)" (Dynamic ESS manual §3.4).
    """

    capacity_kwh: float
    min_soc: float = 20.0
    charge_max_soc: float = 95.0
    round_trip_efficiency: float = 0.75
    battery_cost: float = 0.0
    allow_grid_charge: bool = True
    max_grid_charge_w: float = 500.0
    max_discharge_w: float = 2400.0
    # The grid keeps supplying this much in self_consume (Victron's default
    # grid setpoint in ESS is 50 W, ESS manual §5.12).
    grid_buffer_w: float = 50.0

    def __post_init__(self) -> None:
        """Reject values the calculation can't work with."""
        if self.capacity_kwh <= 0:
            raise ValueError("capacity_kwh must be positive")
        if not 0 < self.round_trip_efficiency <= 1:
            raise ValueError("round_trip_efficiency must be above 0 and at most 1")
        if not 0 <= self.min_soc < 100:
            raise ValueError("min_soc must be at least 0 and below 100")
        if not self.min_soc <= self.charge_max_soc <= 100:
            raise ValueError("charge_max_soc must be between min_soc and 100")
        if self.battery_cost < 0:
            raise ValueError("battery_cost must not be negative")
        if min(self.max_grid_charge_w, self.max_discharge_w, self.grid_buffer_w) < 0:
            raise ValueError("power limits must not be negative")

    @property
    def one_way_efficiency(self) -> float:
        """Efficiency of charging and of discharging: the round trip split evenly."""
        return math.sqrt(self.round_trip_efficiency)


@dataclass(frozen=True, slots=True)
class SlotInput:
    """One slot of the horizon: its price and the forecast for it."""

    start: datetime
    hours: float
    price: float
    load_w: float
    solar_w: float = 0.0


@dataclass(frozen=True, slots=True)
class PlannedSlot:
    """The plan for one slot. Energies are in kWh."""

    start: datetime
    hours: float
    price: float
    load_w: float
    action: Action
    # State of charge expected at the end of the slot.
    soc: float
    grid_kwh: float
    discharge_kwh: float
    charge_kwh: float
    # The solar charger's forecast power, as the plan counted with it.
    solar_w: float = 0.0


@dataclass(frozen=True, slots=True)
class Plan:
    """The planned slots and what the plan is worth.

    ``cost`` and ``baseline_cost`` are the energy bought plus the battery wear
    over the horizon, less the value of the change in stored energy.
    ``baseline_cost`` is the same horizon with the battery held all the time;
    ``saving`` is the difference.
    """

    slots: tuple[PlannedSlot, ...]
    soc_start: float
    cost: float
    baseline_cost: float
    # A kWh from the battery pays above this price.
    break_even_price: float
    # What a stored kWh is worth at the end of the horizon.
    stored_value: float

    @property
    def saving(self) -> float:
        """Return what the plan saves compared to holding the battery."""
        return self.baseline_cost - self.cost


def _step(
    energy: float,
    action: int,
    load: float,
    solar: float,
    limits: tuple[float, float, float, float, float, float, float],
) -> tuple[float, float, float, float]:
    """Return the stored energy after a slot, and the kWh bought, taken out, charged.

    ``limits`` is (buffer, max charge, max discharge, floor, ceiling,
    capacity, one-way efficiency), the first three in kWh for this slot.
    """
    buffer, max_charge, max_discharge, floor, ceiling, capacity, eta = limits
    if action == _SELF_CONSUME:
        from_grid = min(load, buffer)
        # What the battery side must supply; the sun covers it first.
        need = (load - from_grid) / eta - solar
        if need <= 0:
            return min(energy - need, capacity), from_grid, 0.0, 0.0
        discharge = min(need, max(energy - floor, 0.0), max_discharge)
        return (
            energy - discharge,
            from_grid + (need - discharge) * eta,
            discharge,
            0.0,
        )
    stored = min(energy + solar, capacity)
    if action == _HOLD:
        return stored, load, 0.0, 0.0
    charge = min(max_charge, (ceiling - stored) / eta)
    if charge <= 0:
        return stored, load, 0.0, 0.0
    return stored + charge * eta, load + charge, 0.0, charge


def _interpolate(values: Sequence[float], position: float) -> float:
    """Return the value at a position between two points of the energy grid."""
    index = min(int(position), LEVELS - 1)
    low = values[index]
    return low + (values[index + 1] - low) * (position - index)


def make_plan(
    inputs: Sequence[SlotInput],
    soc: float,
    config: PlanConfig,
    previous: Action | None = None,
) -> Plan:
    """Return the cheapest plan for the slots, starting at ``soc`` percent.

    ``previous`` is the action in effect before the first slot; keeping it
    costs nothing, so a plan made again mid-way doesn't change without reason.
    """
    if not inputs:
        raise ValueError("no slots to plan")
    capacity = config.capacity_kwh
    eta = config.one_way_efficiency
    step = capacity / LEVELS
    floor = capacity * config.min_soc / 100
    ceiling = capacity * config.charge_max_soc / 100
    prices = [slot.price for slot in inputs]
    # Stored energy left at the end is worth (nearly) what replacing it costs
    # at the cheapest known price. Never negative: energy can't be dumped.
    stored_value = STORED_VALUE_FACTOR * max(min(prices), 0.0) / eta
    penalty = SWITCH_PENALTY_KWH * sum(abs(price) for price in prices) / len(prices)
    wear = config.battery_cost
    actions = (
        (_SELF_CONSUME, _HOLD, _CHARGE)
        if config.allow_grid_charge
        else (_SELF_CONSUME, _HOLD)
    )
    slot_limits = [
        (
            config.grid_buffer_w * slot.hours / 1000,
            config.max_grid_charge_w * slot.hours / 1000,
            config.max_discharge_w * slot.hours / 1000,
            floor,
            ceiling,
            capacity,
            eta,
        )
        for slot in inputs
    ]
    energies = [slot.load_w * slot.hours / 1000 for slot in inputs]
    solar = [max(slot.solar_w, 0.0) * slot.hours / 1000 for slot in inputs]

    # Backwards: the cost of the rest of the horizon from every energy level,
    # per action in effect before the slot.
    terminal = [-stored_value * level * step for level in range(LEVELS + 1)]
    after: list[list[float]] = [terminal, terminal, terminal]
    tables: list[list[list[float]]] = [after]
    for index in range(len(inputs) - 1, -1, -1):
        price = prices[index]
        by_action: dict[int, list[float]] = {}
        for action in actions:
            following = after[action]
            row: list[float] = []
            for level in range(LEVELS + 1):
                energy, grid, discharge, _ = _step(
                    level * step,
                    action,
                    energies[index],
                    solar[index],
                    slot_limits[index],
                )
                row.append(
                    grid * price
                    + discharge * wear
                    + _interpolate(following, energy / step)
                )
            by_action[action] = row
        after = [
            [
                min(
                    by_action[action][level] + (penalty if action != before else 0.0)
                    for action in actions
                )
                for level in range(LEVELS + 1)
            ]
            for before in (_SELF_CONSUME, _HOLD, _CHARGE)
        ]
        tables.append(after)
    tables.reverse()

    # Forwards from the present state of charge.
    energy = min(max(soc, 0.0), 100.0) * capacity / 100
    start_energy = energy
    before = None if previous is None else _ACTIONS.index(previous)
    planned: list[PlannedSlot] = []
    cost = 0.0
    for index, slot in enumerate(inputs):
        best: tuple[float, int, tuple[float, float, float, float]] | None = None
        for action in actions:
            result = _step(
                energy, action, energies[index], solar[index], slot_limits[index]
            )
            value = (
                result[1] * slot.price
                + result[2] * wear
                + _interpolate(tables[index + 1][action], result[0] / step)
            )
            if before is not None and action != before:
                value += penalty
            if best is None or value < best[0] - _EPSILON:
                best = (value, action, result)
        assert best is not None
        _, chosen, (energy, grid, discharge, charge) = best
        cost += grid * slot.price + discharge * wear
        before = chosen
        label = _ACTIONS[chosen]
        if label is Action.CHARGE and charge <= _EPSILON:
            # Nothing left to charge: the same as holding.
            label = Action.HOLD
        planned.append(
            PlannedSlot(
                start=slot.start,
                hours=slot.hours,
                price=slot.price,
                load_w=slot.load_w,
                action=label,
                soc=energy / capacity * 100,
                grid_kwh=grid,
                discharge_kwh=discharge,
                charge_kwh=charge,
                solar_w=max(slot.solar_w, 0.0),
            )
        )
    cost -= stored_value * (energy - start_energy)

    # The same horizon with the battery held.
    held = start_energy
    baseline = 0.0
    for index, slot in enumerate(inputs):
        held, grid, _, _ = _step(
            held, _HOLD, energies[index], solar[index], slot_limits[index]
        )
        baseline += grid * slot.price
    baseline -= stored_value * (held - start_energy)

    return Plan(
        slots=tuple(planned),
        soc_start=start_energy / capacity * 100,
        cost=cost,
        baseline_cost=baseline,
        break_even_price=(stored_value + wear) / eta,
        stored_value=stored_value,
    )
