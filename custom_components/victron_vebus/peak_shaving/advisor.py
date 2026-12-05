"""The price plan as advice in Home Assistant (phase 0: nothing is controlled).

Reads the prices of a Nord Pool sensor and the battery's state of charge,
makes a plan (planner.py) and keeps it up to date. The entities show it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_PS_ALLOW_GRID_CHARGE,
    CONF_PS_BATTERY_COST,
    CONF_PS_CAPACITY,
    CONF_PS_CHARGE_MAX_SOC,
    CONF_PS_EFFICIENCY,
    CONF_PS_ENABLED,
    CONF_PS_HOUSE_BATTERY_BLOCK,
    CONF_PS_HOUSE_BATTERY_DISCHARGING,
    CONF_PS_HOUSE_BATTERY_ENTITY,
    CONF_PS_MAX_GRID_CHARGE,
    CONF_PS_MIN_SOC,
    CONF_PS_PRICE_ADDER,
    CONF_PS_PRICE_ENTITY,
    CONF_PS_PRICE_MULTIPLIER,
    CONF_PS_SOC_ENTITY,
    CONF_PS_SOLAR_FORECAST,
    CONF_PS_SOLAR_POWER_ENTITY,
    DEFAULT_PS_CHARGE_MAX_SOC,
    DEFAULT_PS_EFFICIENCY,
    DEFAULT_PS_MAX_GRID_CHARGE,
    DEFAULT_PS_MIN_SOC,
    DOMAIN,
    PS_HOUSE_BATTERY_THRESHOLD,
    PS_LOAD_HISTORY_DAYS,
    PS_NEGATIVE,
    PS_POSITIVE,
    PS_REPLAN_SOC_CHANGE,
    PS_SOLAR_HISTORY_DAYS,
    PS_SOLAR_KEYED_BY_END,
    PS_SOLAR_NONE,
)
from ..vebus import RamVar
from .forecast import LoadForecast, load_forecast
from .planner import Action, Plan, PlanConfig, PlannedSlot, SlotInput, make_plan
from .prices import (
    SLOT,
    SLOT_HOURS,
    UNIT_FACTORS,
    PriceFormula,
    PriceSlot,
    horizon,
    price_slots,
)
from .solar import SolarForecast, solar_forecast

if TYPE_CHECKING:
    from ..coordinator import VeBusCoordinator

_LOGGER = logging.getLogger(__name__)

PROBLEM_NO_PRICES = "no_prices"
PROBLEM_NO_SOC = "no_soc"
# Triggers within this many seconds make one plan.
_REPLAN_COOLDOWN = 5
# The load forecast is read from the statistics again after this long.
_FORECAST_MAX_AGE = timedelta(hours=1)
# A slot shorter than this (the rest of the present one) is planned as this.
_MIN_SLOT_HOURS = 1 / 60


@dataclass(frozen=True, slots=True)
class AdvisorConfig:
    """The options of the advice."""

    price_entity: str
    soc_entity: str
    multiplier: float
    adder: float
    plan: PlanConfig
    # The other battery's power, when its rule is on: no grid charging while
    # that battery discharges.
    house_battery_entity: str | None
    # +1 when that battery discharges at positive power, -1 at negative.
    house_battery_sign: int
    # The sun, both optional: the config entry of a solar forecast
    # integration, and the solar charger's power sensor for its history.
    solar_forecast_entry: str | None = None
    solar_power_entity: str | None = None

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> AdvisorConfig | None:
        """Return the configuration, or None while the advice is off or incomplete."""
        if not options.get(CONF_PS_ENABLED, False):
            return None
        price_entity = options.get(CONF_PS_PRICE_ENTITY)
        soc_entity = options.get(CONF_PS_SOC_ENTITY)
        capacity = options.get(CONF_PS_CAPACITY)
        battery_cost = options.get(CONF_PS_BATTERY_COST)
        if not price_entity or not soc_entity or not capacity or battery_cost is None:
            return None
        try:
            plan = PlanConfig(
                capacity_kwh=float(capacity),
                min_soc=float(options.get(CONF_PS_MIN_SOC, DEFAULT_PS_MIN_SOC)),
                charge_max_soc=float(
                    options.get(CONF_PS_CHARGE_MAX_SOC, DEFAULT_PS_CHARGE_MAX_SOC)
                ),
                round_trip_efficiency=float(
                    options.get(CONF_PS_EFFICIENCY, DEFAULT_PS_EFFICIENCY)
                )
                / 100,
                battery_cost=float(battery_cost),
                allow_grid_charge=bool(options.get(CONF_PS_ALLOW_GRID_CHARGE, True)),
                max_grid_charge_w=float(
                    options.get(CONF_PS_MAX_GRID_CHARGE, DEFAULT_PS_MAX_GRID_CHARGE)
                ),
            )
        except ValueError as err:
            _LOGGER.warning("The peak shaving options are not usable: %s", err)
            return None
        discharging = options.get(CONF_PS_HOUSE_BATTERY_DISCHARGING, PS_POSITIVE)
        house_battery = None
        if options.get(CONF_PS_HOUSE_BATTERY_BLOCK, False):
            house_battery = options.get(CONF_PS_HOUSE_BATTERY_ENTITY) or None
        solar_entry = options.get(CONF_PS_SOLAR_FORECAST) or None
        if solar_entry == PS_SOLAR_NONE:
            solar_entry = None
        return cls(
            price_entity=price_entity,
            soc_entity=soc_entity,
            multiplier=float(options.get(CONF_PS_PRICE_MULTIPLIER, 1.0)),
            adder=float(options.get(CONF_PS_PRICE_ADDER, 0.0)),
            plan=plan,
            house_battery_entity=house_battery,
            house_battery_sign=-1 if discharging == PS_NEGATIVE else 1,
            solar_forecast_entry=solar_entry,
            solar_power_entity=options.get(CONF_PS_SOLAR_POWER_ENTITY) or None,
        )


def _float_state(hass: HomeAssistant, entity_id: str) -> float | None:
    """Return the state of an entity as a number, or None."""
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        return float(state.state)
    except ValueError:
        return None


async def async_solar_forecast_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return the config entries that can give a solar forecast.

    They are the entries of the integrations that give the Energy dashboard
    its solar forecast.
    """
    if "energy" not in hass.config.components:
        return []
    # Imported here: the energy integration is optional.
    from homeassistant.components.energy.websocket_api import (  # noqa: PLC0415
        async_get_energy_platforms,
    )

    entries: list[ConfigEntry] = []
    for domain in sorted(await async_get_energy_platforms(hass)):
        entries.extend(hass.config_entries.async_entries(domain))
    return entries


