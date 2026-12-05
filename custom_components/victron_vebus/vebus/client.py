"""Asynchronous client for VE.Bus devices connected through an MK2/MK3 interface."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
import contextlib
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
import functools
import itertools
import logging
import time
from typing import Any

from . import transport
from .const import (
    A_ACTION_SET,
    ASSISTANT_ID_ESS,
    ASSISTANT_RAM_END,
    ASSISTANT_RAM_START,
    CMD_ADDRESS,
    CMD_INTERFACE,
    CMD_INTERFACE_STATE,
    CMD_LED,
    CMD_SPECIAL,
    CMD_STATE,
    CMD_VERSION,
    CMD_WINMON_TAGGED,
    ESS_DISABLE_CHARGE,
    ESS_DISABLE_FEED_IN,
    ESS_FLAGS_OFFSET,
    ESS_SETPOINT_OFFSET,
    F_BATTERY_OPERATIONAL_LIMITS,
    F_DC_INFO,
    F_MASTER_MULTI_LED,
    F_RESET,
    MARKER_BOL,
    MARKER_BOOT,
    MARKER_MASTER_MULTI_LED,
    MIN_FIRMWARE_BOL,
    MIN_FIRMWARE_FORCE_CHARGE,
    MIN_FIRMWARE_RAM_ONLY_WRITE,
    MIN_MK3_FIRMWARE_BOL,
    MIN_PERSISTENT_WRITE_INTERVAL,
    MODE_TO_SWITCH_STATE,
    S_FLAG_ABSOLUTE_LIMIT,
    S_FLAG_DONT_SEND,
    S_FLAGS_EXT0_WINMON_MODE1,
    S_LIMIT_IGNORE,
    S_LONG_FRAMES_TAIL,
    WRITE_VIA_ID_RAM_ONLY,
    WRITE_VIA_ID_SETTING,
    ForceChargeState,
    InterfaceFlag,
    Mode,
    RamVar,
    Setting,
    SwitchState,
    WinmonCommand,
    WinmonReply,
)
from .decode import (
    INFO_FRAME_VARS,
    DecodeError,
    decode_ac_info,
    decode_dc_info,
    decode_device_state,
    decode_led,
    decode_master_multi_led,
    decode_ram_values,
    decode_ram_var_info,
    decode_setting_info,
    info_frame_phase,
)
from .frame import Frame, FrameDecoder, encode_frame
from .models import (
    AcInfo,
    BatteryLimits,
    ConfigInfo,
    DcInfo,
    DeviceStateInfo,
    EssState,
    FirmwareVersion,
    LedInfo,
    RamVarInfo,
    SettingInfo,
    UnitState,
    VeBusState,
)
from .transport import CONNECTION_ERRORS, Opener

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 0.5
# A tag whose request timed out isn't used again for this long, unless its
# late reply arrives first (s).
LATE_REPLY_WINDOW = 2.0
# Permanent writes kept for diagnostics.
MAX_EEPROM_LOG = 20
# Settings that are bit fields (flags 0-15, 16-31, 32-47).
FLAG_SETTINGS = frozenset({Setting.FLAGS_0, Setting.FLAGS_1, Setting.FLAGS_2})
MASTER_MULTI_LED_TIMEOUT = 1.0
# The interface sends a version frame about once per second when idle. Without
# any frame for this long the VE.Bus device is asleep or the interface unplugged.
IDLE_TIMEOUT = 5.0
# Number of attempts made for each request during initialisation.
INIT_ATTEMPTS = 3
# Frames kept from the long-frame session of the last setting write.
MAX_CAPTURED_FRAMES = 60

# Consecutive failed polls before the device is considered unreachable.
MAX_FAILED_POLLS = 3
# A value that could not be read keeps its last good reading through this
# many consecutive failures before it becomes unknown, so a single missed or
# garbled reply does not make entities flicker to "unknown".
MAX_STALE_READS = 2

RECONNECT_MIN_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0

# RAM variables read on every poll.
FAST_RAM_VARS: tuple[RamVar, ...] = (
    RamVar.INVERTER_POWER_1,
    RamVar.INVERTER_POWER_2,
    RamVar.OUTPUT_POWER,
)
# RAM variables and settings read round-robin, one group per poll.
SLOW_RAM_VARS: tuple[tuple[RamVar, ...], ...] = (
    (RamVar.U_BAT_RMS,),
    (RamVar.CHARGE_STATE,),
    (RamVar.BATTERY_TEMPERATURE,),
    (
        RamVar.VIRTUAL_SWITCH_POSITION,
        RamVar.IGNORE_AC_INPUT_STATE,
        RamVar.MULTI_FUNCTIONAL_RELAY_STATE,
    ),
)
SLOW_SETTINGS: tuple[Setting, ...] = (
    Setting.U_BAT_ABSORPTION,
    Setting.U_BAT_FLOAT,
    Setting.I_BAT_BULK,
    Setting.I_MAINS_LIMIT_AC1,
    Setting.I_MAINS_LIMIT_AC2,
    Setting.BATTERY_CAPACITY,
    Setting.SOLAR_WIND_PRIORITY_VOLTAGE,
    Setting.U_INV_SETPOINT,
    Setting.ABSORPTION_DURATION,
    Setting.CHARGE_CHARACTERISTIC,
    Setting.U_BAT_LOW_LIMIT,
    Setting.U_BAT_LOW_HYSTERESIS,
)
# Flag settings, kept as raw values.
SLOW_RAW_SETTINGS: tuple[Setting, ...] = (Setting.FLAGS_0, Setting.FLAGS_2)
SETTING_INFO_IDS: tuple[Setting, ...] = (*SLOW_RAW_SETTINGS, *SLOW_SETTINGS)
RAM_VARS: tuple[RamVar, ...] = (
    *INFO_FRAME_VARS,
    *FAST_RAM_VARS,
    *itertools.chain.from_iterable(SLOW_RAM_VARS),
)
# RAM variables read from every unit of a multi-unit system, in groups of three.
UNIT_RAM_VARS: tuple[tuple[RamVar, ...], ...] = (
    (RamVar.U_MAINS_RMS, RamVar.I_MAINS_RMS, RamVar.U_INVERTER_RMS),
    (RamVar.I_INVERTER_RMS, RamVar.U_BAT, RamVar.I_BAT),
    FAST_RAM_VARS,
)
# RAM variables replacing the info frames on devices that do not send them.
INFO_RAM_VARS: tuple[tuple[RamVar, ...], ...] = (
    (RamVar.U_MAINS_RMS, RamVar.I_MAINS_RMS, RamVar.U_INVERTER_RMS),
    (RamVar.I_INVERTER_RMS, RamVar.U_BAT, RamVar.I_BAT),
    (RamVar.INVERTER_PERIOD, RamVar.MAINS_PERIOD),
)
# VE.Bus addresses are 0..31. A scan stops after this many missing addresses
# in a row (section 7.2).
MAX_ADDRESS = 0x1F
SCAN_MISSES = 3
# The MultiPlus-II reports the inverter current as unsigned but sends negative
# values while charging, so it is always decoded as signed.
# Temperatures can be below zero, whatever the device reports.
FORCE_SIGNED_RAM_VARS = frozenset({RamVar.I_INVERTER_RMS, RamVar.BATTERY_TEMPERATURE})
# Undocumented RAM variables: a device that doesn't answer for them still works.
OPTIONAL_RAM_VARS = frozenset({RamVar.BATTERY_TEMPERATURE})
# 'S' data that selects Winmon mode 1 (short frames) without changing the
# remote panel state: absolute limit format and do not send the panel state.
S_MODE1_DATA = (
    0x00,
    0x00,
    0x00,
    0x01,
    S_FLAG_ABSOLUTE_LIMIT | S_FLAG_DONT_SEND,
    0x00,
    S_FLAGS_EXT0_WINMON_MODE1,
)
# Switch states sent back to the interface to keep its panel state: on,
# charger only, inverter only (never off).
PANEL_STATES_KEPT = (1, 2, 3)


def _mode1_data(panel: bytes | None) -> tuple[int, ...]:
    """Return 'S' data selecting Winmon mode 1 that keeps the panel state.

    An 'S' with switch state 0 makes the MK3 forget the panel state it holds
    ('D' then reports 04 00 00; seen on MK3 1170216 after every setting
    write). So the state read with 'D' is sent back, as the switch to long
    frames does. The device doesn't get it either way (flag 0x10).
    """
    if panel is not None and len(panel) >= 3 and panel[0] in PANEL_STATES_KEPT:
        return (panel[0], panel[1], panel[2], *S_MODE1_DATA[3:])
    return S_MODE1_DATA


# Errors ignored while closing the connection.
CLOSE_ERRORS: tuple[type[BaseException], ...] = (
    *CONNECTION_ERRORS,
    asyncio.CancelledError,
)


class VeBusError(Exception):
    """Base class for errors raised by the client."""


class VeBusConnectionError(VeBusError):
    """The interface is not connected or the connection was lost."""


class VeBusTimeoutError(VeBusError):
    """The interface or the VE.Bus device did not reply in time."""


class VeBusNotSupportedError(VeBusError):
    """The device does not support the requested command or value."""


class VeBusBusyError(VeBusError):
    """Raised when a request is refused because it would delay others."""


class VeBusWriteError(VeBusError):
    """The device did not accept a setting change."""


@dataclass(slots=True)
class ClientStatistics:
    """Counters exposed through diagnostics."""

    frames_received: int = 0
    frames_sent: int = 0
    # Requests that expect a reply; ``timeouts`` of them got none.
    requests: int = 0
    unsolicited_frames: int = 0
    late_replies: int = 0
    timeouts: int = 0
    connects: int = 0
    connection_errors: int = 0
    boot_frames: int = 0
    last_frames: deque[str] = field(default_factory=lambda: deque(maxlen=20))


@dataclass(slots=True)
class _Waiter:
    predicate: Callable[[Frame], bool]
    future: asyncio.Future[Frame]


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """Information gathered while initialising the interface."""

    mk3_version: int | None
    firmware: FirmwareVersion | None
    phases: tuple[int, ...]
    units: tuple[int, ...] = (0,)


class VeBusClient:
    """Talks to one VE.Bus device through an MK2/MK3 interface.

    All requests are serialised with a lock, so callers may issue commands
    concurrently with the polling loop.
    """

    def __init__(
        self,
        url: str,
        *,
        address: int = 0,
        opener: Opener | None = None,
        request_timeout: float | None = None,
    ) -> None:
        """Initialize the client."""
        self.url = url
        self.address = address
        self._opener = opener
        self._request_timeout = request_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._decoder = FrameDecoder()
        self._waiters: list[_Waiter] = []
        self._lock = asyncio.Lock()
        self._tags = itertools.cycle(CMD_WINMON_TAGGED)
        # Tags whose request timed out, kept out of use until their late reply
        # arrives or LATE_REPLY_WINDOW has passed, so that a late reply can't
        # be taken for the answer to a newer request with the same tag.
        self._late_tags: dict[int, float] = {}
        self._last_rx = 0.0
        self._readdress = False
        self._long_frames = False
        # While True, long-frame sessions (setting writes, saving, reading
        # setting ranges) are refused: they hold the bus and would delay a
        # time-critical write such as the ESS setpoint refresh.
        self.long_frames_blocked = False
        self._connection_lost = False
        self.stats = ClientStatistics()
        self.mk3_version: int | None = None
        self.firmware: FirmwareVersion | None = None
        self.phases: tuple[int, ...] = (1,)
        self.ram_var_info: dict[int, RamVarInfo | None] = {}
        self.setting_info: dict[int, SettingInfo | None] = {}
        self.interface_flags_supported = True
        self._interface_flag_failures = 0
        self.state = VeBusState()
        self._slow_queue: deque[tuple[str, tuple[int, ...]]] = deque()
        # Addresses of all units; just the home address for a single unit.
        self.units: tuple[int, ...] = (address,)
        self.unit_firmware: dict[int, FirmwareVersion | None] = {}
        self._unit_queue: deque[int] = deque()
        # Consecutive failed reads per value (see MAX_STALE_READS).
        self._read_failures: dict[str, int] = {}
        # False when the device does not answer info frames ('F' 0..4).
        self.info_frames = True
        # RAM ID of the ESS assistant record by address, if installed.
        self.ess_records: dict[int, int] = {}
        # Time of the last persistent (EEPROM) write per setting.
        self._persistent_writes: dict[int, float] = {}
        # Settings changed in RAM only since the last restart or save.
        self.unsaved_settings: set[int] = set()
        # What ReadSetting reports, learnt from RAM-only writes: "ram", or
        # "eeprom" (the stored value, seen on a MultiPlus-II, firmware 556);
        # None until a write shows it. The device is the only source: nothing
        # here is kept across connections.
        self.readsetting_reports: str | None = None
        # RAM values the device acknowledged (0x88) while ReadSetting reports
        # the stored value. Used until the device restarts or they are saved.
        self.ram_values: dict[int, int] = {}
        # Stored (EEPROM) values, known while ReadSetting reports them.
        self.stored_raw: dict[int, int] = {}
        self.remote_state_supported = True
        self._remote_state_failures = 0
        # The panel state read with 'D' at the start of the last long-frame
        # session, sent back when returning to mode 1.
        self._held_panel: bytes | None = None
        # Changes made while a poll runs, which its result must not undo.
        self._stored_since_poll: set[int] = set()
        self._config_since_poll = False
        # The last setting write: reply, read back and the frames of its
        # long-frame session, for diagnostics.
        self.last_write: dict[str, Any] | None = None
        # The last permanent (EEPROM) writes, for diagnostics.
        self.eeprom_writes: deque[dict[str, Any]] = deque(maxlen=MAX_EEPROM_LOG)
        self._capture: list[str] | None = None

    # ------------------------------------------------------------------
    # Connection handling

    @property
    def connected(self) -> bool:
        """Return True while the serial connection is open."""
        return self._writer is not None and not self._connection_lost

    @property
    def idle(self) -> bool:
        """Return True if nothing has been received for a while."""
        return time.monotonic() - self._last_rx > IDLE_TIMEOUT

    async def connect(self) -> None:
        """Open the serial connection and start reading."""
        if self._writer is not None:
            return
        try:
            opener = self._opener or transport.open_serial
            self._reader, self._writer = await opener(self.url)
        except CONNECTION_ERRORS as err:
            self.stats.connection_errors += 1
            raise VeBusConnectionError(f"Cannot open {self.url}: {err}") from err
        self.stats.connects += 1
        self._connection_lost = False
        self._decoder.reset()
        self.readsetting_reports = None
        self.ram_values.clear()
        self.stored_raw.clear()
        # The device may have restarted while disconnected, and the values to
        # save were RAM values only the device knew: nothing can be saved.
        self.unsaved_settings.clear()
        self._last_rx = time.monotonic()
        self._reader_task = asyncio.create_task(
            self._read_loop(), name=f"vebus reader {self.url}"
        )

    async def close(self) -> None:
        """Close the connection."""
        task, self._reader_task = self._reader_task, None
        writer, self._writer = self._writer, None
        self._reader = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if writer is not None:
            writer.close()
            with contextlib.suppress(*CLOSE_ERRORS):
                await writer.wait_closed()
        self._fail_waiters(VeBusConnectionError("Connection closed"))

    async def _read_loop(self) -> None:
        assert self._reader is not None
        reader = self._reader
        try:
            while True:
                data = await reader.read(256)
                if not data:
                    raise EOFError("Serial port closed")
                self._last_rx = time.monotonic()
                for frame in self._decoder.feed(data):
                    self._dispatch(frame)
        except asyncio.CancelledError:
            raise
        except CONNECTION_ERRORS as err:
            _LOGGER.debug("Connection to %s lost: %s", self.url, err)
            self.stats.connection_errors += 1
        except Exception:
            _LOGGER.exception("Unexpected error reading from %s", self.url)
        self._connection_lost = True
        self._fail_waiters(VeBusConnectionError("Connection lost"))

    def _dispatch(self, frame: Frame) -> None:
        self.stats.frames_received += 1
        self.stats.last_frames.append("<" + frame.to_bytes().hex(" "))
        if self._capture is not None and len(self._capture) < MAX_CAPTURED_FRAMES:
            self._capture.append("<" + frame.to_bytes().hex(" "))
        if frame.is_mk and frame.command == CMD_VERSION and len(frame.data) >= 4:
            self.mk3_version = int.from_bytes(frame.data[0:4], "little")
        elif frame.marker == MARKER_BOOT:
            # A VE.Bus device restarted, the address must be selected again.
            # Its RAM settings were reset to the stored configuration.
            self.stats.boot_frames += 1
            self._readdress = True
            self._forget_ram_changes()
        for waiter in self._waiters:
            if waiter.future.done():
                continue
            try:
                matched = waiter.predicate(frame)
            except IndexError:
                matched = False
            if matched:
                waiter.future.set_result(frame)
                return
        if frame.is_mk and frame.command in self._late_tags:
            # The late reply to a request that timed out: dropped, and its tag
            # can be used again.
            del self._late_tags[frame.command]
            self.stats.late_replies += 1
            return
        if not (frame.is_mk and frame.command == CMD_VERSION):
            self.stats.unsolicited_frames += 1

    def _fail_waiters(self, err: Exception) -> None:
        for waiter in self._waiters:
            if not waiter.future.done():
                waiter.future.set_exception(err)

    # ------------------------------------------------------------------
    # Request primitives

    async def _send(self, frame: bytes) -> None:
        if self._writer is None or self._connection_lost:
            raise VeBusConnectionError("Not connected")
        self.stats.frames_sent += 1
        self.stats.last_frames.append(">" + frame.hex(" "))
        if self._capture is not None and len(self._capture) < MAX_CAPTURED_FRAMES:
            self._capture.append(">" + frame.hex(" "))
        try:
            self._writer.write(frame)
            await self._writer.drain()
        except CONNECTION_ERRORS as err:
            self._connection_lost = True
            raise VeBusConnectionError(f"Write failed: {err}") from err

    async def _request(
        self,
        frame: bytes,
        predicate: Callable[[Frame], bool] | None,
        timeout: float | None = None,
    ) -> Frame | None:
        """Send a frame and wait for the matching reply.

        Must be called with the lock held. A ``predicate`` of None sends the
        frame without waiting for a reply.
        """
        if predicate is None:
            await self._send(frame)
            return None
        loop = asyncio.get_running_loop()
        self.stats.requests += 1
        waiter = _Waiter(predicate, loop.create_future())
        self._waiters.append(waiter)
        try:
            await self._send(frame)
            async with asyncio.timeout(
                timeout or self._request_timeout or REQUEST_TIMEOUT
            ):
                return await waiter.future
        except TimeoutError as err:
            self.stats.timeouts += 1
            raise VeBusTimeoutError(f"No reply to {frame.hex(' ')}") from err
        finally:
            self._waiters.remove(waiter)

    async def _command(
        self,
        command: int,
        data: Iterable[int] = b"",
        predicate: Callable[[Frame], bool] | None = None,
        timeout: float | None = None,
    ) -> Frame | None:
        async with self._lock:
            await self._prepare()
            return await self._request(encode_frame(command, data), predicate, timeout)

    async def _prepare(self) -> None:
        """Restore short frames and the address before a request (lock held)."""
        if self._long_frames:
            await self._request(
                encode_frame(CMD_STATE, _mode1_data(self._held_panel)),
                _mk_reply(CMD_STATE),
            )
            self._long_frames = False
        await self._ensure_address()

    async def _ensure_address(self) -> None:
        if not self._readdress:
            return
        await self._request(
            encode_frame(CMD_ADDRESS, [A_ACTION_SET, self.address]),
            _mk_reply(CMD_ADDRESS),
        )
        # Only once the interface has confirmed it: until then every request
        # tries again, so nothing goes to another unit by mistake.
        self._readdress = False

    async def _winmon(self, command: WinmonCommand, *args: int) -> bytes:
        """Send a tagged Winmon command and return the reply after the tag."""
        async with self._lock:
            await self._prepare()
            return await self._winmon_locked(command, *args)

    def _next_tag(self) -> int:
        """Return the next Winmon tag that isn't waiting for a late reply."""
        now = time.monotonic()
        for _ in CMD_WINMON_TAGGED:
            tag = next(self._tags)
            until = self._late_tags.get(tag)
            if until is None or now >= until:
                self._late_tags.pop(tag, None)
                return tag
        # Every tag waits for a late reply: use the oldest one anyway.
        tag = min(self._late_tags, key=self._late_tags.__getitem__)
        del self._late_tags[tag]
        return tag

    async def _tagged_request(self, tag: int, frame: bytes) -> Frame:
        """Send a tagged Winmon frame and wait for its reply (lock held)."""
        try:
            reply = await self._request(frame, _mk_reply(tag))
        except VeBusTimeoutError:
            self._late_tags[tag] = time.monotonic() + LATE_REPLY_WINDOW
            raise
        assert reply is not None
        return reply

    async def _winmon_locked(self, command: WinmonCommand, *args: int) -> bytes:
        """Like _winmon, for callers that already hold the lock."""
        tag = self._next_tag()
        reply = await self._tagged_request(tag, encode_frame(tag, [command, *args]))
        data = reply.data
        if data and data[0] == WinmonReply.UNKNOWN_COMMAND:
            raise VeBusNotSupportedError(f"Command {command.name} not supported")
        return data

    # ------------------------------------------------------------------
    # Commands

    async def get_version(self) -> int:
        """Return the firmware version of the interface ('V')."""
        frame = await self._command(CMD_VERSION, b"", _mk_reply(CMD_VERSION, 4))
        assert frame is not None
        self.mk3_version = int.from_bytes(frame.data[0:4], "little")
        return self.mk3_version

    async def set_address(self, address: int) -> None:
        """Select the VE.Bus device all further commands are sent to ('A')."""
        async with self._lock:
            await self._request(
                encode_frame(CMD_ADDRESS, [A_ACTION_SET, address]),
                _mk_reply(CMD_ADDRESS),
            )
            self._readdress = False
        self.address = address

    async def set_winmon_mode1(self) -> None:
        """Reset the interface to Winmon mode 1 without changing the remote state.

        Other tools such as VictronConnect may leave the interface in mode 2.
        Flags 0x90 = absolute current limit format and do not send panel state.
        The panel state the interface holds is sent back (see ``_mode1_data``).
        """
        panel: bytes | None = None
        with contextlib.suppress(VeBusTimeoutError):
            panel = bytes((await self.read_panel_state_raw())[0:3])
        await self._command(CMD_STATE, _mode1_data(panel), _mk_reply(CMD_STATE))

    async def set_remote_panel_state(
        self, mode: Mode, current_limit: float | None = None
    ) -> None:
        """Set the remote panel switch state and input current limit ('S').

        A ``current_limit`` of None leaves the current limit unchanged.
        """
        switch_state = MODE_TO_SWITCH_STATE[Mode(mode)]
        if current_limit is None:
            limit = S_LIMIT_IGNORE
        else:
            limit = max(0, min(round(current_limit * 10), S_LIMIT_IGNORE - 1))
        await self._command(
            CMD_STATE,
            [switch_state, limit & 0xFF, limit >> 8, 0x01, S_FLAG_ABSOLUTE_LIMIT],
            _mk_reply(CMD_STATE),
        )
        # A poll that read the panel state before this must not report it:
        # unknown until it is read again.
        self.state = replace(self.state, remote_current_limit=None)
        self._config_since_poll = True

    async def set_interface_flags(self, flags: InterfaceFlag) -> int:
        """Set the MK3 interface flags ('H'), e.g. to keep the device awake."""
        frame = await self._command(
            CMD_INTERFACE, [int(flags)], _mk_reply(CMD_INTERFACE, 1)
        )
        assert frame is not None
        return frame.data[0]

    async def read_panel_state_raw(self) -> bytes:
        """Return the data of the interface's 'D' reply."""
        frame = await self._command(
            CMD_INTERFACE_STATE, b"", _mk_reply(CMD_INTERFACE_STATE, 3)
        )
        assert frame is not None
        return bytes(frame.data)

    async def read_panel_state(self) -> tuple[int, int]:
        """Read the remote panel state the interface holds ('D').

        Returns the switch state and the raw current limit. This is the last
        panel state sent to the interface, not a value read from the device:
        until one is sent the MK3 reports 04 00 00 (see ``_panel_limit``).
        """
        data = await self.read_panel_state_raw()
        return data[0], data[1] | data[2] << 8

    async def read_led(self) -> LedInfo:
        """Read the LED status ('L')."""
        frame = await self._command(CMD_LED, b"", _mk_reply(CMD_LED, 2))
        assert frame is not None
        return decode_led(frame)

    async def read_dc_info(self) -> DcInfo:
        """Read the DC info frame ('F' 0)."""
        frame = await self._command(
            CMD_SPECIAL, [F_DC_INFO], lambda f: info_frame_phase(f) == 0
        )
        assert frame is not None
        return decode_dc_info(frame, self.ram_var_info)

    async def read_ac_info(self, phase: int) -> AcInfo:
        """Read the AC info frame of a phase ('F' 1..4)."""
        if not 1 <= phase <= 4:
            raise ValueError("phase must be 1..4")
        frame = await self._command(
            CMD_SPECIAL, [phase], lambda f: info_frame_phase(f) == phase
        )
        assert frame is not None
        return decode_ac_info(frame, self.ram_var_info)

    async def read_config(self) -> ConfigInfo:
        """Read the MasterMultiLED frame ('F' 5): current limits and switch state."""
        frame = await self._command(
            CMD_SPECIAL,
            [F_MASTER_MULTI_LED],
            lambda f: f.marker == MARKER_MASTER_MULTI_LED,
            MASTER_MULTI_LED_TIMEOUT,
        )
        assert frame is not None
        return decode_master_multi_led(frame)

    async def read_firmware(self) -> FirmwareVersion:
        """Read the firmware version of the VE.Bus device."""
        low = await self._winmon(WinmonCommand.SEND_SOFTWARE_VERSION_PART0, 0, 0)
        high = await self._winmon(WinmonCommand.SEND_SOFTWARE_VERSION_PART1, 0, 0)
        if (
            len(low) < 3
            or len(high) < 3
            or low[0] != WinmonReply.SOFTWARE_VERSION_PART0
            or high[0] != WinmonReply.SOFTWARE_VERSION_PART1
        ):
            raise VeBusNotSupportedError("Firmware version not available")
        raw = (
            int.from_bytes(low[1:3], "little")
            | int.from_bytes(high[1:3], "little") << 16
        )
        return FirmwareVersion(raw)

    async def read_device_state(self) -> DeviceStateInfo:
        """Read the device state and charger sub state."""
        reply = await self._winmon(WinmonCommand.GET_SET_DEVICE_STATE, 0, 0)
        return decode_device_state(reply)

    async def get_ram_var_info(self, var: int) -> RamVarInfo | None:
        """Read the scaling of a RAM variable, None if unsupported."""
        reply = await self._winmon(WinmonCommand.GET_RAM_VAR_INFO, var & 0xFF, var >> 8)
        info = decode_ram_var_info(reply)
        if info is not None and var in FORCE_SIGNED_RAM_VARS and info.bit is None:
            info = replace(info, signed=True)
        return info

    async def get_setting_info(self, setting: int) -> SettingInfo | None:
        """Read the scaling of a setting, None if unsupported."""
        reply = await self._winmon(
            WinmonCommand.GET_SETTING_INFO, setting & 0xFF, setting >> 8
        )
        return decode_setting_info(reply)

    async def read_ram_vars(self, variables: Iterable[int]) -> dict[int, float | None]:
        """Read up to three RAM variables in one request and decode them."""
        async with self._lock:
            await self._prepare()
            return await self._read_ram_vars_locked(variables)

    async def _read_ram_vars_locked(
        self, variables: Iterable[int]
    ) -> dict[int, float | None]:
        ids = list(variables)
        if not 1 <= len(ids) <= 3:
            raise ValueError("between 1 and 3 variables can be read at once")
        # A single ID is sent as a 16-bit value, which every firmware understands.
        args = [ids[0], 0] if len(ids) == 1 else ids
        reply = await self._winmon_locked(WinmonCommand.READ_RAM_VAR, *args)
        result: dict[int, float | None] = {}
        for var, raw in zip(ids, decode_ram_values(reply, len(ids)), strict=True):
            info = self.ram_var_info.get(var)
            result[var] = (
                info.decode(raw) if info is not None and raw is not None else None
            )
        return result

    async def read_setting_raw(self, setting: int) -> int | None:
        """Read the raw 16-bit value of a setting, None if unsupported.

        For a setting changed in RAM whose ReadSetting reports the stored
        value, the RAM value is returned (see ``ram_values``).
        """
        reply = await self._winmon(
            WinmonCommand.READ_SETTING, setting & 0xFF, setting >> 8
        )
        raw = _setting_value(reply)
        if raw is not None and self.readsetting_reports == "eeprom":
            self.stored_raw[setting] = raw
        return self.ram_values.get(setting, raw)

    async def _read_setting_locked(self, setting: int) -> int | None:
        """Read the value in effect of a setting to write it back (lock held).

        The value is read twice and must be the same both times: it is the
        base of a flag change or of a permanent write, and a reply corrupted
        or meant for another request must not end up in the EEPROM.
        """
        if setting in self.ram_values:
            return self.ram_values[setting]
        first = _setting_value(
            await self._winmon_locked(WinmonCommand.READ_SETTING, setting, 0)
        )
        second = _setting_value(
            await self._winmon_locked(WinmonCommand.READ_SETTING, setting, 0)
        )
        if first != second:
            raise VeBusWriteError(
                f"Setting {setting} read as {first} and then {second}; nothing"
                " was written"
            )
        return first

    def _forget_ram_changes(self) -> None:
        """RAM settings were reset to the stored configuration (restart)."""
        self.unsaved_settings.clear()
        self.ram_values.clear()

    def active_value_source(self, setting: int) -> str:
        """Where the value in effect of a setting comes from.

        "read": ReadSetting reports the RAM value. "acknowledged": the device
        acknowledged a RAM-only change that ReadSetting does not show.
        "stored": ReadSetting reports the stored value and RAM can't be read.
        "unverified": no write has shown yet which of the two it reports.

        The configured input current limit is not derived from the limit in
        effect: that worked in some readings on a MultiPlus-II and not in
        others (1.1.10).
        """
        if setting in self.ram_values:
            return "acknowledged"
        if self.readsetting_reports == "ram":
            return "read"
        if self.readsetting_reports == "eeprom":
            return "stored"
        return "unverified"

    async def read_setting(self, setting: int) -> float | None:
        """Read a setting and decode it, None if unsupported."""
        info = self.setting_info.get(setting)
        if info is None:
            return None
        raw = await self.read_setting_raw(setting)
        return None if raw is None else info.decode(raw)

    # ------------------------------------------------------------------
    # Long frames (Winmon mode 2): RAM-only setting writes

    @contextlib.asynccontextmanager
    async def _long_frame_session(self) -> AsyncIterator[None]:
        """Switch the interface to long frames for the duration of the block.

        WriteViaID (0x37) and the long form of GetSettingInfo are Winmon
        mode 2 only. The current remote panel state is read with 'D' and sent
        back unchanged. Afterwards mode 1 is restored; if that fails it is
        retried before the next request. Holds the lock for the whole block,
        so polling pauses meanwhile. Refused while ``long_frames_blocked``.
        """
        if self.long_frames_blocked:
            raise VeBusBusyError(
                "Settings can't be changed while ESS external control is on"
            )
        async with self._lock:
            # Keep the frames of the session for diagnostics (see last_write).
            self._capture = []
            await self._prepare()
            reply = await self._request(
                encode_frame(CMD_INTERFACE_STATE), _mk_reply(CMD_INTERFACE_STATE, 3)
            )
            assert reply is not None
            self._held_panel = bytes(reply.data[0:3])
            self._long_frames = True
            # The held state is sent back (flag 0x10: not to the device), but
            # never "off": the same rule as returning to mode 1.
            panel = _mode1_data(self._held_panel)[0:3]
            await self._request(
                encode_frame(CMD_STATE, [*panel, *S_LONG_FRAMES_TAIL]),
                _mk_reply(CMD_STATE),
            )
            try:
                yield
            finally:
                for _ in range(2):
                    try:
                        await self._request(
                            encode_frame(CMD_STATE, _mode1_data(self._held_panel)),
                            _mk_reply(CMD_STATE),
                        )
                    except VeBusError:
                        continue
                    self._long_frames = False
                    break
                else:
                    _LOGGER.warning(
                        "Could not switch the interface back to short frames"
                    )
                self._capture = None

    def _require_firmware(self, minimum: int, feature: str) -> None:
        version = self.firmware.version if self.firmware else None
        if version is None or version < minimum:
            raise VeBusNotSupportedError(
                f"{feature} needs device firmware {minimum} or later"
                f" (device reports {version if version is not None else 'unknown'})"
            )

    def missing_ranges(self, settings: Iterable[int]) -> list[int]:
        """Return the settings the device has but whose range isn't known."""
        return [
            setting
            for setting in settings
            if (info := self.setting_info.get(setting)) is not None
            and (info.minimum is None or info.maximum is None)
        ]

    async def complete_setting_info(
        self,
        settings: Iterable[int],
        *,
        warn: bool = True,
        attempts: int = INIT_ATTEMPTS,
    ) -> list[int]:
        """Re-read setting info in long-frame mode where mode 1 gave no range.

        The Winmon mode 1 reply can be cut short before the minimum and
        maximum, which writable settings need. Every setting is tried
        `attempts` times, and so is the long-frame session. A retry in the
        background uses one attempt, so it holds the bus only briefly.
        Returns the settings whose range is now known.
        """
        missing = self.missing_ranges(settings)
        if not missing:
            return []
        completed: list[int] = []
        for attempt in range(1, attempts + 1):
            try:
                async with self._long_frame_session():
                    for setting in list(missing):
                        if await self._read_range_locked(setting, attempts):
                            missing.remove(setting)
                            completed.append(setting)
            except VeBusTimeoutError as err:
                # Switching to long frames failed; try the session again.
                _LOGGER.debug("Long-frame session failed (%s): %s", attempt, err)
                continue
            break
        if missing and warn:
            _LOGGER.warning(
                "The range of settings %s could not be read; they can't be"
                " changed yet. The integration keeps trying",
                ", ".join(str(setting) for setting in missing),
            )
        return completed

    async def _read_range_locked(self, setting: int, attempts: int) -> bool:
        """Read one setting's info in long-frame mode (lock held).

        Returns True once minimum and maximum are known. Only a "setting not
        supported" reply ends the attempts early; anything else (no reply, a
        reply cut short or one meant for another request) is tried again.
        """
        for _ in range(attempts):
            try:
                reply = await self._winmon_locked(
                    WinmonCommand.GET_SETTING_INFO, setting & 0xFF, setting >> 8
                )
            except VeBusNotSupportedError as err:
                _LOGGER.debug("Setting info %s not available: %s", setting, err)
                return False
            except VeBusTimeoutError as err:
                _LOGGER.debug("Setting info %s: %s", setting, err)
                continue
            if reply and reply[0] == WinmonReply.SETTING_NOT_SUPPORTED:
                return False
            try:
                info = decode_setting_info(reply, long_form=True)
            except DecodeError as err:
                _LOGGER.debug("Setting info %s: %s", setting, err)
                continue
            if info is None:
                _LOGGER.debug(
                    "Setting info %s: unexpected reply %s", setting, reply.hex()
                )
                continue
            self.setting_info[setting] = info
            if info.minimum is not None and info.maximum is not None:
                return True
        return False

    def _log_eeprom_write(self, record: dict[str, Any]) -> None:
        self.eeprom_writes.append(
            {key: record[key] for key in ("time", "setting", "value", "result")}
        )

    def _check_stored_range(self, setting: int, raw: int) -> None:
        """Refuse a permanent write outside the range the device reports.

        Flag settings are exempt: their maximum is the mask of the bits that
        may be changed, and other bits are kept as they are.
        """
        if setting in FLAG_SETTINGS:
            return
        info = self.setting_info.get(setting)
        if info is None or info.minimum is None or info.maximum is None:
            raise VeBusWriteError(
                f"The range of setting {setting} isn't known; nothing was stored"
            )
        if not info.minimum <= raw <= info.maximum:
            raise VeBusWriteError(
                f"Setting {setting} value {raw} is outside {info.minimum}"
                f"..{info.maximum}; nothing was stored"
            )

    def _check_persistent_rate(self, setting: int) -> None:
        last = self._persistent_writes.get(setting)
        if last is not None and time.monotonic() - last < MIN_PERSISTENT_WRITE_INTERVAL:
            raise VeBusWriteError(
                f"Setting {setting} was stored permanently less than"
                f" {MIN_PERSISTENT_WRITE_INTERVAL // 60} minutes ago; wait to"
                " protect the EEPROM"
            )

    async def _write_setting_locked(
        self, setting: int, raw: int, *, persistent: bool = False
    ) -> int:
        """Write a setting and verify it by reading it back (lock held).

        By default only the RAM copy changes. With ``persistent`` the value
        is also stored in the EEPROM, which survives a restart but has a
        limited number of write cycles.
        """
        if not 0 <= setting <= 0xFF:
            raise ValueError("WriteViaID only addresses settings 0..255")
        if not 0 <= raw <= 0xFFFF:
            raise ValueError("Setting values are 16 bit")
        if persistent:
            self._check_stored_range(setting, raw)
        flags = WRITE_VIA_ID_SETTING | (0 if persistent else WRITE_VIA_ID_RAM_ONLY)
        where = "RAM and EEPROM" if persistent else "RAM only"
        record: dict[str, Any] = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "setting": setting,
            "value": raw,
            "flags": f"0x{flags:02x} ({where})",
            "reply": None,
            "readback": None,
            "result": None,
            "frames": self._capture if self._capture is not None else [],
        }
        self.last_write = record
        before: int | None = None
        if not persistent and self.readsetting_reports is None:
            # Needed to learn what ReadSetting reports.
            before = _setting_value(
                await self._winmon_locked(WinmonCommand.READ_SETTING, setting, 0)
            )
        try:
            reply = await self._winmon_locked(
                WinmonCommand.WRITE_VIA_ID, flags, setting, raw & 0xFF, raw >> 8
            )
        except VeBusTimeoutError:
            # Not every device acknowledges; the read back decides.
            reply = b""
        except VeBusNotSupportedError:
            record["reply"] = _describe_write_reply(
                bytes([WinmonReply.UNKNOWN_COMMAND])
            )
            record["result"] = "not supported"
            raise
        record["reply"] = _describe_write_reply(reply)
        if reply and reply[0] == WinmonReply.ACCESS_LEVEL_REQUIRED:
            record["result"] = "access level required"
            raise VeBusWriteError(f"Setting {setting} needs a higher access level")
        readback = _setting_value(
            await self._winmon_locked(WinmonCommand.READ_SETTING, setting, 0)
        )
        record["readback"] = readback
        if readback == raw:
            record["result"] = "ok"
            self.ram_values.pop(setting, None)
            if persistent or self.readsetting_reports == "eeprom":
                # The stored value equals the value written.
                self.stored_raw[setting] = raw
            if (
                not persistent
                and self.readsetting_reports is None
                and before is not None
                and before != raw
            ):
                # The read back changed with a RAM-only write: it shows RAM.
                self.readsetting_reports = "ram"
        elif (
            not persistent
            and reply
            and reply[0] == WinmonReply.WRITE_SETTING_OK
            and readback is not None
        ):
            # Some devices answer ReadSetting with the stored (EEPROM) value.
            # The RAM-only write was acknowledged, so the RAM value is used
            # from now on (verified on a MultiPlus-II: the charger followed a
            # lower charge current while ReadSetting kept the stored value).
            record["result"] = "ok (read back shows the stored value)"
            self.readsetting_reports = "eeprom"
            self.ram_values[setting] = raw
            self.stored_raw[setting] = readback
        else:
            record["result"] = "read back differs"
            if persistent:
                # It may have reached the EEPROM all the same.
                self._log_eeprom_write(record)
            raise VeBusWriteError(
                f"Setting {setting} reads back {readback} after writing {raw} "
                f"(WriteViaID reply: {record['reply']}; flags {record['flags']})"
            )
        if persistent:
            self._persistent_writes[setting] = time.monotonic()
            self.unsaved_settings.discard(setting)
            self._log_eeprom_write(record)
        elif self.readsetting_reports == "eeprom" and setting not in self.ram_values:
            # RAM was set to the stored value: nothing to save.
            self.unsaved_settings.discard(setting)
        else:
            self.unsaved_settings.add(setting)
        self._store_setting(setting, raw)
        return raw

    def _store_setting(self, setting: int, raw: int) -> None:
        settings_raw = dict(self.state.settings_raw)
        settings = dict(self.state.settings)
        if setting in SLOW_RAW_SETTINGS:
            settings_raw[setting] = raw
        info = self.setting_info.get(setting)
        if info is not None and setting in SLOW_SETTINGS:
            settings[setting] = info.decode(raw)
        self.state = replace(self.state, settings=settings, settings_raw=settings_raw)
        self._stored_since_poll.add(setting)

    async def write_setting(
        self, setting: int, value: float, *, persistent: bool = False
    ) -> float:
        """Change a setting, in RAM only unless ``persistent``.

        A RAM-only change is lost when the device restarts. A persistent
        change is also stored in the EEPROM and is rate limited. The value is
        checked against the range the device reports. Returns the value read
        back from the device.
        """
        self._require_firmware(MIN_FIRMWARE_RAM_ONLY_WRITE, "Changing settings")
        if persistent:
            self._check_persistent_rate(setting)
        info = self.setting_info.get(setting)
        if info is None or info.minimum is None or info.maximum is None:
            raise VeBusNotSupportedError(f"Range of setting {setting} is unknown")
        raw = info.encode(value)
        if not info.minimum <= raw <= info.maximum:
            raise ValueError(
                f"{value} is outside {info.decode(info.minimum)}"
                f"..{info.decode(info.maximum)}"
            )
        async with self._long_frame_session():
            raw = await self._write_setting_locked(setting, raw, persistent=persistent)
        return info.decode(raw)

    async def set_setting_flag(
        self, setting: int, flag: int, enabled: bool, *, persistent: bool = False
    ) -> int:
        """Set or clear bits of a flag setting (read-modify-write).

        RAM only unless ``persistent`` (see :meth:`write_setting`).

        Bits that the device reports as unsupported are refused (the maximum
        of a flag setting is the mask of its supported bits) and never
        changed: they keep the stored value if it is known, else the value
        read. Returns the new raw value.
        """
        self._require_firmware(MIN_FIRMWARE_RAM_ONLY_WRITE, "Changing settings")
        if persistent:
            self._check_persistent_rate(setting)
        info = self.setting_info.get(setting)
        if info is not None and info.maximum is not None and flag & ~info.maximum:
            raise VeBusNotSupportedError(
                f"Setting {setting} does not support bits 0x{flag:04x}"
            )
        async with self._long_frame_session():
            current = await self._read_setting_locked(setting)
            if current is None:
                raise VeBusNotSupportedError(f"Setting {setting} cannot be read")
            # Plain integers: inverting an IntFlag only covers its own
            # members' bits, which dropped bit 15 up to 1.1.8.
            bits = int(flag)
            new = current | bits if enabled else current & ~bits & 0xFFFF
            mask = info.maximum if info is not None else None
            stored = self.stored_raw.get(setting)
            if mask is not None and stored is not None:
                new = (new & mask) | (stored & ~mask & 0xFFFF)
            if new == current and not persistent:
                self._store_setting(setting, current)
                return current
            return await self._write_setting_locked(setting, new, persistent=persistent)

    async def restart_device(self) -> None:
        """Restart all VE.Bus devices ('F' 8 with long address 0).

        The relays open while the devices restart, so the AC outputs lose
        power for several seconds. The device does not reply; the polling
        loop reconnects once it is back.
        """
        await self._command(CMD_SPECIAL, [F_RESET, 0, 0, 0, 0], None)
        self._readdress = True
        # RAM settings return to the stored configuration.
        self._forget_ram_changes()

    async def save_settings(self) -> list[int]:
        """Store the settings changed in RAM permanently (EEPROM).

        Each changed setting is read and written back with the persistent
        flag. Where the stored value is known to equal the RAM value nothing
        is written. Returns the settings that were saved. The EEPROM rate
        limit applies to each of them, and is checked before anything is
        written.
        """
        self._require_firmware(MIN_FIRMWARE_RAM_ONLY_WRITE, "Saving settings")
        if self.readsetting_reports == "eeprom":
            for setting in list(self.unsaved_settings):
                ram = self.ram_values.get(setting)
                if ram is None or ram == self.stored_raw.get(setting):
                    self.unsaved_settings.discard(setting)
                    self.ram_values.pop(setting, None)
        settings = sorted(self.unsaved_settings)
        for setting in settings:
            self._check_persistent_rate(setting)
        saved: list[int] = []
        async with self._long_frame_session():
            for setting in settings:
                raw = await self._read_setting_locked(setting)
                if raw is None:
                    raise VeBusNotSupportedError(f"Setting {setting} cannot be read")
                await self._write_setting_locked(setting, raw, persistent=True)
                saved.append(setting)
        return saved

    async def force_charge_state(self, state: ForceChargeState) -> DeviceStateInfo:
        """Force the charger into equalise, absorption or float."""
        self._require_firmware(MIN_FIRMWARE_FORCE_CHARGE, "Forcing a charge state")
        reply = await self._winmon(WinmonCommand.GET_SET_DEVICE_STATE, int(state), 0)
        info = decode_device_state(reply)
        self.state = replace(self.state, device_state=info)
        return info

    # ------------------------------------------------------------------
    # Multi-unit systems

    @contextlib.asynccontextmanager
    async def _at_address(self, address: int) -> AsyncIterator[None]:
        """Talk to another unit for the duration of the block (lock held).

        The home address is selected again afterwards.
        """
        async with self._lock:
            await self._prepare()
            if address == self.address:
                yield
                return
            try:
                await self._request(
                    encode_frame(CMD_ADDRESS, [A_ACTION_SET, address]),
                    _mk_reply(CMD_ADDRESS),
                )
                yield
            finally:
                try:
                    await self._request(
                        encode_frame(CMD_ADDRESS, [A_ACTION_SET, self.address]),
                        _mk_reply(CMD_ADDRESS),
                    )
                except VeBusError:
                    self._readdress = True

    async def _read_firmware_locked(self) -> FirmwareVersion | None:
        low = await self._winmon_locked(WinmonCommand.SEND_SOFTWARE_VERSION_PART0, 0, 0)
        high = await self._winmon_locked(
            WinmonCommand.SEND_SOFTWARE_VERSION_PART1, 0, 0
        )
        if (
            len(low) < 3
            or len(high) < 3
            or low[0] != WinmonReply.SOFTWARE_VERSION_PART0
            or high[0] != WinmonReply.SOFTWARE_VERSION_PART1
        ):
            return None
        return FirmwareVersion(
            int.from_bytes(low[1:3], "little")
            | int.from_bytes(high[1:3], "little") << 16
        )

    async def scan_units(self) -> tuple[int, ...]:
        """Find all units on the VE.Bus (section 7.2).

        Every address is asked for its firmware version; the scan stops after
        three addresses in a row do not answer.
        """
        found = [self.address]
        self.unit_firmware = {self.address: self.firmware}
        misses = 0
        for address in range(MAX_ADDRESS + 1):
            if address == self.address:
                continue
            try:
                async with self._at_address(address):
                    firmware = await self._read_firmware_locked()
            except VeBusTimeoutError:
                misses += 1
                if misses >= SCAN_MISSES:
                    break
                continue
            except VeBusNotSupportedError:
                firmware = None
            misses = 0
            found.append(address)
            self.unit_firmware[address] = firmware
        return tuple(sorted(found))

    async def read_unit(self, address: int) -> UnitState:
        """Read the values of one unit of a multi-unit system."""
        unit = UnitState(address, firmware=self.unit_firmware.get(address))
        async with self._at_address(address):
            for group in UNIT_RAM_VARS:
                unit.ram.update(await self._read_ram_vars_locked(group))
            try:
                unit.device_state = decode_device_state(
                    await self._winmon_locked(WinmonCommand.GET_SET_DEVICE_STATE, 0, 0)
                )
            except VeBusNotSupportedError, DecodeError:
                unit.device_state = None
        return unit

    # ------------------------------------------------------------------
    # ESS assistant (ESS wiki section 3.6)

    async def _read_ram_raw_locked(self, ram_id: int) -> int | None:
        """Read the raw 16-bit value of one RAM ID (lock held)."""
        reply = await self._winmon_locked(WinmonCommand.READ_RAM_VAR, ram_id & 0xFF, 0)
        if len(reply) < 3 or reply[0] != WinmonReply.READ_RAM_OK:
            return None
        return int.from_bytes(reply[1:3], "little")

    async def _write_ram_raw_locked(self, ram_id: int, value: int) -> None:
        """Write a RAM variable: WriteRAMVar (no reply) then WriteData (lock held)."""
        tag = self._next_tag()
        await self._request(
            encode_frame(
                tag, [WinmonCommand.WRITE_RAM_VAR, ram_id & 0xFF, ram_id >> 8]
            ),
            None,
        )
        reply = await self._tagged_request(
            tag,
            encode_frame(
                tag, [WinmonCommand.WRITE_DATA, value & 0xFF, (value >> 8) & 0xFF]
            ),
        )
        if not reply.data or reply.data[0] != WinmonReply.WRITE_RAM_OK:
            raise VeBusWriteError(
                f"RAM {ram_id} write not acknowledged ({reply.data.hex(' ')})"
            )
        # WriteRAMVar has no reply: if it was lost, the value went to the
        # previous target. Read it back.
        readback = await self._read_ram_raw_locked(ram_id)
        if readback != value & 0xFFFF:
            raise VeBusWriteError(
                f"RAM {ram_id} reads back {readback} after writing {value & 0xFFFF}"
            )

    async def find_ess(self, addresses: Iterable[int]) -> dict[int, int]:
        """Find the ESS assistant record at each address.

        The assistant RAM records are walked from RAM ID 128 until the ESS
        record (assistant id 5) or the end marker (0) is found.
        """
        found: dict[int, int] = {}
        for address in addresses:
            async with self._at_address(address):
                ram_id = ASSISTANT_RAM_START
                while ram_id < ASSISTANT_RAM_END:
                    value = await self._read_ram_raw_locked(ram_id)
                    if not value:
                        break
                    if value >> 4 == ASSISTANT_ID_ESS:
                        found[address] = ram_id
                        break
                    ram_id += 1 + (value & 0x0F)
        self.ess_records = found
        return found

    def _ess_record(self, address: int) -> int:
        record = self.ess_records.get(address)
        if record is None:
            raise VeBusNotSupportedError(f"No ESS assistant at address {address}")
        return record

    async def read_ess_header(self, address: int) -> int | None:
        """Read the ID/size word of the ESS record: ``(id << 4) | words``."""
        record = self._ess_record(address)
        async with self._at_address(address):
            return await self._read_ram_raw_locked(record)

    async def read_ess(self, address: int) -> EssState:
        """Read the setpoint and flags of the ESS assistant at an address."""
        record = self._ess_record(address)
        async with self._at_address(address):
            setpoint = await self._read_ram_raw_locked(record + ESS_SETPOINT_OFFSET)
            flags = await self._read_ram_raw_locked(record + ESS_FLAGS_OFFSET)
        if setpoint is not None and setpoint >= 0x8000:
            setpoint -= 0x10000
        return EssState(
            setpoint=setpoint,
            disable_charge=None if flags is None else bool(flags & ESS_DISABLE_CHARGE),
            disable_feed_in=None
            if flags is None
            else bool(flags & ESS_DISABLE_FEED_IN),
        )

    async def write_ess_setpoint(self, address: int, watts: int) -> None:
        """Write the ESS AC input power setpoint (MK3 sign: negative = import).

        The ESS assistant falls back to its own control when the setpoint is
        not refreshed for a while, so callers must write it periodically.
        """
        record = self._ess_record(address)
        watts = max(-0x8000, min(int(watts), 0x7FFF))
        async with self._at_address(address):
            await self._write_ram_raw_locked(record + ESS_SETPOINT_OFFSET, watts)

    async def write_ess_flags(
        self,
        address: int,
        *,
        disable_charge: bool | None = None,
        disable_feed_in: bool | None = None,
    ) -> EssState:
        """Change the ESS disable charge / disable feed-in flags."""
        record = self._ess_record(address)
        async with self._at_address(address):
            flags = await self._read_ram_raw_locked(record + ESS_FLAGS_OFFSET)
            if flags is None:
                # Writing from 0 would clear the other flag.
                raise VeBusWriteError("The ESS flags could not be read")
            if disable_charge is not None:
                flags = (
                    (flags | ESS_DISABLE_CHARGE)
                    if disable_charge
                    else (flags & ~ESS_DISABLE_CHARGE)
                )
            if disable_feed_in is not None:
                flags = (
                    (flags | ESS_DISABLE_FEED_IN)
                    if disable_feed_in
                    else (flags & ~ESS_DISABLE_FEED_IN)
                )
            await self._write_ram_raw_locked(record + ESS_FLAGS_OFFSET, flags)
        state = await self.read_ess(address)
        self.state = replace(self.state, ess={**self.state.ess, address: state})
        return state

    # ------------------------------------------------------------------
    # Battery Operational Limits (section 6.4)

    @property
    def supports_battery_limits(self) -> bool:
        """Return True if device and interface firmware support BOL."""
        return (
            self.firmware is not None
            and self.firmware.version >= MIN_FIRMWARE_BOL
            and self.mk3_version is not None
            and self.mk3_version % 1000 >= MIN_MK3_FIRMWARE_BOL
        )

    async def send_battery_limits(self, limits: BatteryLimits) -> BatteryLimits:
        """Send Battery Operational Limits and return the device's reply.

        Warning: the first frame starts the BOL engine of the Multi, which
        then runs until the Multi is reset. If no limits are received for 5
        minutes the Multi stops charging AND inverting.
        """
        if not self.supports_battery_limits:
            raise VeBusNotSupportedError(
                "Battery operational limits need device firmware 415"
                " and MK3 firmware 203"
            )

        def word(value: float, size: int) -> list[int]:
            raw = max(0, min(round(value), (1 << (8 * size)) - 1))
            return list(raw.to_bytes(size, "little"))

        data = [
            F_BATTERY_OPERATIONAL_LIMITS,
            0x0F,  # all four limits present
            *word(limits.charge_voltage * 100, 2),
            *word(limits.charge_current * 10, 3),
            *word(limits.discharge_voltage * 100, 2),
            *word(limits.discharge_current * 10, 3),
        ]
        frame = await self._command(
            CMD_SPECIAL, data, lambda f: f.marker == MARKER_BOL and len(f.payload) >= 11
        )
        assert frame is not None
        d = frame.payload
        reply = BatteryLimits(
            charge_voltage=int.from_bytes(d[1:3], "little") / 100,
            charge_current=int.from_bytes(d[3:6], "little") / 10,
            discharge_voltage=int.from_bytes(d[6:8], "little") / 100,
            discharge_current=int.from_bytes(d[8:11], "little") / 10,
            timeout=bool(d[0] & 0x80),
        )
        self.state = replace(self.state, battery_limits=reply)
        return reply

    # ------------------------------------------------------------------
    # Devices without info frames

    async def read_info_from_ram(self) -> tuple[DcInfo, AcInfo]:
        """Build the DC and AC info from RAM variables.

        Used for devices that do not answer the 'F' info frames, such as the
        Phoenix/Compact inverters (j9brown/victron-mk3-hass issue #11).
        """
        values: dict[int, float | None] = {}
        for group in INFO_RAM_VARS:
            values.update(await self.read_ram_vars(group))

        def required(var: RamVar) -> float:
            value = values.get(var)
            if value is None:
                raise DecodeError(f"RAM variable {var.name} not available")
            return value

        # A value that was not read is unknown, not 0 (1.1.12).
        battery_current = values.get(RamVar.I_BAT)
        dc = DcInfo(
            voltage=required(RamVar.U_BAT),
            inverter_current=(
                None if battery_current is None else max(-battery_current, 0.0)
            ),
            charger_current=(
                None if battery_current is None else max(battery_current, 0.0)
            ),
            inverter_frequency=_frequency(values.get(RamVar.INVERTER_PERIOD)),
        )
        ac = AcInfo(
            phase=1,
            phase_count=1,
            mains_voltage=values.get(RamVar.U_MAINS_RMS),
            mains_current=values.get(RamVar.I_MAINS_RMS),
            inverter_voltage=required(RamVar.U_INVERTER_RMS),
            inverter_current=values.get(RamVar.I_INVERTER_RMS),
            mains_frequency=_frequency(values.get(RamVar.MAINS_PERIOD)),
            device_state=None,
            raw_device_state=0xFF,
        )
        return dc, ac

    # ------------------------------------------------------------------
    # High level operations

    async def initialize(self) -> DeviceIdentity:
        """Prepare the interface and learn about the connected device.

        Raises VeBusTimeoutError if the device does not respond, e.g. because
        it is asleep.
        """
        await _retry(self.get_version)
        await _retry(self.set_winmon_mode1)
        await _retry(functools.partial(self.set_address, self.address))

        for var in RAM_VARS:
            if var in self.ram_var_info:
                continue
            try:
                self.ram_var_info[var] = await _retry(
                    functools.partial(self.get_ram_var_info, var)
                )
            except VeBusTimeoutError, DecodeError:
                if var not in OPTIONAL_RAM_VARS:
                    raise
                self.ram_var_info[var] = None
        missing = [v.name for v in INFO_FRAME_VARS if self.ram_var_info.get(v) is None]
        if missing:
            raise VeBusNotSupportedError(f"Device does not describe {missing}")

        for setting in SETTING_INFO_IDS:
            if setting not in self.setting_info:
                try:
                    self.setting_info[setting] = await _retry(
                        functools.partial(self.get_setting_info, setting)
                    )
                except VeBusTimeoutError, VeBusNotSupportedError, DecodeError:
                    self.setting_info[setting] = None

        try:
            self.firmware = await _retry(self.read_firmware)
        except VeBusTimeoutError, VeBusNotSupportedError:
            _LOGGER.debug("Device did not report its firmware version")

        try:
            await _retry(self.read_dc_info)
        except VeBusTimeoutError:
            # Some devices only answer Winmon commands; use RAM variables.
            await self.read_info_from_ram()
            _LOGGER.info("Device does not send info frames, reading RAM variables")
            self.info_frames = False
            self.phases = (1,)
        else:
            self.info_frames = True
            phases = [1]
            await _retry(lambda: self.read_ac_info(1))
            for phase in (2, 3, 4):
                try:
                    await self.read_ac_info(phase)
                except VeBusTimeoutError:
                    break
                phases.append(phase)
            self.phases = tuple(phases)

        self.units = await self.scan_units()
        self._unit_queue.clear()
        if len(self.units) > 1:
            _LOGGER.info("Found VE.Bus units at addresses %s", self.units)

        # The ESS assistant runs on each phase master: addresses 0, 1, 2 for
        # L1, L2, L3 (ESS wiki section 3.6.4).
        masters = [a for a in self.units if a < len(self.phases)]
        try:
            await self.find_ess(masters)
        except (VeBusTimeoutError, VeBusNotSupportedError) as err:
            _LOGGER.debug("Looking for the ESS assistant failed: %s", err)
            self.ess_records = {}
        if self.ess_records:
            _LOGGER.info("Found ESS assistant records %s", self.ess_records)

        # Read everything once so the state is complete from the start.
        self._slow_queue.clear()
        self.state = VeBusState(
            mk3_version=self.mk3_version,
            firmware=self.firmware,
            phases=self.phases,
            info_frames=self.info_frames,
        )
        await self.poll(full=True)
        return DeviceIdentity(self.mk3_version, self.firmware, self.phases, self.units)

    def _refill_slow_queue(self) -> None:
        for group in SLOW_RAM_VARS:
            # Only variables the device describes: one it doesn't know fails
            # the whole request (RAM 10 made 11 and 12 unknown up to 1.1.12).
            supported = tuple(v for v in group if self.ram_var_info.get(v) is not None)
            if supported:
                self._slow_queue.append(("ram", supported))
        for setting in SLOW_SETTINGS:
            if self.setting_info.get(setting) is not None:
                self._slow_queue.append(("setting", (setting,)))
        for setting in SLOW_RAW_SETTINGS:
            self._slow_queue.append(("setting_raw", (setting,)))
        for address in self.ess_records:
            self._slow_queue.append(("ess", (address,)))

    async def poll(
        self, *, full: bool = False, interface_flags: InterfaceFlag | None = None
    ) -> VeBusState:
        """Read the current state of the device.

        Fast changing values are read on every call, slower ones round-robin.
        With ``full`` every value is read. Raises VeBusTimeoutError if the
        essential DC and AC frames cannot be read.
        """
        self._stored_since_poll.clear()
        self._config_since_poll = False
        state = replace(
            self.state,
            ac=dict(self.state.ac),
            ram=dict(self.state.ram),
            settings=dict(self.state.settings),
            settings_raw=dict(self.state.settings_raw),
            units=dict(self.state.units),
            ess=dict(self.state.ess),
            mk3_version=self.mk3_version,
            firmware=self.firmware,
            phases=self.phases,
            info_frames=self.info_frames,
        )

        if self.info_frames:
            state.dc = await self.read_dc_info()
        else:
            state.dc, state.ac[1] = await self.read_info_from_ram()

        if interface_flags is not None and self.interface_flags_supported:
            try:
                state.interface_flags = await self.set_interface_flags(interface_flags)
                self._interface_flag_failures = 0
            except VeBusTimeoutError:
                # The device answered the DC request, so the interface itself
                # does not know the command (an MK2 rather than an MK3).
                self._interface_flag_failures += 1
                if self._interface_flag_failures >= MAX_FAILED_POLLS:
                    _LOGGER.info(
                        "Interface does not support the 'H' command (not an MK3?)"
                    )
                    self.interface_flags_supported = False
        if self.info_frames:
            for phase in self.phases:
                state.ac[phase] = await self.read_ac_info(phase)

        optional_reads: list[tuple[str, Callable[[], Awaitable[object]]]] = [
            ("leds", self.read_led),
            ("config", self.read_config),
            ("device_state", self.read_device_state),
        ]
        for attr, func in optional_reads:
            try:
                setattr(state, attr, await func())
                self._read_ok(attr)
            except (VeBusTimeoutError, VeBusNotSupportedError, DecodeError) as err:
                _LOGGER.debug("Reading %s failed: %s", attr, err)
                if self._read_failed(attr):
                    setattr(state, attr, None)

        await self._poll_remote_limit(state)

        try:
            state.ram.update(await self.read_ram_vars(FAST_RAM_VARS))
            self._read_ok("power")
        except (VeBusTimeoutError, VeBusNotSupportedError) as err:
            _LOGGER.debug("Reading power failed: %s", err)
            if self._read_failed("power"):
                for var in FAST_RAM_VARS:
                    state.ram[var] = None

        if full:
            self._slow_queue.clear()
            self._refill_slow_queue()
            items = list(self._slow_queue)
            self._slow_queue.clear()
        else:
            if not self._slow_queue:
                self._refill_slow_queue()
            items = [self._slow_queue.popleft()] if self._slow_queue else []
        for kind, ids in items:
            key = f"{kind}_{'_'.join(str(i) for i in ids)}"
            try:
                if kind == "ram":
                    state.ram.update(await self.read_ram_vars(ids))
                elif kind == "ess":
                    state.ess[ids[0]] = await self.read_ess(ids[0])
                elif kind == "setting_raw":
                    state.settings_raw[ids[0]] = await self.read_setting_raw(ids[0])
                else:
                    state.settings[ids[0]] = await self.read_setting(ids[0])
                self._read_ok(key)
            except (VeBusTimeoutError, VeBusNotSupportedError) as err:
                _LOGGER.debug("Reading %s %s failed: %s", kind, ids, err)
                if self._read_failed(key):
                    # A slow value is read once per round; after a few failed
                    # rounds it is shown as unknown rather than kept (1.1.12).
                    self._expire_slow(state, kind, ids)

        if len(self.units) > 1:
            if full:
                addresses = list(self.units)
            else:
                if not self._unit_queue:
                    self._unit_queue.extend(self.units)
                addresses = [self._unit_queue.popleft()]
            for address in addresses:
                key = f"unit_{address}"
                try:
                    state.units[address] = await self.read_unit(address)
                    self._read_ok(key)
                except (VeBusTimeoutError, VeBusNotSupportedError, DecodeError) as err:
                    _LOGGER.debug("Reading unit %s failed: %s", address, err)
                    if self._read_failed(key) or address not in state.units:
                        state.units[address] = UnitState(
                            address, firmware=self.unit_firmware.get(address)
                        )

        # A write or refresh during the poll is newer than what it read.
        for setting in self._stored_since_poll:
            if setting in self.state.settings:
                state.settings[setting] = self.state.settings[setting]
            if setting in self.state.settings_raw:
                state.settings_raw[setting] = self.state.settings_raw[setting]
        if self._config_since_poll:
            state.config = self.state.config
            state.remote_current_limit = self.state.remote_current_limit
        state.timestamp = time.monotonic()
        self.state = state
        return state

    @property
    def checksum_errors(self) -> int:
        """Return the number of bytes skipped to resynchronise the stream."""
        return self._decoder.checksum_errors

    @staticmethod
    def _expire_slow(state: VeBusState, kind: str, ids: tuple[int, ...]) -> None:
        """Forget a slow value whose last good read is too old."""
        if kind == "ram":
            for var in ids:
                state.ram[var] = None
        elif kind == "ess":
            state.ess.pop(ids[0], None)
        elif kind == "setting_raw":
            state.settings_raw[ids[0]] = None
        else:
            state.settings[ids[0]] = None

    def _read_ok(self, key: str) -> None:
        self._read_failures.pop(key, None)

    def _read_failed(self, key: str) -> bool:
        """Count a failed read; True once the last good value is too old."""
        failures = self._read_failures.get(key, 0) + 1
        self._read_failures[key] = failures
        return failures > MAX_STALE_READS

    async def refresh_config(self) -> VeBusState:
        """Re-read the MasterMultiLED frame, e.g. after changing the mode."""
        config = await self.read_config()
        state = replace(self.state, config=config, settings=dict(self.state.settings))
        await self._poll_remote_limit(state)
        self.state = state
        self._config_since_poll = True
        return self.state

    async def _poll_remote_limit(self, state: VeBusState) -> None:
        """Read the remote panel limit, unless the interface can't."""
        if not self.remote_state_supported:
            return
        try:
            switch_state, limit = await self.read_panel_state()
        except VeBusTimeoutError:
            self._remote_state_failures += 1
            if self._remote_state_failures >= MAX_FAILED_POLLS:
                _LOGGER.info("Interface does not report the remote panel state")
                self.remote_state_supported = False
            if self._read_failed("remote_current_limit"):
                state.remote_current_limit = None
            return
        self._remote_state_failures = 0
        self._read_ok("remote_current_limit")
        state.remote_current_limit = _panel_limit(state.config, switch_state, limit)

    async def run(
        self,
        on_state: Callable[[VeBusState], None],
        on_unavailable: Callable[[Exception], None],
        *,
        interval: float = 2.0,
        interface_flags: Callable[[], InterfaceFlag | None] = lambda: None,
        initialized: bool = False,
        before_poll: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """Connect, poll and reconnect forever (until cancelled).

        Pass ``initialized`` if :meth:`initialize` already succeeded on the
        current connection.
        """
        delay = RECONNECT_MIN_DELAY
        while True:
            try:
                if not (initialized and self.connected):
                    await self.connect()
                    await self.initialize()
                initialized = False
                delay = RECONNECT_MIN_DELAY
                failures = 0
                while True:
                    started = time.monotonic()
                    if before_poll is not None:
                        try:
                            await before_poll()
                        except VeBusConnectionError:
                            raise
                        except VeBusError as err:
                            _LOGGER.warning("Periodic write failed: %s", err)
                    try:
                        state = await self.poll(interface_flags=interface_flags())
                    except (VeBusTimeoutError, DecodeError) as err:
                        failures += 1
                        if failures >= MAX_FAILED_POLLS:
                            raise VeBusTimeoutError(
                                "Device stopped responding"
                                + (" (asleep?)" if self.idle else "")
                            ) from err
                    else:
                        failures = 0
                        on_state(state)
                    elapsed = time.monotonic() - started
                    await asyncio.sleep(max(0.0, interval - elapsed))
            except asyncio.CancelledError:
                await self.close()
                raise
            except (VeBusError, DecodeError) as err:
                on_unavailable(err)
                if isinstance(err, VeBusConnectionError) or self._connection_lost:
                    await self.close()
            except Exception as err:
                _LOGGER.exception("Unexpected error communicating with %s", self.url)
                on_unavailable(err)
                await self.close()
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_DELAY)


