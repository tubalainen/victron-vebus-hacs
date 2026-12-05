"""Coordinator pushing VE.Bus state into Home Assistant."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import time
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    BATTERY_LIMITS_STALE,
    CONF_ALARM_ISSUES,
    CONF_ENABLE_BATTERY_LIMITS,
    CONF_ENABLE_CONTROLS,
    CONF_ENABLE_ESS_CONTROL,
    CONF_SCAN_INTERVAL,
    CRITICAL_UNLOCK_DURATION,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ESS_HOLD_MARGIN,
    ESS_MAX_REFRESH_PAUSE,
    ESS_REFRESH_INTERVAL,
    ESS_RELEASE_HOLD,
    ESS_RELEASE_NONE,
    EVENT_VEBUS_RESET,
    LINK_ISSUE_BELOW,
    LINK_ISSUE_CLEAR,
    LINK_ISSUE_MIN_REQUESTS,
    LINK_QUALITY_WINDOW,
    RANGES_FIRST_RETRY,
    RANGES_RETRY_INTERVAL,
    RESET_DEVICE_RESTARTED,
    RESET_RECONNECTED,
    SIGNAL_RANGES,
    UNAVAILABLE_ISSUE_DELAY,
)
from .health import LinkQuality
from .vebus import (
    AlarmState,
    DeviceIdentity,
    InterfaceFlag,
    Led,
    RamVar,
    Setting,
    SettingFlag,
    VeBusClient,
    VeBusConnectionError,
    VeBusError,
    VeBusState,
    VeBusTimeoutError,
)
from .vebus.const import (
    MIN_FIRMWARE_RAM_ONLY_WRITE,
    MIN_FIRMWARE_SOLAR_WIND_PRIORITY,
)
from .vebus.models import BatteryLimits

if TYPE_CHECKING:
    from .peak_shaving.advisor import PeakShavingAdvisor

# Settings that control entities may change; their ranges are needed.
WRITABLE_SETTINGS = (
    # Flag settings: their maximum is the mask of supported bits.
    Setting.FLAGS_0,
    Setting.FLAGS_2,
    Setting.U_BAT_ABSORPTION,
    Setting.U_BAT_FLOAT,
    Setting.I_BAT_BULK,
    Setting.I_MAINS_LIMIT_AC1,
    Setting.I_MAINS_LIMIT_AC2,
    Setting.SOLAR_WIND_PRIORITY_VOLTAGE,
)

_LOGGER = logging.getLogger(__name__)

# Alarms reported by the alarm LEDs: blinking is a pre-alarm (warning), on
# is an alarm.
ALARM_LEDS: dict[str, Led] = {
    "overload": Led.OVERLOAD,
    "low_battery": Led.LOW_BATTERY,
    "temperature": Led.TEMPERATURE,
}
# Alarms from the rest of the 'L' reply (decoded as VictronConnect does):
# ripple from the alarm byte, and a VE.Bus error code other than 0, which is
# an alarm without a warning.
RIPPLE_CONDITION = 3
ALARMS: tuple[str, ...] = (*ALARM_LEDS, "ripple", "vebus_error")

type AlarmListener = Callable[[str, AlarmState], None]
# Called with RESET_RECONNECTED or RESET_DEVICE_RESTARTED.
type ResetListener = Callable[[str], None]


@dataclass
class VeBusRuntimeData:
    """Runtime data stored on the config entry."""

    client: VeBusClient
    coordinator: VeBusCoordinator
    platforms: list[Platform]
    # The price plan shown as advice, when it is set up in the options.
    advisor: PeakShavingAdvisor | None = None


type VeBusConfigEntry = ConfigEntry[VeBusRuntimeData]


@dataclass(frozen=True, slots=True)
class EssInputs:
    """What the ESS controller reads from the Multi, from the last poll (I7).

    Powers in W and summed over all units. Signs: AC input positive =
    taken from the grid; battery positive = charging. None if unknown.
    These come over the same link the setpoint is written through.
    """

    # Seconds since the values were read.
    age: float
    ac_input_power: float | None
    ac_output_power: float | None
    battery_power: float | None
    battery_voltage: float | None
    battery_current: float | None
    # The AC input relay is closed (False during a grid outage: island).
    ac_input_connected: bool | None
    # Share of answered requests over the last 5 minutes (%).
    link_quality: float | None


class VeBusCoordinator(DataUpdateCoordinator[VeBusState]):
    """Receives state from the client's polling loop.

    The client runs its own loop (see ``VeBusClient.run``) and pushes every
    snapshot here, so the coordinator itself never polls.
    """

    config_entry: VeBusConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: VeBusConfigEntry,
        client: VeBusClient,
        identity: DeviceIdentity,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,
        )
        self.client = client
        self.identity = identity
        self.keep_awake = True
        # Device registry id of the system device, parent of the unit devices.
        self.system_device_id: str | None = None
        # ESS external control: setpoints by phase master address, in the
        # Home Assistant / GX sign (positive = take power from the grid).
        self._ess_control = False
        self.ess_setpoints: dict[int, float] = {}
        self._ess_written: dict[int, tuple[int, float]] = {}
        # What is written when control stops (never 0 W), and the margin of
        # the hold setpoint above the AC output power.
        self.ess_release = ESS_RELEASE_HOLD
        self.ess_hold_margin: float = ESS_HOLD_MARGIN
        # ESS writes (setpoint and flags): failures in a row and in total,
        # the last error and when a write last succeeded (I3).
        self.ess_write_failures = 0
        self.ess_write_failures_total = 0
        self.ess_last_write_error: str | None = None
        self.ess_last_write_ok: datetime | None = None
        # When the automatic ESS refresh was paused (self-test only, I5).
        self.ess_refresh_paused_since: datetime | None = None
        self._ess_paused_at: float | None = None
        # Ownership lock (I4): while set, e.g. by the ESS controller, the
        # entities and actions that change the device are refused.
        self.ess_owner: str | None = None
        # Battery Operational Limits, sent on every poll once set.
        self.battery_limits: BatteryLimits | None = None
        self._battery_limits_timeout_logged = False
        # When battery limits were last sent successfully.
        self._battery_limits_sent_at: float | None = None
        self._battery_limits_issue = False
        # Setting ranges missing after start-up are read again from here.
        self._ranges_retry_at = time.monotonic() + RANGES_FIRST_RETRY
        self._unavailable_since: float | None = None
        # Last known level of each alarm, and who wants to hear of changes.
        self.alarms: dict[str, AlarmState] = {}
        # The last VE.Bus error code reported (0 = none), None until known.
        self.vebus_error_code: int | None = None
        self._alarm_listeners: list[AlarmListener] = []
        self.link = LinkQuality(window=LINK_QUALITY_WINDOW)
        # "Allow critical changes": until when critical entities may be used.
        self.critical_allowed_until: datetime | None = None
        self._cancel_relock: CALLBACK_TYPE | None = None
        # Last AC input current limit above 0 A in effect, and the last
        # remote panel limit above 0 A the interface reported: to leave
        # passthru with.
        self.last_current_limit: float | None = None
        self.last_remote_limit: float | None = None
        # Passthru (remote current limit 0 A). Taken from the interface's
        # panel state when it reports one; otherwise what was requested.
        self.passthru = False
        self._boot_frames = client.stats.boot_frames
        # Connections and boot frames already handled for ESS (I2).
        self._ess_connects = client.stats.connects
        self._ess_boot_frames = client.stats.boot_frames
        self._reset_listeners: list[ResetListener] = []
        self._link_issue = False
        self.data = client.state

    async def _async_update_data(self) -> VeBusState:
        """Return the latest state; polling is done by the client loop."""
        return self.client.state

    def firmware_at_least(self, version: int) -> bool:
        """Return True if the device firmware revision is at least ``version``."""
        firmware = self.client.firmware
        return firmware is not None and firmware.version >= version

    def can_write_setting(self, setting: int) -> bool:
        """Return True if a numeric setting can be changed (range is known)."""
        info = self.client.setting_info.get(setting)
        return (
            self.firmware_at_least(MIN_FIRMWARE_RAM_ONLY_WRITE)
            and info is not None
            and info.minimum is not None
            and info.maximum is not None
        )

    def can_write_flag(self, setting: int, flag: int) -> bool:
        """Return True if a bit of a flag setting can be changed."""
        if not self.firmware_at_least(MIN_FIRMWARE_RAM_ONLY_WRITE):
            return False
        if self.client.state.settings_raw.get(setting) is None:
            return False
        info = self.client.setting_info.get(setting)
        return info is None or info.maximum is None or not flag & ~info.maximum

    def supports_solar_wind_priority(self) -> bool:
        """Return True if the device has solar & wind priority configured.

        The feature needs firmware 506. It is offered when the device lists
        the bit as supported or has it set. If the device doesn't report the
        mask of supported bits (seen on a MultiPlus-II, firmware 556), it is
        offered when the device reports a range for the priority voltage.
        """
        if not self.firmware_at_least(MIN_FIRMWARE_SOLAR_WIND_PRIORITY):
            return False
        raw = self.client.state.settings_raw.get(Setting.FLAGS_2)
        if raw is None:
            return False
        info = self.client.setting_info.get(Setting.FLAGS_2)
        mask = info.maximum if info is not None else None
        flag = SettingFlag.SOLAR_WIND_PRIORITY
        if raw & flag:
            return True
        if mask is not None:
            return bool(mask & flag)
        return self.can_write_setting(Setting.SOLAR_WIND_PRIORITY_VOLTAGE)

    @callback
    def async_start(self) -> None:
        """Start the client loop as a background task of the config entry."""
        interval = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        self.config_entry.async_create_background_task(
            self.hass,
            self.client.run(
                self._async_on_state,
                self._async_on_unavailable,
                interval=float(interval),
                interface_flags=self._interface_flags,
                initialized=True,
                before_poll=self._async_periodic_writes,
            ),
            f"{DOMAIN} {self.client.url}",
        )

    @property
    def ess_control(self) -> bool:
        """Return True while Home Assistant controls the ESS setpoint."""
        return self._ess_control

    @ess_control.setter
    def ess_control(self, enabled: bool) -> None:
        # No long-frame sessions while in control: they hold the bus and
        # would delay the setpoint refresh (I6).
        self._ess_control = enabled
        self.client.long_frames_blocked = enabled

    @property
    def battery_limits_enabled(self) -> bool:
        """Return True if Battery Operational Limits are enabled and supported."""
        return bool(
            self.config_entry.options.get(CONF_ENABLE_BATTERY_LIMITS, False)
            and self.client.supports_battery_limits
        )

    @property
    def ess_control_enabled(self) -> bool:
        """Return True if ESS external control is enabled (experimental)."""
        return bool(
            self.config_entry.options.get(CONF_ENABLE_ESS_CONTROL, False)
            and self.client.ess_records
        )

    async def _async_periodic_writes(self) -> None:
        """Refresh the battery limits and ESS setpoints before every poll.

        Battery limits come first and fail on their own: the Multi stops
        charging and inverting when they stop arriving. Setting ranges that
        are still missing are read last, every few minutes.
        """
        await self._async_check_resets()
        if self.battery_limits is not None and self.battery_limits_enabled:
            try:
                reply = await self.client.send_battery_limits(self.battery_limits)
            except VeBusConnectionError:
                raise
            except VeBusError as err:
                _LOGGER.warning("Sending the battery limits failed: %s", err)
            else:
                self._battery_limits_sent_at = time.monotonic()
                if reply.timeout and not self._battery_limits_timeout_logged:
                    _LOGGER.warning(
                        "The device reports missing battery limit information"
                    )
                    self._battery_limits_timeout_logged = True
            self._async_check_battery_limits_age()
        if self.ess_control and not self._ess_refresh_paused():
            try:
                await self._async_write_ess_setpoints()
            except VeBusConnectionError:
                raise
            except VeBusError as err:
                _LOGGER.warning("Writing the ESS setpoint failed: %s", err)
        await self._async_retry_ranges()

    @callback
    def _async_check_battery_limits_age(self) -> None:
        """Raise a repair issue while the battery limits aren't getting through."""
        sent = self._battery_limits_sent_at
        stale = sent is None or time.monotonic() - sent > BATTERY_LIMITS_STALE
        if stale and sent is None:
            # Not sent yet since start-up: give it the same time.
            self._battery_limits_sent_at = sent = time.monotonic()
            stale = False
        if stale and not self._battery_limits_issue:
            self._battery_limits_issue = True
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._battery_limits_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.CRITICAL,
                translation_key="battery_limits_stale",
                translation_placeholders={"name": self.config_entry.title},
            )
        elif not stale and self._battery_limits_issue:
            self._battery_limits_issue = False
            ir.async_delete_issue(self.hass, DOMAIN, self._battery_limits_issue_id)

    @property
    def _battery_limits_issue_id(self) -> str:
        return f"battery_limits_stale_{self.config_entry.entry_id}"

    async def _async_retry_ranges(self) -> None:
        """Read missing setting ranges and announce the entities they allow."""
        if not self.config_entry.options.get(CONF_ENABLE_CONTROLS, False):
            return
        if self.client.long_frames_blocked:
            # Ranges are read in long-frame mode; not while ESS control is on.
            return
        now = time.monotonic()
        if now < self._ranges_retry_at:
            return
        self._ranges_retry_at = now + RANGES_RETRY_INTERVAL
        if not self.client.missing_ranges(WRITABLE_SETTINGS):
            return
        completed = await self.client.complete_setting_info(
            WRITABLE_SETTINGS, warn=False, attempts=1
        )
        if completed:
            _LOGGER.info("Read the range of settings %s", completed)
            async_dispatcher_send(
                self.hass, SIGNAL_RANGES.format(self.config_entry.entry_id)
            )

    async def _async_write_ess_setpoints(self, *, force: bool = False) -> None:
        now = time.monotonic()
        for address in self.client.ess_records:
            # Home Assistant sign: positive = import. MK3 sign: negative = import.
            value = -round(self.ess_setpoints.get(address, 0.0))
            last = self._ess_written.get(address)
            if (
                not force
                and last is not None
                and last[0] == value
                and now - last[1] < ESS_REFRESH_INTERVAL
            ):
                continue
            await self._async_write_ess_setpoint(address, value)
            self._ess_written[address] = (value, now)

    async def _async_ess_write[T](self, call: Awaitable[T]) -> T:
        """Run an ESS write and count it as failed or successful."""
        try:
            result = await call
        except VeBusError as err:
            self.ess_write_failures += 1
            self.ess_write_failures_total += 1
            self.ess_last_write_error = str(err)
            raise
        self.ess_write_failures = 0
        self.ess_last_write_ok = dt_util.utcnow()
        return result

    async def _async_write_ess_setpoint(self, address: int, value: int) -> None:
        """Write a setpoint in the MK3 sign (negative = import), counted."""
        await self._async_ess_write(self.client.write_ess_setpoint(address, value))

    async def async_write_ess_flags(
        self,
        *,
        disable_charge: bool | None = None,
        disable_feed_in: bool | None = None,
    ) -> None:
        """Change the ESS flags on every phase master, counted."""
        for address in self.client.ess_records:
            await self._async_ess_write(
                self.client.write_ess_flags(
                    address,
                    disable_charge=disable_charge,
                    disable_feed_in=disable_feed_in,
                )
            )

    def _ess_ac_output_power(self, address: int) -> float | None:
        """Return the AC output power of the phase of a phase master, if known.

        A single-phase system (also with units in parallel) uses the AC
        output power of all units. A three-phase system has no AC output
        power per phase, so the apparent power of the phase's inverter
        output is used: never less than the real power, so the hold setpoint
        errs towards the grid.
        """
        state = self.client.state
        if len(state.phases) == 1:
            return state.total_ram_value(RamVar.OUTPUT_POWER)
        ac = state.ac.get(address + 1)
        if ac is None or ac.inverter_current is None:
            return None
        return abs(ac.inverter_voltage * ac.inverter_current)

    def ess_hold_setpoint(self, address: int) -> float | None:
        """Return the setpoint at which the grid carries the AC output loads.

        Home Assistant sign (positive = import): the AC output power of the
        phase plus ``ess_hold_margin`` for the Multi's own consumption. The
        battery is then not discharged. None if the power isn't known.
        """
        load = self._ess_ac_output_power(address)
        if load is None:
            return None
        return max(load, 0.0) + self.ess_hold_margin

    def ess_release_setpoint(self, address: int) -> float | None:
        """Return what to write when external control stops, None for nothing.

        Never 0 W: in ESS mode 3 that makes the battery carry the whole load
        with no minimum SoC (docs/ess-controller.md §7.3, K1).
        """
        if self.ess_release == ESS_RELEASE_NONE:
            return None
        return self.ess_hold_setpoint(address)

    async def _async_write_ess_release(self) -> None:
        """Write the release setpoint once to every phase master.

        It isn't refreshed afterwards: the assistant falls back to its own
        control when it expires.
        """
        for address in self.client.ess_records:
            watts = self.ess_release_setpoint(address)
            if watts is None:
                if self.ess_release != ESS_RELEASE_NONE:
                    _LOGGER.warning(
                        "The AC output power of address %s isn't known: the ESS"
                        " setpoint was left to expire",
                        address,
                    )
                continue
            await self._async_write_ess_setpoint(address, -round(watts))

    @callback
    def async_pause_ess_refresh(self) -> None:
        """Stop refreshing the ESS setpoint, for the controller's self-test.

        The self-test measures how long the assistant keeps a setpoint that
        is no longer refreshed and what it falls back to. Explicit writes
        still go through. The refresh resumes by itself after
        ESS_MAX_REFRESH_PAUSE seconds, when control stops or after a reset.
        """
        _LOGGER.warning("The automatic ESS setpoint refresh is paused")
        self.ess_refresh_paused_since = dt_util.utcnow()
        self._ess_paused_at = time.monotonic()

    async def async_resume_ess_refresh(self) -> None:
        """Resume refreshing the ESS setpoint and write it right away."""
        if self._ess_paused_at is None:
            return
        self._clear_ess_pause()
        _LOGGER.info("The automatic ESS setpoint refresh resumed")
        if self.ess_control:
            await self._async_write_ess_setpoints(force=True)

    def _clear_ess_pause(self) -> None:
        self.ess_refresh_paused_since = None
        self._ess_paused_at = None

    def _ess_refresh_paused(self) -> bool:
        """Return True while paused; ends a pause that lasted too long."""
        if self._ess_paused_at is None:
            return False
        if time.monotonic() - self._ess_paused_at < ESS_MAX_REFRESH_PAUSE:
            return True
        _LOGGER.warning(
            "The ESS setpoint refresh was paused for %s minutes; it resumes",
            ESS_MAX_REFRESH_PAUSE // 60,
        )
        self._clear_ess_pause()
        return False

    def ess_inputs(self) -> EssInputs:
        """Return the values the ESS controller needs from the last poll."""
        state = self.client.state
        ac_input = state.total_ram_value(RamVar.INVERTER_POWER_2)
        dc = state.dc
        return EssInputs(
            age=max(0.0, time.monotonic() - state.timestamp),
            ac_input_power=None if ac_input is None else -ac_input,
            ac_output_power=state.total_ram_value(RamVar.OUTPUT_POWER),
            battery_power=state.total_ram_value(RamVar.INVERTER_POWER_1),
            battery_voltage=dc.voltage if dc else None,
            battery_current=dc.battery_current if dc else None,
            ac_input_connected=state.ac_input_connected,
            link_quality=self.link.success_rate,
        )

    @callback
    def async_add_reset_listener(self, listener: ResetListener) -> Callable[[], None]:
        """Call ``listener(reason)`` when the link or the device was reset."""
        self._reset_listeners.append(listener)

        @callback
        def remove() -> None:
            self._reset_listeners.remove(listener)

        return remove

    async def _async_check_resets(self) -> None:
        """Turn ESS control off after an MK3 reconnect or a device restart.

        A new connection may follow a restart of the Multi, unplugging the
        MK3 or a lost link; a boot frame means the Multi restarted and its
        ESS setpoint and flags are back to their defaults. Either way control
        isn't resumed without someone asking (review finding K3): the release
        setpoint is written once and listeners and the event bus are told.
        """
        stats = self.client.stats
        reasons: list[str] = []
        if stats.connects != self._ess_connects:
            self._ess_connects = stats.connects
            reasons.append(RESET_RECONNECTED)
        if stats.boot_frames != self._ess_boot_frames:
            self._ess_boot_frames = stats.boot_frames
            reasons.append(RESET_DEVICE_RESTARTED)
        if not reasons:
            return
        stopped = self.ess_control
        self._clear_ess_pause()
        if stopped:
            _LOGGER.warning(
                "ESS external control was turned off (%s)", ", ".join(reasons)
            )
            self.ess_control = False
            self._ess_written.clear()
            try:
                await self._async_write_ess_release()
            except VeBusError as err:
                _LOGGER.warning("Writing the ESS release setpoint failed: %s", err)
        for reason in reasons:
            self.hass.bus.async_fire(
                EVENT_VEBUS_RESET,
                {
                    "config_entry_id": self.config_entry.entry_id,
                    "reason": reason,
                    "ess_control_stopped": stopped,
                },
            )
            for listener in list(self._reset_listeners):
                listener(reason)
        self.async_update_listeners()

    async def async_set_ess_control(self, enabled: bool) -> None:
        """Start or stop external control of the ESS setpoint.

        Stopping writes the release setpoint once (the hold setpoint: the
        grid carries the loads), never 0 W, and stops refreshing it.
        """
        if enabled and not self.ess_control_enabled:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="ess_control_disabled"
            )
        self.ess_control = enabled
        self._ess_written.clear()
        self._clear_ess_pause()
        if enabled:
            await self._async_write_ess_setpoints(force=True)
        else:
            await self._async_write_ess_release()

    async def async_set_ess_setpoint(self, address: int, watts: float) -> None:
        """Store an ESS setpoint (positive = import) and write it if in control."""
        self.ess_setpoints[address] = watts
        if self.ess_control:
            await self._async_write_ess_setpoints(force=True)

    async def async_set_battery_limits(self, limits: BatteryLimits) -> None:
        """Store the battery limits and send them right away."""
        self.battery_limits = limits
        if self.battery_limits_enabled:
            await self.client.send_battery_limits(limits)

    @callback
    def async_add_alarm_listener(self, listener: AlarmListener) -> Callable[[], None]:
        """Call ``listener(alarm, level)`` whenever an alarm changes level."""
        self._alarm_listeners.append(listener)

        @callback
        def remove() -> None:
            self._alarm_listeners.remove(listener)

        return remove

    @callback
    def _async_check_alarms(self, state: VeBusState) -> None:
        leds = state.leds
        if leds is None or not leds.known:
            # Unknown LEDs neither raise nor clear an alarm.
            return
        levels = {alarm: leds.alarm(led) for alarm, led in ALARM_LEDS.items()}
        ripple = leds.condition(RIPPLE_CONDITION)
        if ripple is not None:
            levels["ripple"] = ripple
        code = leds.vebus_error
        previous_code = self.vebus_error_code
        if code is not None:
            levels["vebus_error"] = AlarmState.ALARM if code else AlarmState.OK
            self.vebus_error_code = code
        for alarm, level in levels.items():
            previous = self.alarms.get(alarm)
            # A different error code is a new alarm, though the level stays.
            new_code = alarm == "vebus_error" and code and code != previous_code
            if level is previous and not new_code:
                continue
            self.alarms[alarm] = level
            self._async_update_alarm_issue(alarm, level)
            if previous is None and level is AlarmState.OK:
                # Nothing to report when the first reading is fine.
                continue
            if level is AlarmState.OK:
                _LOGGER.info("VE.Bus %s alarm cleared", alarm)
            elif alarm == "vebus_error":
                _LOGGER.warning("VE.Bus error %s", code)
            else:
                _LOGGER.warning("VE.Bus %s %s", alarm, level.value)
            for listener in list(self._alarm_listeners):
                listener(alarm, level)

    @callback
    def _async_update_alarm_issue(self, alarm: str, level: AlarmState) -> None:
        issue_id = self._alarm_issue_id(alarm)
        placeholders = {"name": self.config_entry.title}
        if alarm == "vebus_error":
            placeholders["code"] = str(self.vebus_error_code)
        if level is AlarmState.ALARM and self.config_entry.options.get(
            CONF_ALARM_ISSUES, True
        ):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=f"{alarm}_alarm",
                translation_placeholders=placeholders,
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _alarm_issue_id(self, alarm: str) -> str:
        return f"{alarm}_alarm_{self.config_entry.entry_id}"

    @callback
    def async_clear_issues(self) -> None:
        """Remove the alarm and link issues, e.g. when the entry is unloaded."""
        for alarm in ALARMS:
            ir.async_delete_issue(self.hass, DOMAIN, self._alarm_issue_id(alarm))
        ir.async_delete_issue(self.hass, DOMAIN, self._link_issue_id)
        ir.async_delete_issue(self.hass, DOMAIN, self._battery_limits_issue_id)

    @property
    def critical_allowed(self) -> bool:
        """Return True while critical changes are allowed."""
        return self.critical_allowed_until is not None

    @callback
    def async_set_critical_allowed(self, allowed: bool) -> None:
        """Allow critical changes for a while, or lock them again."""
        if self._cancel_relock is not None:
            self._cancel_relock()
            self._cancel_relock = None
        if allowed:
            self.critical_allowed_until = dt_util.utcnow() + timedelta(
                seconds=CRITICAL_UNLOCK_DURATION
            )
            self._cancel_relock = async_call_later(
                self.hass, CRITICAL_UNLOCK_DURATION, self._async_relock
            )
        else:
            self.critical_allowed_until = None
        self.async_update_listeners()

    @callback
    def _async_relock(self, _now: datetime) -> None:
        self._cancel_relock = None
        self.critical_allowed_until = None
        _LOGGER.debug("Critical changes are locked again")
        self.async_update_listeners()

    @callback
    def async_claim_ownership(self, owner: str) -> None:
        """Take ownership of the device's control, e.g. for the ESS controller.

        While owned, every entity and action that changes the device is
        refused (docs/ess-controller.md S13). The owner itself calls the
        coordinator directly. Raises ValueError if someone else owns it.
        """
        if self.ess_owner not in (None, owner):
            raise ValueError(f"The device is already controlled by {self.ess_owner}")
        self.ess_owner = owner
        _LOGGER.info("The %s took over control of the device", owner)
        self.async_update_listeners()

    @callback
    def async_release_ownership(self, owner: str) -> None:
        """Give up ownership taken with async_claim_ownership."""
        if self.ess_owner != owner:
            return
        self.ess_owner = None
        _LOGGER.info("The %s handed control of the device back", owner)
        self.async_update_listeners()

    def require_not_owned(self, action: str) -> None:
        """Refuse a change while someone owns the device's control."""
        if self.ess_owner is not None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_owned",
                translation_placeholders={"action": action, "owner": self.ess_owner},
            )

    def require_critical_allowed(self, action: str, risk: str) -> None:
        """Refuse a critical change unless "Allow critical changes" is on."""
        self.require_not_owned(action)
        if not self.critical_allowed:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="critical_locked",
                translation_placeholders={"action": action, "risk": risk},
            )

    async def async_release(self) -> None:
        """Hand ESS control back to the device (unload, Home Assistant stop)."""
        if self._cancel_relock is not None:
            self._cancel_relock()
            self._cancel_relock = None
        if not self.ess_control or not self.client.connected:
            return
        self.ess_control = False
        self._ess_written.clear()
        self._clear_ess_pause()
        self.async_update_listeners()
        try:
            await self._async_write_ess_release()
        except VeBusError as err:
            _LOGGER.debug("Could not write the ESS release setpoint: %s", err)

    def _interface_flags(self) -> InterfaceFlag:
        """Return the MK3 flags to send on every poll.

        PANEL_DETECT is the interface default and is always kept. STANDBY
        prevents the device from going to sleep when switched off, which
        would cut the power to the MK3 so it could not wake it up again.
        """
        if self.keep_awake:
            return InterfaceFlag.PANEL_DETECT | InterfaceFlag.STANDBY
        return InterfaceFlag.PANEL_DETECT

    @callback
    def _async_on_state(self, state: VeBusState) -> None:
        if self._unavailable_since is not None:
            _LOGGER.info("VE.Bus device on %s is available again", self.client.url)
            self._unavailable_since = None
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        self._async_check_link()
        self._async_check_alarms(state)
        self._async_track_passthru(state)
        config = state.config
        if config is not None and config.actual_current_limit > 0 and not self.passthru:
            self.last_current_limit = config.actual_current_limit
        self.async_set_updated_data(state)

    @callback
    def _async_track_passthru(self, state: VeBusState) -> None:
        """Follow passthru from the device rather than from Home Assistant."""
        boots = self.client.stats.boot_frames
        if boots != self._boot_frames:
            # The device restarted: its remote panel state is reset.
            self._boot_frames = boots
            self.passthru = False
        remote = state.remote_current_limit
        if remote is not None:
            self.passthru = remote == 0
            if remote > 0:
                self.last_remote_limit = remote

    @callback
    def _async_check_link(self) -> None:
        """Track the link quality and raise an issue while it is poor."""
        stats = self.client.stats
        self.link.add(time.monotonic(), stats.requests, stats.timeouts)
        rate = self.link.success_rate
        if rate is None:
            return
        if (
            not self._link_issue
            and rate < LINK_ISSUE_BELOW
            and self.link.requests >= LINK_ISSUE_MIN_REQUESTS
        ):
            _LOGGER.warning(
                "Only %s%% of the requests to %s were answered in the last %s minutes",
                rate,
                self.client.url,
                LINK_QUALITY_WINDOW // 60,
            )
            self._link_issue = True
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._link_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="poor_link",
                translation_placeholders={
                    "name": self.config_entry.title,
                    "device": self.client.url,
                    "rate": f"{rate:g}",
                },
            )
        elif self._link_issue and rate >= LINK_ISSUE_CLEAR:
            self._link_issue = False
            ir.async_delete_issue(self.hass, DOMAIN, self._link_issue_id)

    @property
    def _link_issue_id(self) -> str:
        return f"poor_link_{self.config_entry.entry_id}"

    @callback
    def _async_on_unavailable(self, err: Exception) -> None:
        now = time.monotonic()
        if self._unavailable_since is None:
            _LOGGER.warning(
                "VE.Bus device on %s is unavailable: %s", self.client.url, err
            )
            self._unavailable_since = now
        elif now - self._unavailable_since > UNAVAILABLE_ISSUE_DELAY:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="device_unreachable",
                translation_placeholders={
                    "device": self.client.url,
                    "error": str(err),
                },
            )
        self._async_check_link()
        self.async_set_update_error(err)

    @property
    def _issue_id(self) -> str:
        return f"device_unreachable_{self.config_entry.entry_id}"

    async def async_refresh_config(self) -> None:
        """Re-read mode and current limit after a control command.

        The command itself was already acknowledged. If the device is still
        busy switching and does not answer in time, the next poll reads the
        new state instead.
        """
        try:
            state = await self.client.refresh_config()
        except VeBusTimeoutError as err:
            _LOGGER.debug("Re-reading the mode after a command failed: %s", err)
            return
        self.async_set_updated_data(state)
