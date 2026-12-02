"""Tests for 1.1.16: ESS changes needed before the ESS controller (I1-I7).

See docs/ess-controller.md §5.7.
"""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.victron_vebus.const import (
    CONF_ENABLE_CONTROLS,
    CONF_ENABLE_ESS_CONTROL,
    CONF_SCAN_INTERVAL,
    DOMAIN,
    ESS_RELEASE_NONE,
    EVENT_VEBUS_RESET,
    RESET_DEVICE_RESTARTED,
    RESET_RECONNECTED,
)
from custom_components.victron_vebus.coordinator import VeBusCoordinator
from custom_components.victron_vebus.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.victron_vebus.vebus import RamVar, VeBusTimeoutError

from .vebus.simulator import FakeMK3

PREFIX = "victron_ve_bus"
CONTROL = f"switch.{PREFIX}_ess_external_control"
SETPOINT = f"number.{PREFIX}_ess_grid_setpoint"


def _entry(**options: object) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="HQ123",
        title="Victron VE.Bus",
        data={"device": "/dev/fake"},
        options={
            CONF_ENABLE_CONTROLS: True,
            CONF_ENABLE_ESS_CONTROL: True,
            CONF_SCAN_INTERVAL: 30,
            **options,
        },
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> VeBusCoordinator:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator: VeBusCoordinator = entry.runtime_data.coordinator
    return coordinator


async def _call(hass: HomeAssistant, domain: str, service: str, data: dict) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)


async def _control(hass: HomeAssistant, on: bool, setpoint: float = 500) -> None:
    if on:
        await _call(
            hass, "number", "set_value", {"entity_id": SETPOINT, "value": setpoint}
        )
    await _call(hass, "switch", "turn_on" if on else "turn_off", {"entity_id": CONTROL})


# ---------------------------------------------------------------------------
# I1: the release setpoint is never 0 W