class PeakShavingAdvisor:
    """Keeps a price plan up to date and tells the entities when it changed."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: VeBusCoordinator,
        config: AdvisorConfig,
    ) -> None:
        """Initialize the advice; nothing runs until ``async_start``."""
        self.hass = hass
        self.coordinator = coordinator
        self.config = config
        self.plan: Plan | None = None
        self.plan_made: datetime | None = None
        # Why there is no plan: PROBLEM_NO_PRICES or PROBLEM_NO_SOC.
        self.problem: str | None = PROBLEM_NO_PRICES
        # What the prices are counted in ("SEK", "Öre"), from the price entity.
        self.currency: str | None = None
        self.forecast = LoadForecast()
        self._forecast_read: datetime | None = None
        self.solar = SolarForecast()
        self._solar_samples: list[tuple[int, float]] = []
        self._solar_read: datetime | None = None
        self._planned_soc: float | None = None
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubscribe: list[CALLBACK_TYPE] = []
        self._debouncer = Debouncer(
            hass,
            _LOGGER,
            cooldown=_REPLAN_COOLDOWN,
            immediate=True,
            function=self.async_replan,
        )

    # ------------------------------------------------------------------
    # Life cycle

    @callback
    def async_start(self) -> None:
        """Start following the prices, the state of charge and the clock."""
        config = self.config
        self._unsubscribe = [
            async_track_state_change_event(
                self.hass, [config.price_entity], self._async_replan_event
            ),
            async_track_state_change_event(
                self.hass, [config.soc_entity], self._async_soc_changed
            ),
            # A new plan at the start of every slot.
            async_track_time_change(
                self.hass, self._async_tick, minute=(0, 15, 30, 45), second=5
            ),
        ]
        if config.house_battery_entity:
            self._unsubscribe.append(
                async_track_state_change_event(
                    self.hass,
                    [config.house_battery_entity],
                    self._async_notify_event,
                )
            )
        self.coordinator.config_entry.async_create_task(
            self.hass, self._debouncer.async_call(), "victron_vebus peak shaving plan"
        )

    @callback
    def async_stop(self) -> None:
        """Stop following."""
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        self._debouncer.async_shutdown()

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call ``listener`` whenever the advice changed; returns the remover."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    @callback
    def _async_notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _async_notify_event(self, _event: Event[EventStateChangedData]) -> None:
        self._async_notify()

    @callback
    def _async_replan_event(self, _event: Event[EventStateChangedData]) -> None:
        self._debouncer.async_schedule_call()

    @callback
    def _async_tick(self, _now: datetime) -> None:
        self._debouncer.async_schedule_call()

    @callback
    def _async_soc_changed(self, _event: Event[EventStateChangedData]) -> None:
        soc = _float_state(self.hass, self.config.soc_entity)
        if (soc is None) != (self._planned_soc is None) or (
            soc is not None
            and self._planned_soc is not None
            and abs(soc - self._planned_soc) >= PS_REPLAN_SOC_CHANGE
        ):
            self._debouncer.async_schedule_call()

    # ------------------------------------------------------------------
    # Planning

    async def async_replan(self) -> None:
        """Make the plan again from the present prices and state of charge."""
        now = dt_util.utcnow()
        config = self.config
        slots = self._price_horizon(now)
        soc = _float_state(self.hass, config.soc_entity)
        self._planned_soc = soc
        if not slots:
            self._set_plan(None, PROBLEM_NO_PRICES, now)
            return
        if soc is None:
            self._set_plan(None, PROBLEM_NO_SOC, now)
            return
        await self._async_update_forecast(now)
        await self._async_update_solar(now)
        inputs: list[SlotInput] = []
        for slot in slots:
            hours = SLOT_HOURS
            if slot.start < now:
                # The rest of the present slot.
                hours = max((slot.start + SLOT - now) / timedelta(hours=1), 0.0)
                hours = max(hours, _MIN_SLOT_HOURS)
            inputs.append(
                SlotInput(
                    start=slot.start,
                    hours=hours,
                    price=slot.price,
                    load_w=self.forecast.power(dt_util.as_local(slot.start).hour),
                    solar_w=self.solar.power(
                        slot.start, dt_util.as_local(slot.start).hour
                    ),
                )
            )
        current = self.current_slot(now)
        previous = current.action if current is not None else None
        try:
            plan = await self.hass.async_add_executor_job(
                make_plan, inputs, soc, config.plan, previous
            )
        except ValueError as err:
            _LOGGER.warning("Could not make the peak shaving plan: %s", err)
            self._set_plan(None, PROBLEM_NO_PRICES, now)
            return
        self._set_plan(plan, None, now)

    @callback
    def _set_plan(self, plan: Plan | None, problem: str | None, now: datetime) -> None:
        self.plan = plan
        self.problem = problem
        self.plan_made = now
        self._async_notify()

    def _price_horizon(self, now: datetime) -> list[PriceSlot]:
        """Return the price slots from now on, after the cost formula."""
        state = self.hass.states.get(self.config.price_entity)
        if state is None or state.state == STATE_UNAVAILABLE:
            return []
        attributes = state.attributes
        unit = attributes.get("unit_of_measurement")
        if isinstance(unit, str) and "/" in unit:
            self.currency = unit.split("/", 1)[0].strip() or None
        else:
            currency = attributes.get("currency")
            self.currency = currency if isinstance(currency, str) else None
        formula = PriceFormula(
            multiplier=self.config.multiplier,
            adder=self.config.adder,
            unit_factor=UNIT_FACTORS.get(str(attributes.get("unit")), 1.0),
        )
        records: list[Any] = []
        for key in ("raw_today", "raw_tomorrow"):
            value = attributes.get(key)
            if isinstance(value, (list, tuple)):
                records.extend(value)
        return horizon(price_slots(records, formula), now)

    async def _async_update_forecast(self, now: datetime) -> None:
        """Read the loads' power per hour of the day from the statistics."""
        if (
            self._forecast_read is not None
            and now - self._forecast_read < _FORECAST_MAX_AGE
        ):
            return
        self._forecast_read = now
        samples: list[tuple[int, float]] = []
        try:
            samples = await self._async_load_samples(now)
        except Exception:
            # The forecast must not stop the plan.
            _LOGGER.debug("Could not read the load statistics", exc_info=True)
        present: float | None = None
        if self.coordinator.last_update_success and self.coordinator.data is not None:
            present = self.coordinator.data.total_ram_value(RamVar.OUTPUT_POWER)
        self.forecast = load_forecast(samples, present)

    async def _async_load_samples(self, now: datetime) -> list[tuple[int, float]]:
        """Return (hour of the day, average W) for the past hours with statistics."""
        if "recorder" not in self.hass.config.components:
            return []
        # Imported here: the recorder is optional.
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
            statistics_during_period,
        )

        from ..entity import device_identifier  # noqa: PLC0415

        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{device_identifier(self.coordinator)}_ac_output_energy"
        )
        if entity_id is None:
            return []
        statistics = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            now - timedelta(days=PS_LOAD_HISTORY_DAYS),
            now,
            {entity_id},
            "hour",
            {"energy": "kWh"},
            {"change"},
        )
        samples: list[tuple[int, float]] = []
        for row in statistics.get(entity_id, []):
            change = row.get("change")
            if change is None:
                continue
            start = dt_util.as_local(dt_util.utc_from_timestamp(row["start"]))
            # kWh in one hour is the average kW.
            samples.append((start.hour, change * 1000))
        return samples

    async def _async_update_solar(self, now: datetime) -> None:
        """Read the sun's forecast, and the solar charger's history once an hour."""
        config = self.config
        if config.solar_power_entity and (
            self._solar_read is None or now - self._solar_read >= _FORECAST_MAX_AGE
        ):
            self._solar_read = now
            try:
                self._solar_samples = await self._async_solar_samples(now)
            except Exception:
                # The sun must not stop the plan.
                _LOGGER.debug("Could not read the solar statistics", exc_info=True)
        periods: list[tuple[datetime, float]] = []
        keyed_by_end = False
        if config.solar_forecast_entry:
            try:
                periods, keyed_by_end = await self._async_solar_periods()
            except Exception:
                _LOGGER.debug("Could not read the solar forecast", exc_info=True)
        self.solar = solar_forecast(
            periods, keyed_by_end=keyed_by_end, samples=self._solar_samples
        )

    async def _async_solar_periods(self) -> tuple[list[tuple[datetime, float]], bool]:
        """Return the forecast's (moment, Wh) periods, and how they are named.

        The forecast is the one the integration gives the Energy dashboard:
        Wh per period, each under a moment. Whether that moment is the
        period's start or its end depends on the integration.
        """
        entry_id = self.config.solar_forecast_entry
        if entry_id is None or "energy" not in self.hass.config.components:
            return [], False
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            return [], False
        # Imported here: the energy integration is optional.
        from homeassistant.components.energy.websocket_api import (  # noqa: PLC0415
            async_get_energy_platforms,
        )

        get_forecast = (await async_get_energy_platforms(self.hass)).get(entry.domain)
        if get_forecast is None:
            return [], False
        forecast = await get_forecast(self.hass, entry_id)
        if not forecast:
            return [], False
        periods: list[tuple[datetime, float]] = []
        for key, value in forecast.get("wh_hours", {}).items():
            moment = dt_util.parse_datetime(str(key))
            if moment is None:
                continue
            try:
                energy = float(value)
            except TypeError, ValueError:
                continue
            periods.append((dt_util.as_utc(moment), energy))
        return periods, entry.domain in PS_SOLAR_KEYED_BY_END

    async def _async_solar_samples(self, now: datetime) -> list[tuple[int, float]]:
        """Return (hour of the day, average W) of the solar charger's past hours."""
        entity_id = self.config.solar_power_entity
        if entity_id is None or "recorder" not in self.hass.config.components:
            return []
        # Imported here: the recorder is optional.
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
            statistics_during_period,
        )

        statistics = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            now - timedelta(days=PS_SOLAR_HISTORY_DAYS),
            now,
            {entity_id},
            "hour",
            {"power": "W"},
            {"mean"},
        )
        samples: list[tuple[int, float]] = []
        for row in statistics.get(entity_id, []):
            mean = row.get("mean")
            if mean is None:
                continue
            start = dt_util.as_local(dt_util.utc_from_timestamp(row["start"]))
            samples.append((start.hour, mean))
        return samples

    # ------------------------------------------------------------------
    # What the entities show

    def current_slot(self, now: datetime | None = None) -> PlannedSlot | None:
        """Return the planned slot that contains the present moment."""
        if self.plan is None:
            return None
        now = now or dt_util.utcnow()
        for slot in self.plan.slots:
            if slot.start <= now < slot.start + SLOT:
                return slot
        return None

    @property
    def prices_ok(self) -> bool:
        """Return True while there is a plan that covers the present moment."""
        return self.current_slot() is not None

    @property
    def planned_action(self) -> Action | None:
        """Return the plan's action for the present slot."""
        slot = self.current_slot()
        return None if slot is None else slot.action

    @property
    def charge_blocked(self) -> bool:
        """Return True while the other battery discharges, so charging waits.

        Never below the minimum state of charge: then the battery has to be
        charged, whatever the other one does.
        """
        entity_id = self.config.house_battery_entity
        if entity_id is None:
            return False
        soc = _float_state(self.hass, self.config.soc_entity)
        if soc is not None and soc < self.config.plan.min_soc:
            return False
        power = _float_state(self.hass, entity_id)
        return (
            power is not None
            and power * self.config.house_battery_sign > PS_HOUSE_BATTERY_THRESHOLD
        )

    @property
    def action(self) -> Action | None:
        """Return what would be done now.

        Without a price for the present slot that is plain self-consumption,
        when the state of charge is known. Charging from the grid becomes
        holding while the other battery discharges.
        """
        planned = self.planned_action
        if planned is None:
            return Action.SELF_CONSUME if self.problem == PROBLEM_NO_PRICES else None
        if planned is Action.CHARGE and self.charge_blocked:
            return Action.HOLD
        return planned

    def next_start(self, attribute: str) -> datetime | None:
        """Return when the next slot with energy in ``attribute`` starts.

        ``attribute`` is ``charge_kwh`` or ``discharge_kwh``. None while such
        a slot is already running, or when the plan has none.
        """
        current = self.current_slot()
        if self.plan is None or current is None:
            return None
        if getattr(current, attribute) > 0:
            return None
        for slot in self.plan.slots:
            if slot.start > current.start and getattr(slot, attribute) > 0:
                return slot.start
        return None

    def as_dict(self) -> dict[str, Any]:
        """Return the advice for the diagnostics."""
        plan = self.plan
        return {
            "problem": self.problem,
            "currency": self.currency,
            "plan_made": self.plan_made.isoformat() if self.plan_made else None,
            "load_forecast": {
                "source": self.forecast.source,
                "default": self.forecast.default,
                "by_hour": dict(sorted(self.forecast.by_hour.items())),
            },
            "solar_forecast": {
                "source": self.solar.source,
                "covered_from": self.solar.covered_from.isoformat()
                if self.solar.covered_from
                else None,
                "covered_until": self.solar.covered_until.isoformat()
                if self.solar.covered_until
                else None,
                "by_hour": dict(sorted(self.solar.by_hour.items())),
            },
            "charge_blocked": self.charge_blocked,
            "plan": None
            if plan is None
            else {
                "soc_start": plan.soc_start,
                "cost": plan.cost,
                "baseline_cost": plan.baseline_cost,
                "break_even_price": plan.break_even_price,
                "stored_value": plan.stored_value,
                "slots": plan_rows(plan),
            },
        }


def plan_rows(plan: Plan) -> list[dict[str, Any]]:
    """Return the plan's slots as rows for an attribute or a chart."""
    return [
        {
            "start": dt_util.as_local(slot.start).isoformat(),
            "price": round(slot.price, 4),
            "action": slot.action.value,
            "soc": round(slot.soc, 1),
            "load": round(slot.load_w),
            "solar": round(slot.solar_w),
        }
        for slot in plan.slots
    ]


def make_advisor(
    hass: HomeAssistant,
    coordinator: VeBusCoordinator,
    options: Mapping[str, Any],
) -> PeakShavingAdvisor | None:
    """Return the advice for a config entry, or None when it is not set up."""
    config = AdvisorConfig.from_options(options)
    if config is None:
        return None
    return PeakShavingAdvisor(hass, coordinator, config)


__all__ = [
    "PROBLEM_NO_PRICES",
    "PROBLEM_NO_SOC",
    "AdvisorConfig",
    "PeakShavingAdvisor",
    "async_solar_forecast_entries",
    "make_advisor",
    "plan_rows",
]
