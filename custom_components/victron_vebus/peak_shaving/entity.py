"""Entities that show the price plan (advice only)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.typing import StateType

from ..coordinator import VeBusCoordinator
from ..entity import VeBusEntity
from .advisor import PeakShavingAdvisor, plan_rows
from .planner import Action

# How the unit of a sensor follows the currency of the price entity.
UNIT_PRICE = "price"
UNIT_MONEY = "money"


@dataclass(frozen=True, kw_only=True)
class PeakShavingSensorEntityDescription(SensorEntityDescription):
    """Describes a sensor of the price plan."""

    value_fn: Callable[[PeakShavingAdvisor], StateType | datetime]
    unit_kind: str | None = None


def _action(advisor: PeakShavingAdvisor) -> StateType:
    action = advisor.action
    return None if action is None else action.value


def _target_soc(advisor: PeakShavingAdvisor) -> StateType:
    slot = advisor.current_slot()
    return None if slot is None else round(slot.soc, 1)


def _price(advisor: PeakShavingAdvisor) -> StateType:
    slot = advisor.current_slot()
    return None if slot is None else slot.price


def _break_even(advisor: PeakShavingAdvisor) -> StateType:
    if advisor.plan is None or advisor.current_slot() is None:
        return None
    return advisor.plan.break_even_price


def _saving(advisor: PeakShavingAdvisor) -> StateType:
    if advisor.plan is None or advisor.current_slot() is None:
        return None
    return advisor.plan.saving


SENSORS: tuple[PeakShavingSensorEntityDescription, ...] = (
    PeakShavingSensorEntityDescription(
        key="ps_action",
        translation_key="ps_action",
        device_class=SensorDeviceClass.ENUM,
        options=[action.value for action in Action],
        value_fn=_action,
    ),
    PeakShavingSensorEntityDescription(
        key="ps_target_soc",
        translation_key="ps_target_soc",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=_target_soc,
    ),
    PeakShavingSensorEntityDescription(
        key="ps_price",
        translation_key="ps_price",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        unit_kind=UNIT_PRICE,
        value_fn=_price,
    ),
    PeakShavingSensorEntityDescription(
        key="ps_break_even_price",
        translation_key="ps_break_even_price",
        suggested_display_precision=2,
        unit_kind=UNIT_PRICE,
        value_fn=_break_even,
    ),
    PeakShavingSensorEntityDescription(
        key="ps_estimated_saving",
        translation_key="ps_estimated_saving",
        suggested_display_precision=2,
        unit_kind=UNIT_MONEY,
        value_fn=_saving,
    ),
    PeakShavingSensorEntityDescription(
        key="ps_next_charge",
        translation_key="ps_next_charge",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda advisor: advisor.next_start("charge_kwh"),
    ),
    PeakShavingSensorEntityDescription(
        key="ps_next_discharge",
        translation_key="ps_next_discharge",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda advisor: advisor.next_start("discharge_kwh"),
    ),
)

PRICES_OK = BinarySensorEntityDescription(
    key="ps_prices_ok",
    translation_key="ps_prices_ok",
    entity_category=EntityCategory.DIAGNOSTIC,
)


class _PeakShavingEntity(VeBusEntity):
    """An entity that follows the advice, not the device's polling."""

    def __init__(
        self,
        coordinator: VeBusCoordinator,
        advisor: PeakShavingAdvisor,
        description: SensorEntityDescription | BinarySensorEntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, description)
        self._advisor = advisor

    async def async_added_to_hass(self) -> None:
        """Follow the advice."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._advisor.async_add_listener(self.async_write_ha_state)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Do nothing: the plan doesn't change with the device's readings."""

    @property
    def available(self) -> bool:
        """Stay available while the device is unreachable: the plan still holds."""
        return True


class PeakShavingSensor(_PeakShavingEntity, SensorEntity):
    """A sensor of the price plan."""

    entity_description: PeakShavingSensorEntityDescription
    # The plan is long and changes every 15 minutes: keep it out of the database.
    _unrecorded_attributes = frozenset({"plan"})

    @property
    def native_value(self) -> StateType | datetime:
        """Return the state of the sensor."""
        return self.entity_description.value_fn(self._advisor)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit, in the currency of the price entity."""
        kind = self.entity_description.unit_kind
        if kind is None:
            return self.entity_description.native_unit_of_measurement
        currency = self._advisor.currency
        if currency is None:
            return None
        return f"{currency}/kWh" if kind == UNIT_PRICE else currency

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the whole plan with the action sensor."""
        if self.entity_description.key != "ps_action":
            return None
        advisor = self._advisor
        planned = advisor.planned_action
        return {
            "planned_action": None if planned is None else planned.value,
            "charge_blocked": advisor.charge_blocked,
            "problem": advisor.problem,
            "load_forecast": advisor.forecast.source,
            "solar_forecast": advisor.solar.source,
            "plan_made": advisor.plan_made,
            "plan": [] if advisor.plan is None else plan_rows(advisor.plan),
        }


class PeakShavingPricesOkSensor(_PeakShavingEntity, BinarySensorEntity):
    """On while there is a plan that covers the present moment."""

    @property
    def is_on(self) -> bool:
        """Return True while the prices and the state of charge give a plan."""
        return self._advisor.prices_ok

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return why there is no plan, and how far the plan reaches."""
        plan = self._advisor.plan
        return {
            "problem": self._advisor.problem,
            "slots": 0 if plan is None else len(plan.slots),
            "last_slot": None if plan is None else plan.slots[-1].start,
        }


def peak_shaving_sensors(
    coordinator: VeBusCoordinator, advisor: PeakShavingAdvisor
) -> list[SensorEntity]:
    """Return the sensors of the price plan."""
    return [
        PeakShavingSensor(coordinator, advisor, description) for description in SENSORS
    ]


def peak_shaving_binary_sensors(
    coordinator: VeBusCoordinator, advisor: PeakShavingAdvisor
) -> list[BinarySensorEntity]:
    """Return the binary sensors of the price plan."""
    return [PeakShavingPricesOkSensor(coordinator, advisor, PRICES_OK)]