async def test_hold_setpoint_follows_the_ac_output(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """The hold setpoint is the AC output power plus the margin."""
    fake_mk3.device.enable_ess()
    fake_mk3.device.ram[16] = 420
    coordinator = await _setup(hass, _entry())
    assert coordinator.ess_hold_setpoint(0) == 470
    coordinator.ess_hold_margin = 30
    assert coordinator.ess_hold_setpoint(0) == 450
    # A negative AC output power (measurement noise) counts as 0.
    coordinator.client.state.ram[RamVar.OUTPUT_POWER] = -20
    assert coordinator.ess_hold_setpoint(0) == 30
    coordinator.client.state.ram[RamVar.OUTPUT_POWER] = None
    assert coordinator.ess_hold_setpoint(0) is None


async def test_release_none_writes_nothing(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """With the release value "none" the setpoint is only left to expire."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    coordinator.ess_release = ESS_RELEASE_NONE
    await _control(hass, True)
    writes = list(fake_mk3.device.ram_writes)
    await _control(hass, False)
    assert fake_mk3.device.ram_writes == writes
    assert coordinator.ess_control is False


async def test_unknown_ac_output_writes_nothing(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Without the AC output power nothing is written, never 0 W."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    await _control(hass, True)
    writes = list(fake_mk3.device.ram_writes)
    coordinator.client.state.ram[RamVar.OUTPUT_POWER] = None
    await _control(hass, False)
    assert fake_mk3.device.ram_writes == writes


async def test_three_phase_hold_uses_the_phase_output(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Each phase master gets the apparent power of its own phase."""
    device = fake_mk3.device
    device.phases = (1, 2, 3)
    device.units = {1: {16: 0}, 2: {16: 0}}
    device.enable_ess((0, 1, 2))
    coordinator = await _setup(hass, _entry())
    await _call(hass, "switch", "turn_on", {"entity_id": CONTROL})
    count = len(device.ram_writes)
    await _call(hass, "switch", "turn_off", {"entity_id": CONTROL})
    released = device.ram_writes[count:]
    expected = []
    for address in (0, 1, 2):
        ac = coordinator.client.state.ac[address + 1]
        assert ac.inverter_current is not None
        watts = abs(ac.inverter_voltage * ac.inverter_current) + 50
        expected.append((address, 131, -round(watts)))
    assert released == expected


# ---------------------------------------------------------------------------
# I2: control stops after an MK3 reconnect or a device restart


def _listen(hass: HomeAssistant) -> list[dict]:
    events: list[dict] = []

    @callback
    def record(event: Event) -> None:
        events.append(dict(event.data))

    hass.bus.async_listen(EVENT_VEBUS_RESET, record)
    return events


async def test_device_restart_stops_ess_control(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """A boot frame turns control off, writes the hold setpoint and tells."""
    fake_mk3.device.enable_ess()
    entry = _entry()
    coordinator = await _setup(hass, entry)
    events = _listen(hass)
    reasons: list[str] = []
    remove = coordinator.async_add_reset_listener(reasons.append)
    await _control(hass, True)
    coordinator.client.stats.boot_frames += 1
    await coordinator._async_periodic_writes()
    await hass.async_block_till_done()
    assert coordinator.ess_control is False
    assert fake_mk3.device.ram_writes[-1] == (0, 131, -100)
    assert reasons == [RESET_DEVICE_RESTARTED]
    assert events == [
        {
            "config_entry_id": entry.entry_id,
            "reason": RESET_DEVICE_RESTARTED,
            "ess_control_stopped": True,
        }
    ]
    state = hass.states.get(CONTROL)
    assert state is not None
    assert state.state == "off"

    # Handled once; the next poll changes nothing.
    count = len(fake_mk3.device.ram_writes)
    await coordinator._async_periodic_writes()
    assert len(fake_mk3.device.ram_writes) == count
    remove()


async def test_reconnect_stops_ess_control(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """A new MK3 connection turns control off; reported even when it was off."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    events = _listen(hass)
    await _control(hass, True)
    coordinator.client.stats.connects += 1
    await coordinator._async_periodic_writes()
    await hass.async_block_till_done()
    assert coordinator.ess_control is False
    assert [e["reason"] for e in events] == [RESET_RECONNECTED]

    count = len(fake_mk3.device.ram_writes)
    coordinator.client.stats.connects += 1
    coordinator.client.stats.boot_frames += 1
    await coordinator._async_periodic_writes()
    await hass.async_block_till_done()
    assert len(fake_mk3.device.ram_writes) == count
    assert events[1:] == [
        {
            "config_entry_id": events[0]["config_entry_id"],
            "reason": reason,
            "ess_control_stopped": False,
        }
        for reason in (RESET_RECONNECTED, RESET_DEVICE_RESTARTED)
    ]


async def test_reconnect_through_the_client_loop(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Unplugging the MK3 and plugging it back in turns control off."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    await _control(hass, True)
    connects = coordinator.client.stats.connects
    await coordinator.client.connect()  # no-op while connected
    assert coordinator.client.stats.connects == connects
    await coordinator.client.close()
    await coordinator.client.connect()
    await coordinator._async_periodic_writes()
    assert coordinator.ess_control is False


# ---------------------------------------------------------------------------
# I3: failed ESS writes are counted


async def test_failed_ess_writes_are_counted(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Failures in a row, in total, and the last successful write."""
    fake_mk3.device.enable_ess()
    entry = _entry()
    coordinator = await _setup(hass, entry)
    assert coordinator.ess_last_write_ok is None
    await _control(hass, True)
    first_ok = coordinator.ess_last_write_ok
    assert first_ok is not None
    state = hass.states.get(CONTROL)
    assert state is not None
    assert state.attributes["write_failures"] == 0
    assert state.attributes["last_successful_write"] == first_ok.isoformat()

    with (
        patch.object(
            coordinator.client,
            "write_ess_setpoint",
            side_effect=VeBusTimeoutError("no reply"),
        ),
        patch("custom_components.victron_vebus.coordinator.ESS_REFRESH_INTERVAL", 0),
    ):
        await coordinator._async_periodic_writes()
        await coordinator._async_periodic_writes()
        with pytest.raises(HomeAssistantError):
            await _call(
                hass, "number", "set_value", {"entity_id": SETPOINT, "value": 200}
            )
    assert coordinator.ess_write_failures == 3
    assert coordinator.ess_write_failures_total == 3
    assert coordinator.ess_last_write_error == "no reply"
    assert coordinator.ess_last_write_ok == first_ok
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["ess_writes"]["failures_in_a_row"] == 3
    assert diagnostics["ess_release"] == "hold"

    # A successful write resets the count in a row, not the total.
    with patch("custom_components.victron_vebus.coordinator.ESS_REFRESH_INTERVAL", 0):
        await coordinator._async_periodic_writes()
    assert coordinator.ess_write_failures == 0
    assert coordinator.ess_write_failures_total == 3


async def test_failed_flag_writes_are_counted(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """The ESS flag switches count their writes too."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    switch = f"switch.{PREFIX}_ess_disable_feed_in"
    with (
        patch.object(
            coordinator.client,
            "write_ess_flags",
            side_effect=VeBusTimeoutError("no reply"),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await _call(hass, "switch", "turn_on", {"entity_id": switch})
    assert coordinator.ess_write_failures == 1
    await _call(hass, "switch", "turn_on", {"entity_id": switch})
    assert coordinator.ess_write_failures == 0
    assert fake_mk3.device.assistant_ram[0][132] == 0x02


# ---------------------------------------------------------------------------
# I4: the ownership lock


async def test_owned_device_refuses_changes(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """While owned, entities and actions that change the device are refused."""
    fake_mk3.device.enable_ess()
    entry = _entry()
    coordinator = await _setup(hass, entry)
    coordinator.async_claim_ownership("ESS controller")
    await hass.async_block_till_done()
    state = hass.states.get(CONTROL)
    assert state is not None
    assert state.attributes["controlled_by"] == "ESS controller"
    writes = list(fake_mk3.device.ram_writes)
    received = len(fake_mk3.device.received)

    refused = [
        ("switch", "turn_on", {"entity_id": CONTROL}),
        ("switch", "turn_off", {"entity_id": CONTROL}),
        ("number", "set_value", {"entity_id": SETPOINT, "value": 100}),
        ("switch", "turn_on", {"entity_id": f"switch.{PREFIX}_ess_disable_charge"}),
        ("switch", "turn_off", {"entity_id": f"switch.{PREFIX}_ess_disable_feed_in"}),
        (
            "select",
            "select_option",
            {"entity_id": f"select.{PREFIX}_mode", "option": "off"},
        ),
        ("button", "press", {"entity_id": f"button.{PREFIX}_force_float"}),
        (
            "number",
            "set_value",
            {"entity_id": f"number.{PREFIX}_float_voltage", "value": 27.0},
        ),
    ]
    for domain, service, data in refused:
        assert hass.states.get(data["entity_id"]) is not None, data
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, domain, service, data)
        assert err.value.translation_key == "device_owned", (domain, service)
    for service, data in (
        ("set_mode", {"mode": "off"}),
        ("restart", {}),
        ("equalise", {}),
        ("set_feature", {"feature": "power_assist", "enabled": True}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(
                hass,
                DOMAIN,
                service,
                {
                    "config_entry_id": entry.entry_id,
                    "acknowledge_risk": True,
                    **data,
                },
            )
        assert err.value.translation_key == "device_owned", service
    assert fake_mk3.device.ram_writes == writes
    # Nothing but polling reached the device: no mode, no restart.
    assert fake_mk3.device.resets == 0
    assert len(fake_mk3.device.received) == received
    assert coordinator.ess_setpoints.get(0, 0.0) == 0.0

    # Not monitoring: reading and "Allow critical changes" still work.
    await _call(
        hass,
        "switch",
        "turn_on",
        {"entity_id": f"switch.{PREFIX}_allow_critical_changes"},
    )

    # The owner itself uses the coordinator directly.
    await coordinator.async_set_ess_control(True)
    assert coordinator.ess_control is True

    with pytest.raises(ValueError, match="already controlled"):
        coordinator.async_claim_ownership("someone else")
    coordinator.async_release_ownership("someone else")  # not the owner: ignored
    assert coordinator.ess_owner == "ESS controller"
    coordinator.async_release_ownership("ESS controller")
    assert coordinator.ess_owner is None
    await _call(hass, "switch", "turn_off", {"entity_id": CONTROL})
    assert coordinator.ess_control is False


# ---------------------------------------------------------------------------
# I5: pausing the automatic refresh (self-test only)


async def test_refresh_pause_and_resume(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """While paused, nothing is refreshed; resuming writes right away."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    await _control(hass, True)
    coordinator.async_pause_ess_refresh()
    assert coordinator.ess_refresh_paused_since is not None
    count = len(fake_mk3.device.ram_writes)
    with patch("custom_components.victron_vebus.coordinator.ESS_REFRESH_INTERVAL", 0):
        await coordinator._async_periodic_writes()
    assert len(fake_mk3.device.ram_writes) == count

    await coordinator.async_resume_ess_refresh()
    assert coordinator.ess_refresh_paused_since is None
    assert fake_mk3.device.ram_writes[count:] == [(0, 131, -500)]
    await coordinator.async_resume_ess_refresh()  # not paused: nothing
    assert len(fake_mk3.device.ram_writes) == count + 1


async def test_refresh_pause_ends_by_itself(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """A forgotten pause ends after the maximum; stopping control ends it."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    await _control(hass, True)
    coordinator.async_pause_ess_refresh()
    count = len(fake_mk3.device.ram_writes)
    with (
        patch("custom_components.victron_vebus.coordinator.ESS_REFRESH_INTERVAL", 0),
        patch("custom_components.victron_vebus.coordinator.ESS_MAX_REFRESH_PAUSE", 0),
    ):
        await coordinator._async_periodic_writes()
    assert len(fake_mk3.device.ram_writes) == count + 1
    assert coordinator.ess_refresh_paused_since is None

    coordinator.async_pause_ess_refresh()
    await _control(hass, False)
    assert coordinator.ess_refresh_paused_since is None
    coordinator.async_pause_ess_refresh()
    coordinator.client.stats.boot_frames += 1
    await coordinator._async_periodic_writes()
    assert coordinator.ess_refresh_paused_since is None


# ---------------------------------------------------------------------------
# I6: no long-frame sessions while ESS control is on


async def test_no_long_frames_while_in_control(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Setting writes, saving and range reads wait until control is off."""
    fake_mk3.device.enable_ess()
    entry = _entry()
    coordinator = await _setup(hass, entry)
    float_voltage = f"number.{PREFIX}_float_voltage"
    await _call(
        hass,
        "switch",
        "turn_on",
        {"entity_id": f"switch.{PREFIX}_allow_critical_changes"},
    )
    await _control(hass, True)
    assert coordinator.client.long_frames_blocked is True
    writes = list(fake_mk3.device.writes)

    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass, "number", "set_value", {"entity_id": float_voltage, "value": 27.0}
        )
    assert err.value.translation_key == "ess_control_active"
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass,
            DOMAIN,
            "set_setting",
            {
                "config_entry_id": entry.entry_id,
                "acknowledge_risk": True,
                "setting": "float_voltage",
                "value": 27.0,
            },
        )
    assert err.value.translation_key == "ess_control_active"
    assert fake_mk3.device.writes == writes

    # Missing ranges aren't read in the background either.
    coordinator._ranges_retry_at = 0
    with patch.object(
        coordinator.client, "complete_setting_info", side_effect=AssertionError
    ):
        await coordinator._async_periodic_writes()

    await _control(hass, False)
    assert coordinator.client.long_frames_blocked is False
    await _call(
        hass, "number", "set_value", {"entity_id": float_voltage, "value": 27.0}
    )
    assert len(fake_mk3.device.writes) == len(writes) + 1


async def test_reset_unblocks_long_frames(
    hass: HomeAssistant, fake_mk3: FakeMK3
) -> None:
    """Control stopped by a restart or unload no longer blocks settings."""
    fake_mk3.device.enable_ess()
    coordinator = await _setup(hass, _entry())
    await _control(hass, True)
    coordinator.client.stats.boot_frames += 1
    await coordinator._async_periodic_writes()
    assert coordinator.client.long_frames_blocked is False
    await _control(hass, True)
    await coordinator.async_release()
    assert coordinator.client.long_frames_blocked is False


# ---------------------------------------------------------------------------
# I7: what the ESS controller reads from the Multi


async def test_ess_inputs(hass: HomeAssistant, fake_mk3: FakeMK3) -> None:
    """AC and battery power, battery values and the AC input relay."""
    fake_mk3.device.enable_ess()
    entry = _entry()
    coordinator = await _setup(hass, entry)
    inputs = coordinator.ess_inputs()
    state = coordinator.client.state
    assert state.dc is not None
    # The same values and signs as the sensors.
    for key, entity in (
        ("ac_input_power", "ac_input_power"),
        ("ac_output_power", "ac_output_power"),
        ("battery_power", "battery_power"),
        ("battery_voltage", "battery_voltage"),
    ):
        sensor = hass.states.get(f"sensor.{PREFIX}_{entity}")
        assert sensor is not None
        assert getattr(inputs, key) == pytest.approx(float(sensor.state)), key
    assert inputs.battery_power == 300  # RAM 14: positive = charging
    assert inputs.battery_current == state.dc.battery_current
    assert inputs.ac_input_connected is True
    connected = hass.states.get(f"binary_sensor.{PREFIX}_ac_input_connected")
    assert connected is not None
    assert connected.state == "on"
    assert 0 <= inputs.age < 60

    # Unknown values stay unknown; the mains LED off means island.
    state.ram[RamVar.INVERTER_POWER_1] = None
    fake_mk3.device.leds_on = 0x08
    state.leds = await coordinator.client.read_led()
    inputs = coordinator.ess_inputs()
    assert inputs.battery_power is None
    assert inputs.ac_input_connected is False
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["ess_inputs"]["ac_input_connected"] is False
