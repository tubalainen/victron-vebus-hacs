"""Peak shaving on price, phase 0: the plan as advice in Home Assistant."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.victron_vebus.const import (
    CONF_ENABLE_CONTROLS,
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
    CONF_SCAN_INTERVAL,
    DOMAIN,
    PS_NEGATIVE,
    PS_SOLAR_NONE,
)
from custom_components.victron_vebus.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.victron_vebus.peak_shaving.advisor import (
    PROBLEM_NO_PRICES,
    PROBLEM_NO_SOC,
    AdvisorConfig,
    PeakShavingAdvisor,
    async_solar_forecast_entries,
)
from custom_components.victron_vebus.vebus import RamVar

from .vebus.simulator import FakeMK3

PREFIX = "victron_ve_bus"
PRICE = "sensor.nordpool_kwh_se3_sek_3_10_025"
SOC = "sensor.smartshunt_state_of_charge"
HOUSE = "sensor.ferroamp_battery_power"
SOLAR = "sensor.smartsolar_solar_power"
ACTION = f"sensor.{PREFIX}_price_plan_action"
TARGET = f"sensor.{PREFIX}_price_plan_target_state_of_charge"
PLAN_PRICE = f"sensor.{PREFIX}_price_plan_price"
BREAK_EVEN = f"sensor.{PREFIX}_price_plan_break_even_price"
SAVING = f"sensor.{PREFIX}_price_plan_estimated_saving"
NEXT_CHARGE = f"sensor.{PREFIX}_price_plan_next_charge"
NEXT_DISCHARGE = f"sensor.{PREFIX}_price_plan_next_discharge"
PRICES_OK = f"binary_sensor.{PREFIX}_price_plan_prices_ok"

OPTIONS: dict[str, Any] = {
    CONF_PS_ENABLED: True,
    CONF_PS_PRICE_ENTITY: PRICE,
    CONF_PS_SOC_ENTITY: SOC,
    CONF_PS_CAPACITY: 5.12,
    CONF_PS_BATTERY_COST: 0.25,
    CONF_PS_MIN_SOC: 5,
}


@pytest.fixture(autouse=True)
def no_cooldown() -> Generator[None]:
    """Make a new plan at once instead of collecting triggers for 5 seconds."""
    with patch(
        "custom_components.victron_vebus.peak_shaving.advisor._REPLAN_COOLDOWN", 0
    ):
        yield


REAL_LOAD_SAMPLES = PeakShavingAdvisor._async_load_samples
# The loads' power per hour of the day, as read from the statistics.
LOAD = [(hour, 300.0) for hour in range(24)] * 2


@pytest.fixture(autouse=True)
def load_samples(request: pytest.FixtureRequest) -> Generator[None]:
    """Give the loads 300 W; tests marked ``no_statistics`` have no history."""
    samples = [] if request.node.get_closest_marker("no_statistics") else LOAD
    with patch.object(PeakShavingAdvisor, "_async_load_samples", return_value=samples):
        yield


def _entry(**options: Any) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="HQ123",
        title="Victron VE.Bus",
        data={"device": "/dev/fake"},
        options={CONF_SCAN_INTERVAL: 30, **options},
    )


def _hour() -> datetime:
    return dt_util.utcnow().replace(minute=0, second=0, microsecond=0)


def _set_prices(
    hass: HomeAssistant, values: list[float], *, unit: str = "kWh", cents: bool = False
) -> None:
    """Set the price sensor as custom-components/nordpool does, from this hour."""
    first = _hour()
    records = [
        {
            "start": dt_util.as_local(first + timedelta(hours=index)),
            "end": dt_util.as_local(first + timedelta(hours=index + 1)),
            "value": value,
        }
        for index, value in enumerate(values)
    ]
    currency = "Öre" if cents else "SEK"
    hass.states.async_set(
        PRICE,
        str(values[0]),
        {
            "unit_of_measurement": f"{currency}/{unit}",
            "unit": unit,
            "currency": "SEK",
            "price_in_cents": cents,
            "tomorrow_valid": True,
            "raw_today": records[:12],
            "raw_tomorrow": records[12:],
        },
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> PeakShavingAdvisor:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    advisor: PeakShavingAdvisor = entry.runtime_data.advisor
    return advisor


# Cheap for three hours, then dear.
CHEAP_THEN_DEAR = [0.3] * 3 + [2.5] * 21
# Dear now, cheap later.
DEAR_THEN_CHEAP = [2.5] * 3 + [0.3] * 21


async def test_not_set_up(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """Without the options there is no advice and no entity."""
    entry = _entry()
    assert await _setup(hass, entry) is None
    assert hass.states.get(ACTION) is None
    assert hass.states.get(PRICES_OK) is None
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["peak_shaving"] is None


async def test_charge_when_cheap(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """An empty battery and a cheap price now, dear later: charge."""
    hass.states.async_set(SOC, "10")
    _set_prices(hass, CHEAP_THEN_DEAR)
    advisor = await _setup(hass, _entry(**OPTIONS))
    assert advisor.problem is None

    action = hass.states.get(ACTION)
    assert action.state == "charge"
    assert action.attributes["planned_action"] == "charge"
    assert action.attributes["charge_blocked"] is False
    assert action.attributes["problem"] is None
    assert action.attributes["load_forecast"] == "statistics"
    plan = action.attributes["plan"]
    assert len(plan) >= 23 * 4
    assert set(plan[0]) == {"start", "price", "action", "soc", "load", "solar"}
    assert plan[0]["load"] == 300
    assert plan[0]["action"] == "charge"
    assert plan[0]["price"] == 0.3
    assert plan[-1]["action"] == "self_consume"

    assert hass.states.get(PRICES_OK).state == "on"
    assert float(hass.states.get(TARGET).state) > 10
    price = hass.states.get(PLAN_PRICE)
    assert float(price.state) == 0.3
    assert price.attributes["unit_of_measurement"] == "SEK/kWh"
    break_even = hass.states.get(BREAK_EVEN)
    assert float(break_even.state) == pytest.approx(
        0.95 * 0.3 / 0.75 + 0.25 / 0.75**0.5, abs=1e-6
    )
    saving = hass.states.get(SAVING)
    assert float(saving.state) > 0
    assert saving.attributes["unit_of_measurement"] == "SEK"
    # Charging runs now; the battery takes over when the price rises.
    assert hass.states.get(NEXT_CHARGE).state == STATE_UNKNOWN
    next_discharge = dt_util.parse_datetime(hass.states.get(NEXT_DISCHARGE).state)
    assert next_discharge == _hour() + timedelta(hours=3)


async def test_discharge_when_dear(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """A charged battery and a dear price now: the battery carries the loads."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    await _setup(hass, _entry(**OPTIONS))
    assert hass.states.get(ACTION).state == "self_consume"
    assert hass.states.get(NEXT_DISCHARGE).state == STATE_UNKNOWN
    assert float(hass.states.get(TARGET).state) < 80