def _mk_reply(command: int, min_data: int = 0) -> Callable[[Frame], bool]:
    """Return a predicate matching an interface reply to ``command``."""

    def predicate(frame: Frame) -> bool:
        return frame.is_mk and frame.command == command and len(frame.data) >= min_data

    return predicate


async def _retry[T](
    func: Callable[[], Awaitable[T]], attempts: int = INIT_ATTEMPTS
) -> T:
    """Retry a request a few times on timeout."""
    for attempt in range(1, attempts + 1):
        try:
            return await func()
        except VeBusTimeoutError:
            if attempt == attempts:
                raise
    raise AssertionError("unreachable")


def _setting_value(reply: bytes) -> int | None:
    """Return the value of a ReadSetting reply, None if unsupported."""
    if len(reply) < 3 or reply[0] != WinmonReply.READ_SETTING_OK:
        return None
    return int.from_bytes(reply[1:3], "little")


def _frequency(period: float | None) -> float | None:
    """Convert a decoded period RAM variable (in units of 0.1 s) to Hz."""
    if not period or period <= 0:
        return None
    return round(10.0 / period, 2)


SWITCH_STATE_TO_MODE = {state: mode for mode, state in MODE_TO_SWITCH_STATE.items()}


def _panel_limit(
    config: ConfigInfo | None, switch_state: int, limit: int
) -> float | None:
    """Return the remote panel limit from a 'D' reply, None if unknown.

    'D' reports the panel state last sent to the interface. After the MK3 is
    opened it reports 04 00 00 (off, 0 A) until one is sent, while the device
    keeps running (seen on MK3 1170216). So the reply only counts if its
    switch state is the remote mode the device reports, and "off, 0 A" never
    counts.
    """
    if config is None or limit >= S_LIMIT_IGNORE:
        return None
    try:
        mode = SWITCH_STATE_TO_MODE[SwitchState(switch_state)]
    except ValueError:
        return None
    if mode != config.remote_mode:
        return None
    if mode == Mode.OFF and limit == 0:
        return None
    return limit / 10


def _describe_write_reply(reply: bytes) -> str:
    """Describe the reply to WriteViaID (section 7.3.11)."""
    if not reply:
        return "no reply"
    names: dict[int, str] = {
        WinmonReply.UNKNOWN_COMMAND: "command not supported",
        WinmonReply.WRITE_RAM_OK: "RAM variable written",
        WinmonReply.WRITE_SETTING_OK: "setting written",
        WinmonReply.ACCESS_LEVEL_REQUIRED: "access level required",
    }
    name = names.get(reply[0], "unexpected")
    return f"0x{reply[0]:02x} {name}"
