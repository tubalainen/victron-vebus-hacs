"""Switches for the Victron VE.Bus integration.

The keep awake switch, and with controls enabled: "Allow critical changes",
stop grid charging (passthru), and switches for flag settings that are
changed in RAM only (a device restart restores its configuration until it is
saved permanently).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import functools
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_OFF, STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import actions
from .const import CONF_ENABLE_CONTROLS
from .coordinator import VeBusConfigEntry, VeBusCoordinator
from .entity import VeBusEntity, async_add_when_ready
from .vebus import Setting, SettingFlag
from .vebus.models import ConfigInfo

PARALLEL_UPDATES = 1

KEEP_AWAKE = SwitchEntityDescription(
    key="keep_awake",
    translation_key="keep_awake",
    entity_category=EntityCategory.CONFIG,
)


@dataclass(frozen=True, kw_only=True)
class VeBusFlagSwitchEntityDescription(SwitchEntityDescription):
    """Describes a switch backed by one bit of a flag setting."""

    setting: Setting
    flag: SettingFlag
    # The switch is on while the bit is clear.
    inverted: bool = False
    exists_fn: Callable[[VeBusCoordinator], bool] = lambda _: True
    # Needs "Allow critical changes"; ``label`` names it in the refusal.
    critical: bool = False
    label: str = ""


FLAG_SWITCHES: tuple[VeBusFlagSwitchEntityDescription, ...] = (
    VeBusFlagSwitchEntityDescription(
        key="power_assist",
        translation_key="power_assist",
        entity_category=EntityCategory.CONFIG,
        setting=Setting.FLAGS_0,
        flag=SettingFlag.ASSIST_ENABLED,
        critical=True,
        label="PowerAssist",
    ),
    VeBusFlagSwitchEntityDescription(
        key="weak_ac_input",
        translation_key="weak_ac_input",
        entity_category=EntityCategory.CONFIG,
        setting=Setting.FLAGS_0,
        flag=SettingFlag.WEAK_AC_INPUT,
        critical=True,
        label="Weak AC input",
    ),
    VeBusFlagSwitchEntityDescription(
        key="ups_function",
        translation_key="ups_function",
        entity_category=EntityCategory.CONFIG,
        # Experimental: Victron's protocol says flag 7 must be the inverse of
        # this bit, and only this bit is changed (as VEConfigure was seen to).
        entity_registry_enabled_default=False,
        setting=Setting.FLAGS_0,
        flag=SettingFlag.DISABLE_WAVE_CHECK,
        inverted=True,
        critical=True,
        label="UPS function",
    ),
    VeBusFlagSwitchEntityDescription(
        key="solar_wind_priority",
        translation_key="solar_wind_priority",
        setting=Setting.FLAGS_2,
        flag=SettingFlag.SOLAR_WIND_PRIORITY,
        exists_fn=lambda coordinator: coordinator.supports_solar_wind_priority(),
    ),
)


ALLOW_CRITICAL = SwitchEntityDescription(
    key="allow_critical_changes",
    translation_key="allow_critical_changes",
    entity_category=EntityCategory.CONFIG,
)

PASSTHRU = SwitchEntityDescription(
    key="passthru",
    translation_key="passthru",
)


ESS_CONTROL = SwitchEntityDescription(
    key="ess_external_control",
    translation_key="ess_external_control",
)


@dataclass(frozen=True, kw_only=True)
class VeBusEssFlagSwitchEntityDescription(SwitchEntityDescription):
    """Describes a switch for one of the ESS assistant flags."""

    flag: str  # attribute of EssState and keyword of write_ess_flags


ESS_FLAG_SWITCHES: tuple[VeBusEssFlagSwitchEntityDescription, ...] = (
    VeBusEssFlagSwitchEntityDescription(
        key="ess_disable_charge",
        translation_key="ess_disable_charge",
        flag="disable_charge",
    ),
    VeBusEssFlagSwitchEntityDescription(
        key="ess_disable_feed_in",
        translation_key="ess_disable_feed_in",
        flag="disable_feed_in",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VeBusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up VE.Bus switches."""
    coordinator = entry.runtime_data.coordinator
    entities: list[SwitchEntity] = [VeBusKeepAwakeSwitch(coordinator, KEEP_AWAKE)]
    if entry.options.get(CONF_ENABLE_CONTROLS, False):
        entities.append(VeBusAllowCriticalSwitch(coordinator, ALLOW_CRITICAL))
        entities.append(VeBusPassthruSwitch(coordinator, PASSTHRU))
        # Flag switches may depend on setting ranges read later.
        async_add_when_ready(
            coordinator,
            async_add_entities,
            [
                (
                    description.key,
                    functools.partial(_flag_switch_ready, coordinator, description),
                    functools.partial(VeBusFlagSwitch, coordinator, description),
                )
                for description in FLAG_SWITCHES
            ],
        )
        if coordinator.ess_control_enabled:
            entities.append(VeBusEssControlSwitch(coordinator, ESS_CONTROL))
            entities.extend(
                VeBusEssFlagSwitch(coordinator, description)
                for description in ESS_FLAG_SWITCHES
            )
    async_add_entities(entities)