async def test_other_battery_blocks_charging(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """While the house's battery discharges, a planned charge is shown as hold."""
    hass.states.async_set(SOC, "10")
    hass.states.async_set(HOUSE, "-30")
    _set_prices(hass, CHEAP_THEN_DEAR)
    await _setup(
        hass,
        _entry(
            **{
                **OPTIONS,
                CONF_PS_HOUSE_BATTERY_ENTITY: HOUSE,
                CONF_PS_HOUSE_BATTERY_BLOCK: True,
                CONF_PS_HOUSE_BATTERY_DISCHARGING: PS_NEGATIVE,
            }
        ),
    )
    # Below the threshold of 50 W it doesn't count as discharging.
    assert hass.states.get(ACTION).state == "charge"

    hass.states.async_set(HOUSE, "-800")
    await hass.async_block_till_done()
    action = hass.states.get(ACTION)
    assert action.state == "hold"
    assert action.attributes["planned_action"] == "charge"
    assert action.attributes["charge_blocked"] is True

    # Charging (the other sign) and an unavailable sensor don't block.
    for state in ("800", STATE_UNAVAILABLE):
        hass.states.async_set(HOUSE, state)
        await hass.async_block_till_done()
        assert hass.states.get(ACTION).state == "charge"


async def test_other_battery_does_not_block_a_needed_charge(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Below the minimum state of charge the battery is charged regardless."""
    hass.states.async_set(SOC, "3")
    hass.states.async_set(HOUSE, "800")
    _set_prices(hass, CHEAP_THEN_DEAR)
    advisor = await _setup(
        hass,
        _entry(
            **{
                **OPTIONS,
                CONF_PS_HOUSE_BATTERY_ENTITY: HOUSE,
                CONF_PS_HOUSE_BATTERY_BLOCK: True,
            }
        ),
    )
    action = hass.states.get(ACTION)
    assert action.state == "charge"
    assert action.attributes["charge_blocked"] is False

    # Back above the minimum, the rule applies again.
    hass.states.async_set(SOC, "6")
    await advisor.async_replan()
    await hass.async_block_till_done()
    action = hass.states.get(ACTION)
    assert action.attributes["planned_action"] == "charge"
    assert action.state == "hold"


@pytest.mark.parametrize("rule", [{CONF_PS_HOUSE_BATTERY_BLOCK: False}, {}])
async def test_other_battery_rule_is_optional(
    hass: HomeAssistant, fake_mk3: FakeMK3, rule: dict[str, bool]
) -> None:
    """With the rule off, or never turned on, the other battery changes nothing."""
    hass.states.async_set(SOC, "10")
    hass.states.async_set(HOUSE, "800")
    _set_prices(hass, CHEAP_THEN_DEAR)
    advisor = await _setup(
        hass,
        _entry(**{**OPTIONS, CONF_PS_HOUSE_BATTERY_ENTITY: HOUSE, **rule}),
    )
    assert advisor.config.house_battery_entity is None
    action = hass.states.get(ACTION)
    assert action.state == "charge"
    assert action.attributes["charge_blocked"] is False


async def test_other_battery_positive_sign(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """The sign that means discharging is an option; positive is the default."""
    hass.states.async_set(SOC, "10")
    hass.states.async_set(HOUSE, "800")
    _set_prices(hass, CHEAP_THEN_DEAR)
    await _setup(
        hass,
        _entry(
            **{
                **OPTIONS,
                CONF_PS_HOUSE_BATTERY_ENTITY: HOUSE,
                CONF_PS_HOUSE_BATTERY_BLOCK: True,
            }
        ),
    )
    assert hass.states.get(ACTION).state == "hold"


async def test_no_prices(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """Without a price for the present slot: plain self-consumption."""
    hass.states.async_set(SOC, "50")
    advisor = await _setup(hass, _entry(**OPTIONS))
    assert advisor.problem == PROBLEM_NO_PRICES
    action = hass.states.get(ACTION)
    assert action.state == "self_consume"
    assert action.attributes["planned_action"] is None
    assert action.attributes["problem"] == "no_prices"
    assert action.attributes["plan"] == []
    prices_ok = hass.states.get(PRICES_OK)
    assert prices_ok.state == "off"
    assert prices_ok.attributes["slots"] == 0
    for entity in (TARGET, PLAN_PRICE, BREAK_EVEN, SAVING, NEXT_CHARGE):
        assert hass.states.get(entity).state == STATE_UNKNOWN

    # The prices arrive: the plan follows without waiting for the next slot.
    _set_prices(hass, DEAR_THEN_CHEAP)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert advisor.problem is None
    assert hass.states.get(PRICES_OK).state == "on"

    # A sensor that lost its prices (or old ones only) is "no prices" again.
    hass.states.async_set(PRICE, STATE_UNAVAILABLE)
    await advisor.async_replan()
    assert advisor.problem == PROBLEM_NO_PRICES
    assert hass.states.get(PRICES_OK).state == "off"


async def test_no_state_of_charge(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """Without the state of charge there is no plan and no action."""
    _set_prices(hass, DEAR_THEN_CHEAP)
    hass.states.async_set(SOC, STATE_UNAVAILABLE)
    advisor = await _setup(hass, _entry(**OPTIONS))
    assert advisor.problem == PROBLEM_NO_SOC
    assert hass.states.get(ACTION).state == STATE_UNKNOWN
    assert hass.states.get(PRICES_OK).state == "off"

    # It comes back: a new plan.
    hass.states.async_set(SOC, "80")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert advisor.problem is None
    assert hass.states.get(ACTION).state == "self_consume"


async def test_replan_on_state_of_charge(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """The plan is made again when the state of charge moved 2 % or more."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(hass, _entry(**OPTIONS))
    made = advisor.plan_made
    assert advisor.plan.soc_start == 80

    hass.states.async_set(SOC, "79")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert advisor.plan_made == made

    hass.states.async_set(SOC, "77.5")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert advisor.plan_made > made
    assert advisor.plan.soc_start == 77.5


async def test_price_unit_and_formula(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """Prices per MWh in cents, with a multiplier and an added cost."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, [value * 1000 for value in DEAR_THEN_CHEAP], unit="MWh")
    advisor = await _setup(
        hass,
        _entry(**{**OPTIONS, CONF_PS_PRICE_MULTIPLIER: 1.25, CONF_PS_PRICE_ADDER: 0.8}),
    )
    price = hass.states.get(PLAN_PRICE)
    assert float(price.state) == pytest.approx(2.5 * 1.25 + 0.8)
    assert price.attributes["unit_of_measurement"] == "SEK/kWh"

    _set_prices(hass, [value * 100 for value in DEAR_THEN_CHEAP], cents=True)
    await advisor.async_replan()
    await hass.async_block_till_done()
    assert hass.states.get(PLAN_PRICE).attributes["unit_of_measurement"] == "Öre/kWh"
    assert hass.states.get(SAVING).attributes["unit_of_measurement"] == "Öre"


async def test_new_plan_every_slot(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """A new plan is made at the start of every 15-minute slot."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(hass, _entry(**OPTIONS))
    made = advisor.plan_made
    slots = len(advisor.plan.slots)
    with patch.object(advisor, "async_replan", wraps=advisor.async_replan) as replan:
        advisor._debouncer.function = replan
        next_slot = (advisor.current_slot().start + timedelta(minutes=15)).replace(
            second=5
        )
        async_fire_time_changed(hass, next_slot)
        await hass.async_block_till_done()
        assert replan.await_count == 1
    assert advisor.plan_made >= made
    assert len(advisor.plan.slots) <= slots


async def test_load_forecast_from_statistics(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """The loads' power per hour of the day comes from the energy statistics."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    samples = [(hour, 100.0 + hour) for hour in range(24)] * 2
    with patch.object(
        PeakShavingAdvisor, "_async_load_samples", return_value=samples
    ) as load:
        advisor = await _setup(hass, _entry(**OPTIONS))
        assert load.await_count == 1
        # Read again only after an hour.
        await advisor.async_replan()
        assert load.await_count == 1
    assert advisor.forecast.source == "statistics"
    action = hass.states.get(ACTION)
    assert action.attributes["load_forecast"] == "statistics"
    first = action.attributes["plan"][0]
    hour = dt_util.parse_datetime(first["start"]).hour
    assert first["load"] == 100 + hour


@pytest.mark.no_statistics
async def test_no_statistics_uses_the_present_power(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Without history the simulator's present AC output power is the forecast."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(hass, _entry(**OPTIONS))
    assert advisor.forecast.source == "present_power"
    assert advisor.forecast.by_hour == {}
    present = advisor.coordinator.data.total_ram_value(RamVar.OUTPUT_POWER)
    assert advisor.forecast.default == max(present, 0)
    assert hass.states.get(ACTION).attributes["load_forecast"] == "present_power"


async def test_statistics_failure_is_not_fatal(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """A failing statistics query falls back to the present power."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    with patch.object(
        PeakShavingAdvisor, "_async_load_samples", side_effect=RuntimeError("boom")
    ):
        advisor = await _setup(hass, _entry(**OPTIONS))
    assert advisor.problem is None
    assert advisor.forecast.source == "present_power"


async def test_statistics_query(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """The hourly change of the AC output energy sensor is the average power."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(hass, _entry(**OPTIONS))
    # The real query code, not the fixture's stand-in.
    query = REAL_LOAD_SAMPLES
    now = dt_util.utcnow()
    # Without the recorder there is nothing to ask.
    assert await query(advisor, now) == []

    hass.config.components.add("recorder")
    energy = f"sensor.{PREFIX}_ac_output_energy"
    start = _hour() - timedelta(hours=5)
    rows = [
        {"start": (start + timedelta(hours=index)).timestamp(), "change": change}
        for index, change in enumerate((0.1, 0.25, None))
    ]
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=hass),
        patch(
            "homeassistant.components.recorder.statistics.statistics_during_period",
            return_value={energy: rows},
        ) as statistics,
    ):
        samples = await query(advisor, now)
    arguments = statistics.call_args.args
    assert arguments[1] == now - timedelta(days=14)
    assert arguments[2:] == (now, {energy}, "hour", {"energy": "kWh"}, {"change"})
    assert samples == [
        (dt_util.as_local(start).hour, 100.0),
        (dt_util.as_local(start + timedelta(hours=1)).hour, 250.0),
    ]


async def test_diagnostics_and_unload(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """The plan is in the diagnostics; unloading stops the advice."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    entry = _entry(**OPTIONS)
    advisor = await _setup(hass, entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    plan = diagnostics["peak_shaving"]
    assert plan["problem"] is None
    assert plan["currency"] == "SEK"
    assert plan["plan"]["slots"][0]["action"] == "self_consume"
    assert plan["load_forecast"]["source"] == "statistics"
    assert plan["load_forecast"]["by_hour"][0] == 300

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert advisor._unsubscribe == []
    assert hass.states.get(ACTION).state == STATE_UNAVAILABLE


REAL_SOLAR_SAMPLES = PeakShavingAdvisor._async_solar_samples
ENERGY_PLATFORMS = (
    "homeassistant.components.energy.websocket_api.async_get_energy_platforms"
)


def _forecast_entry(hass: HomeAssistant, domain: str) -> MockConfigEntry:
    """Add the config entry of a solar forecast integration."""
    entry = MockConfigEntry(domain=domain, title="Storage roof")
    entry.add_to_hass(hass)
    hass.config.components.add("energy")
    return entry


def _solar_rows(hass: HomeAssistant) -> dict[datetime, int]:
    """Return the plan's solar power per slot start."""
    return {
        dt_util.parse_datetime(row["start"]): row["solar"]
        for row in hass.states.get(ACTION).attributes["plan"]
    }


async def test_no_sun_configured(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """Without a forecast and a power sensor the sun counts as nothing."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(
        hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_FORECAST: PS_SOLAR_NONE})
    )
    assert advisor.config.solar_forecast_entry is None
    assert hass.states.get(ACTION).attributes["solar_forecast"] == "none"
    assert set(_solar_rows(hass).values()) == {0}


async def test_solar_forecast_named_by_end(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Forecast.Solar gives each hour's energy under the hour's end."""
    hass.states.async_set(SOC, "20")
    _set_prices(hass, CHEAP_THEN_DEAR)
    forecast = _forecast_entry(hass, "forecast_solar")
    first = _hour()
    wh_hours: dict[str, Any] = {
        dt_util.as_local(first + timedelta(hours=index)).isoformat(): energy
        for index, energy in enumerate((0, 400, 800, 800, 800, 800, 0))
    }
    wh_hours["not a time"] = 5
    wh_hours[(first + timedelta(hours=7)).isoformat()] = "no number"

    async def get_forecast(_hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
        assert entry_id == forecast.entry_id
        return {"wh_hours": wh_hours}

    with patch(ENERGY_PLATFORMS, return_value={"forecast_solar": get_forecast}):
        advisor = await _setup(
            hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_FORECAST: forecast.entry_id})
        )
        diagnostics = advisor.as_dict()
    assert hass.states.get(ACTION).attributes["solar_forecast"] == "forecast"
    solar = _solar_rows(hass)
    # 400 Wh up to the end of the first hour is 400 W during it.
    assert solar[first + timedelta(minutes=45)] == 400
    assert solar[first + timedelta(hours=1)] == 800
    assert solar[first + timedelta(hours=5)] == 0
    assert diagnostics["solar_forecast"]["source"] == "forecast"
    assert (
        diagnostics["solar_forecast"]["covered_until"]
        == (first + timedelta(hours=6)).isoformat()
    )
    # The planner counted with it.
    assert advisor.plan is not None
    assert advisor.plan.slots[4].solar_w == 800


async def test_solar_forecast_named_by_start(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Another integration's values are read as starting at their moment."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    forecast = _forecast_entry(hass, "other_solar")
    first = _hour()

    async def get_forecast(_hass: HomeAssistant, _entry_id: str) -> dict[str, Any]:
        return {"wh_hours": {(first + timedelta(hours=1)).isoformat(): 400}}

    with patch(ENERGY_PLATFORMS, return_value={"other_solar": get_forecast}):
        await _setup(
            hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_FORECAST: forecast.entry_id})
        )
    solar = _solar_rows(hass)
    assert solar[first + timedelta(hours=1, minutes=45)] == 400
    assert solar[first + timedelta(hours=2)] == 0


@pytest.mark.parametrize("case", ["no_energy", "no_entry", "no_platform", "nothing"])
async def test_solar_forecast_not_available(
    hass: HomeAssistant, fake_mk3: FakeMK3, case: str
) -> None:
    """A forecast that can't be read leaves the plan without sun."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    forecast = _forecast_entry(hass, "forecast_solar")
    entry_id = forecast.entry_id
    platforms: dict[str, Any] = {}
    if case == "no_energy":
        hass.config.components.remove("energy")
    elif case == "no_entry":
        entry_id = "gone"
    elif case == "nothing":

        async def get_forecast(_hass: HomeAssistant, _entry_id: str) -> None:
            return None

        platforms = {"forecast_solar": get_forecast}
    with patch(ENERGY_PLATFORMS, return_value=platforms):
        advisor = await _setup(
            hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_FORECAST: entry_id})
        )
    assert advisor.solar.source == "none"
    assert hass.states.get(ACTION).state == "self_consume"


async def test_solar_failures_are_not_fatal(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Errors while reading the sun don't stop the plan."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    forecast = _forecast_entry(hass, "forecast_solar")
    options = {
        **OPTIONS,
        CONF_PS_SOLAR_FORECAST: forecast.entry_id,
        CONF_PS_SOLAR_POWER_ENTITY: SOLAR,
    }
    with (
        patch(ENERGY_PLATFORMS, side_effect=RuntimeError("boom")),
        patch.object(
            PeakShavingAdvisor, "_async_solar_samples", side_effect=RuntimeError
        ),
    ):
        advisor = await _setup(hass, _entry(**options))
    assert advisor.solar.source == "none"
    assert hass.states.get(ACTION).state == "self_consume"


async def test_solar_history(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """The solar charger's average per hour of the day, read once an hour."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    samples = [(hour, 10.0 * hour) for hour in range(24)]
    with patch.object(
        PeakShavingAdvisor, "_async_solar_samples", return_value=samples
    ) as history:
        advisor = await _setup(
            hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_POWER_ENTITY: SOLAR})
        )
        assert history.await_count == 1
        await advisor.async_replan()
        assert history.await_count == 1
    assert hass.states.get(ACTION).attributes["solar_forecast"] == "history"
    for start, power in _solar_rows(hass).items():
        assert power == 10 * dt_util.as_local(start).hour
    assert advisor.as_dict()["solar_forecast"]["by_hour"][12] == 120


async def test_solar_statistics_query(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """The hourly mean of the power sensor, in W."""
    hass.states.async_set(SOC, "80")
    _set_prices(hass, DEAR_THEN_CHEAP)
    advisor = await _setup(
        hass, _entry(**{**OPTIONS, CONF_PS_SOLAR_POWER_ENTITY: SOLAR})
    )
    query = REAL_SOLAR_SAMPLES
    now = dt_util.utcnow()
    # Without the recorder there is nothing to ask.
    assert await query(advisor, now) == []

    hass.config.components.add("recorder")
    start = _hour() - timedelta(hours=5)
    rows = [
        {"start": (start + timedelta(hours=index)).timestamp(), "mean": mean}
        for index, mean in enumerate((120.0, 480.5, None))
    ]
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=hass),
        patch(
            "homeassistant.components.recorder.statistics.statistics_during_period",
            return_value={SOLAR: rows},
        ) as statistics,
    ):
        samples = await query(advisor, now)
    arguments = statistics.call_args.args
    assert arguments[1] == now - timedelta(days=7)
    assert arguments[2:] == (now, {SOLAR}, "hour", {"power": "W"}, {"mean"})
    assert samples == [
        (dt_util.as_local(start).hour, 120.0),
        (dt_util.as_local(start + timedelta(hours=1)).hour, 480.5),
    ]


async def test_solar_forecast_entries(hass: HomeAssistant) -> None:
    """The entries offered are those of the integrations with a solar forecast."""
    assert await async_solar_forecast_entries(hass) == []
    forecast = _forecast_entry(hass, "forecast_solar")
    MockConfigEntry(domain="something_else").add_to_hass(hass)
    with patch(ENERGY_PLATFORMS, return_value={"forecast_solar": None}):
        assert await async_solar_forecast_entries(hass) == [forecast]


def test_options_that_are_not_enough() -> None:
    """The advice needs the price, the state of charge, capacity and cost."""
    assert AdvisorConfig.from_options({}) is None
    # Optional: everything filled in but not enabled is off.
    assert AdvisorConfig.from_options({**OPTIONS, CONF_PS_ENABLED: False}) is None
    for missing in OPTIONS:
        if missing == CONF_PS_MIN_SOC:
            continue
        options = {key: value for key, value in OPTIONS.items() if key != missing}
        assert AdvisorConfig.from_options(options) is None
    # Values the planner refuses turn the advice off instead of failing setup.
    assert AdvisorConfig.from_options({**OPTIONS, CONF_PS_EFFICIENCY: 0}) is None
    config = AdvisorConfig.from_options(
        {**OPTIONS, CONF_PS_EFFICIENCY: 80, CONF_PS_ALLOW_GRID_CHARGE: False}
    )
    assert config is not None
    assert config.plan.round_trip_efficiency == 0.8
    assert config.plan.allow_grid_charge is False
    assert config.plan.min_soc == 5
    assert config.house_battery_entity is None
    assert config.house_battery_sign == 1


# ---------------------------------------------------------------------------
# The options flow


async def _open_step(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert "peak_shaving" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "peak_shaving"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "peak_shaving"
    flow_id: str = result["flow_id"]
    return flow_id


FORM: dict[str, Any] = {
    CONF_PS_ENABLED: True,
    CONF_PS_PRICE_ENTITY: PRICE,
    CONF_PS_PRICE_MULTIPLIER: 1.0,
    CONF_PS_PRICE_ADDER: 0.0,
    CONF_PS_SOC_ENTITY: SOC,
    CONF_PS_CAPACITY: 5.12,
    CONF_PS_BATTERY_COST: 0.25,
    CONF_PS_EFFICIENCY: 75,
    CONF_PS_MIN_SOC: 5,
    CONF_PS_CHARGE_MAX_SOC: 95,
    CONF_PS_ALLOW_GRID_CHARGE: True,
    CONF_PS_MAX_GRID_CHARGE: 500,
    CONF_PS_HOUSE_BATTERY_BLOCK: True,
    CONF_PS_HOUSE_BATTERY_DISCHARGING: "positive",
    CONF_PS_SOLAR_FORECAST: PS_SOLAR_NONE,
}


async def test_options_flow(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """The step checks its input, turns the advice on and off again."""
    hass.states.async_set(SOC, "80")
    entry = _entry()
    assert await _setup(hass, entry) is None

    # Monitoring only: no device actions in the menu.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["settings", "peak_shaving"]
    hass.config_entries.options.async_abort(result["flow_id"])

    # Not enabled: nothing is required and nothing is checked.
    flow_id = await _open_step(hass, entry)
    off = {
        key: value
        for key, value in FORM.items()
        if key not in (CONF_PS_PRICE_ENTITY, CONF_PS_SOC_ENTITY, CONF_PS_CAPACITY)
    }
    off[CONF_PS_ENABLED] = False
    result = await hass.config_entries.options.async_configure(flow_id, off)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.advisor is None
    assert hass.states.get(ACTION) is None

    # Enabled with a price sensor without the price list, and the rest missing.
    hass.states.async_set(PRICE, "1.0")
    flow_id = await _open_step(hass, entry)
    incomplete = {
        key: value
        for key, value in FORM.items()
        if key not in (CONF_PS_SOC_ENTITY, CONF_PS_CAPACITY, CONF_PS_BATTERY_COST)
    }
    result = await hass.config_entries.options.async_configure(
        flow_id, {**incomplete, CONF_PS_MIN_SOC: 60, CONF_PS_CHARGE_MAX_SOC: 50}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_PS_PRICE_ENTITY: "ps_price_entity_not_supported",
        CONF_PS_SOC_ENTITY: "ps_required",
        CONF_PS_CAPACITY: "ps_required",
        CONF_PS_BATTERY_COST: "ps_required",
        CONF_PS_CHARGE_MAX_SOC: "ps_soc_limits",
    }
    # Enabled without a price sensor at all.
    result = await hass.config_entries.options.async_configure(
        flow_id,
        {key: value for key, value in FORM.items() if key != CONF_PS_PRICE_ENTITY},
    )
    assert result["errors"] == {CONF_PS_PRICE_ENTITY: "ps_required"}

    # Complete: stored, and the entry is reloaded with the advice.
    _set_prices(hass, DEAR_THEN_CHEAP)
    result = await hass.config_entries.options.async_configure(flow_id, FORM)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {CONF_SCAN_INTERVAL: 30, **FORM}
    assert entry.runtime_data.advisor is not None
    assert hass.states.get(ACTION).state == "self_consume"

    # A solar forecast integration is offered, and can be chosen with the
    # solar charger's power sensor.
    forecast = _forecast_entry(hass, "forecast_solar")
    with patch(ENERGY_PLATFORMS, return_value={"forecast_solar": None}):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "peak_shaving"}
        )
        choices = result["data_schema"].schema[CONF_PS_SOLAR_FORECAST].config["options"]
        assert choices == [
            {"value": PS_SOLAR_NONE, "label": "None"},
            {"value": forecast.entry_id, "label": "Storage roof (forecast_solar)"},
        ]
        with_sun = {
            **FORM,
            CONF_PS_SOLAR_FORECAST: forecast.entry_id,
            CONF_PS_SOLAR_POWER_ENTITY: SOLAR,
        }
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], with_sun
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
    config = entry.runtime_data.advisor.config
    assert config.solar_forecast_entry == forecast.entry_id
    assert config.solar_power_entity == SOLAR

    # The form shows the chosen forecast while its integration is there, and
    # "None" once it is gone.
    def suggested(result: dict[str, Any]) -> Any:
        for key in result["data_schema"].schema:
            if key == CONF_PS_SOLAR_FORECAST:
                return key.description["suggested_value"]
        return None

    with patch(ENERGY_PLATFORMS, return_value={"forecast_solar": None}):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "peak_shaving"}
        )
        assert suggested(result) == forecast.entry_id
        hass.config_entries.options.async_abort(result["flow_id"])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "peak_shaving"}
    )
    assert suggested(result) == PS_SOLAR_NONE
    hass.config_entries.options.async_abort(result["flow_id"])

    # Turning it off keeps the values and removes the advice.
    flow_id = await _open_step(hass, entry)
    disabled = {**FORM, CONF_PS_ENABLED: False}
    result = await hass.config_entries.options.async_configure(flow_id, disabled)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {CONF_SCAN_INTERVAL: 30, **disabled}
    assert entry.runtime_data.advisor is None


async def test_options_menu_with_controls(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """With control enabled the menu also has the device actions."""
    entry = _entry(**{CONF_ENABLE_CONTROLS: True})
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["settings", "peak_shaving", "actions"]