def _flag_switch_ready(
    coordinator: VeBusCoordinator, description: VeBusFlagSwitchEntityDescription
) -> bool:
    return coordinator.can_write_flag(
        description.setting, description.flag
    ) and description.exists_fn(coordinator)


class VeBusKeepAwakeSwitch(VeBusEntity, SwitchEntity, RestoreEntity):
    """Keeps the VE.Bus device awake while it is switched off.

    A switched off device goes to sleep after a while and stops powering the
    MK3, which then cannot switch it back on. The MK3 'standby' flag prevents
    this. The flag is lost whenever the device loses power, so it is sent again
    on every poll. The setting is stored in Home Assistant and restored on start.
    """

    async def async_added_to_hass(self) -> None:
        """Restore the previous state."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        self.coordinator.keep_awake = (
            last_state is None or last_state.state != STATE_OFF
        )

    @property
    def available(self) -> bool:
        """The setting can be changed even while the device is unreachable."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether the device is kept awake."""
        return self.coordinator.keep_awake

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Report the flags last acknowledged by the interface."""
        flags = self.coordinator.data.interface_flags
        if flags is None:
            return None
        return {"interface_flags": f"0x{flags:02x}"}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Keep the device awake."""
        self.coordinator.keep_awake = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Allow the device to sleep."""
        self.coordinator.keep_awake = False
        self.async_write_ha_state()


class VeBusFlagSwitch(VeBusEntity, SwitchEntity):
    """One bit of a flag setting, changed in RAM only."""

    entity_description: VeBusFlagSwitchEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return whether the feature is enabled."""
        description = self.entity_description
        bit = self.coordinator.data.setting_flag(description.setting, description.flag)
        if bit is None:
            return None
        return bit != description.inverted

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the feature."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the feature."""
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        description = self.entity_description
        if description.critical:
            self.coordinator.require_critical_allowed(
                f"{description.label} {'on' if on else 'off'}",
                actions.FLAG_RISKS[(description.flag, on != description.inverted)],
            )
        await self.async_device_call(
            self.coordinator.client.set_setting_flag(
                description.setting, description.flag, on != description.inverted
            )
        )


class VeBusAllowCriticalSwitch(VeBusEntity, SwitchEntity):
    """Allows critical changes for 10 minutes, then turns itself off.

    Critical entities (mode, stop grid charging, charge voltages, PowerAssist, weak AC
    input, UPS, equalisation, restart and saving permanently) refuse changes
    while it is off. It always starts off.
    """

    @property
    def available(self) -> bool:
        """The lock can be used even while the device is unreachable."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether critical changes are allowed."""
        return self.coordinator.critical_allowed

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Report when the switch turns itself off again."""
        until = self.coordinator.critical_allowed_until
        return {"turns_off_at": until.isoformat()} if until is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Allow critical changes for 10 minutes."""
        self.coordinator.async_set_critical_allowed(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Lock critical changes again."""
        self.coordinator.async_set_critical_allowed(False)


class VeBusPassthruSwitch(VeBusEntity, SwitchEntity, RestoreEntity):
    """Stop grid charging: the remote AC input current limit at 0 A (critical).

    Victron calls this passthru: the charger stops and the grid is passed
    straight through. Normal operation (mode on) does not need it.

    The state follows the remote panel limit the interface reports; when it
    reports none, it is what was requested (restored after a restart of Home
    Assistant, cleared when the device restarts). Turning it off restores the
    last limit above 0 A (see actions.resume_limit).
    """

    async def async_added_to_hass(self) -> None:
        """Restore whether passthru was requested."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state == STATE_ON:
            self.coordinator.passthru = True

    @property
    def _config(self) -> ConfigInfo | None:
        config = self.coordinator.data.config
        if config is None or config.dmc_dedicated:
            return None
        return config

    @property
    def available(self) -> bool:
        """The limit cannot be set while a dedicated panel overrides it."""
        return super().available and self._config is not None

    @property
    def is_on(self) -> bool | None:
        """Return whether passthru (a current limit of 0 A) is in effect."""
        config = self._config
        if config is None:
            return None
        return self.coordinator.passthru or config.actual_current_limit == 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enter passthru."""
        self.coordinator.require_critical_allowed(
            "Stop grid charging on", actions.PASSTHRU_RISK
        )
        await self.async_device_call(
            actions.async_set_passthru(self.coordinator, True, None)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Leave passthru with the last current limit."""
        coordinator = self.coordinator
        coordinator.require_critical_allowed(
            "Stop grid charging off", actions.PASSTHRU_LEAVE_RISK
        )
        await self.async_device_call(
            actions.async_set_passthru(coordinator, False, None)
        )


class VeBusEssControlSwitch(VeBusEntity, SwitchEntity):
    """Lets Home Assistant control the ESS grid setpoint (experimental).

    While on, the setpoint numbers are written to the ESS assistant and
    refreshed regularly. Turning it off writes the release setpoint once (the
    hold setpoint: the grid carries the loads; never 0 W), and so does
    stopping Home Assistant. It always starts off: control is never resumed
    without a person asking.
    """

    @property
    def is_on(self) -> bool:
        """Return whether Home Assistant controls the ESS setpoint."""
        return self.coordinator.ess_control

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Report the failed ESS writes, the last successful one and the owner."""
        coordinator = self.coordinator
        last_ok = coordinator.ess_last_write_ok
        return {
            "write_failures": coordinator.ess_write_failures,
            "write_failures_total": coordinator.ess_write_failures_total,
            "last_successful_write": last_ok.isoformat() if last_ok else None,
            "controlled_by": coordinator.ess_owner,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start controlling the ESS setpoint."""
        await self.async_device_call(self.coordinator.async_set_ess_control(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Hand the ESS setpoint back to the device."""
        await self.async_device_call(self.coordinator.async_set_ess_control(False))


class VeBusEssFlagSwitch(VeBusEntity, SwitchEntity):
    """The ESS disable charge / disable feed-in flag, on every phase master."""

    entity_description: VeBusEssFlagSwitchEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return the flag of the L1 phase master."""
        ess = self.coordinator.data.ess.get(self.coordinator.client.address)
        if ess is None:
            return None
        value: bool | None = getattr(ess, self.entity_description.flag)
        return value

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set the flag."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Clear the flag."""
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        await self.async_device_call(
            self.coordinator.async_write_ess_flags(**{self.entity_description.flag: on})
        )
