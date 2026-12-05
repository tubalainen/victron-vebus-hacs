#!/usr/bin/env python3
"""Command line tool to talk to a VE.Bus device through an MK3-USB interface.

Uses the protocol package of the integration without Home Assistant, so the
connection, the decoding and the sign conventions can be checked directly on
the hardware.

    pip install serialx
    python tools/vebus_cli.py info    /dev/serial/by-id/usb-VictronEnergy_MK3-USB_Interface_...
    python tools/vebus_cli.py monitor /dev/serial/by-id/... --interval 2
    python tools/vebus_cli.py sniff   /dev/serial/by-id/...
    python tools/vebus_cli.py set-mode /dev/serial/by-id/... on --limit 16 --yes

Stop Home Assistant (or disable the integration) first: the port can only be
opened by one program at a time.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import json
from pathlib import Path
import sys

# Import the protocol package directly, without the Home Assistant integration.
sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "custom_components" / "victron_vebus"),
)

from vebus import (
    ForceChargeState,
    Mode,
    RamVar,
    Setting,
    SettingFlag,
    VeBusClient,
    VeBusError,
)
from vebus.frame import FrameDecoder
from vebus.models import VeBusState
from vebus.transport import open_serial


def _print_state(state: VeBusState) -> None:
    dc, ac, cfg = state.dc, state.ac, state.config
    ram, settings = state.ram, state.settings
    lines = []
    if dc:
        lines.append(
            f"DC   {dc.voltage:6.2f} V  charger {dc.charger_current:6.1f} A  "
            f"inverter {dc.inverter_current:6.1f} A  net {dc.battery_current:+6.1f} A  "
            f"inverter freq {dc.inverter_frequency} Hz"
        )
    for phase, info in sorted(ac.items()):
        lines.append(
            f"L{phase}   in {info.mains_voltage:6.1f} V {info.mains_current:+6.2f} A "
            f"{info.mains_frequency} Hz | out {info.inverter_voltage:6.1f} V "
            f"{info.inverter_current:+6.2f} A | state {info.device_state} "
            f"(raw {info.raw_device_state}, phases {info.phase_count})"
        )
    lines.append(
        f"Power  RAM14 (battery) {ram.get(RamVar.INVERTER_POWER_1)} W  "
        f"RAM15 (AC in, negated in HA) {ram.get(RamVar.INVERTER_POWER_2)} W  "
        f"RAM16 (AC out) {ram.get(RamVar.OUTPUT_POWER)} W"
    )
    if state.device_state:
        lines.append(
            f"State  {state.device_state.state} / {state.device_state.charge_state} "
            f"(raw {state.device_state.raw_state}/{state.device_state.raw_sub_state})"
        )
    if state.leds:
        lines.append(f"LEDs   on={state.leds.on!r} blink={state.leds.blink!r}")
    if cfg:
        lines.append(
            f"Config mode {cfg.mode} remote {cfg.remote_mode} front {cfg.front_switch_mode} "
            f"limit {cfg.actual_current_limit} A ({cfg.minimum_current_limit}-"
            f"{cfg.maximum_current_limit}) inputs {cfg.num_ac_inputs} "
            f"switch register 0x{(cfg.switch_register or 0):02x}"
        )
    lines.append(
        f"SoC {ram.get(RamVar.CHARGE_STATE)}  ripple {ram.get(RamVar.U_BAT_RMS)} V  "
        f"relay {ram.get(RamVar.MULTI_FUNCTIONAL_RELAY_STATE)}  "
        f"ignore AC {ram.get(RamVar.IGNORE_AC_INPUT_STATE)}"
    )
    lines.append(
        "Settings " + ", ".join(f"{Setting(k).name}={v}" for k, v in settings.items())
    )
    print("\n".join(lines))
    print("-" * 78)


async def _connect(port: str) -> VeBusClient:
    client = VeBusClient(port)
    await client.connect()
    await client.initialize()
    return client


async def cmd_info(args: argparse.Namespace) -> None:
    client = await _connect(args.port)
    try:
        print(f"MK3 version: {client.mk3_version}")
        print(f"Firmware:    {client.firmware}")
        print(f"Phases:      {client.phases}")
        print(f"Info frames: {client.info_frames}")
        print(f"Units:       {client.units}")
        for address, firmware in sorted(client.unit_firmware.items()):
            print(f"  unit {address}: firmware {firmware}")
        print(f"ESS records: {client.ess_records or 'no ESS assistant found'}")
        print(f"Battery operational limits supported: {client.supports_battery_limits}")
        print("RAM variable info:")
        for var, info in sorted(client.ram_var_info.items()):
            print(f"  {var:3d} {RamVar(var).name:30s} {info}")
        print("Setting info:")
        for setting, info in sorted(client.setting_info.items()):
            print(f"  {setting:3d} {Setting(setting).name:30s} {info}")
        print()
        _print_state(client.state)
        if args.json:
            print(json.dumps(asdict(client.state), indent=2, default=str))
    finally:
        await client.close()


async def cmd_monitor(args: argparse.Namespace) -> None:
    client = VeBusClient(args.port)

    def on_error(err: Exception) -> None:
        print(f"Unavailable: {err}", file=sys.stderr)

    await client.run(_print_state, on_error, interval=args.interval)


async def cmd_sniff(args: argparse.Namespace) -> None:
    reader, writer = await open_serial(args.port)
    decoder = FrameDecoder()
    try:
        while True:
            data = await reader.read(256)
            if not data:
                break
            for frame in decoder.feed(data):
                print(frame.to_bytes().hex(" "))
    finally:
        writer.close()


async def cmd_set_mode(args: argparse.Namespace) -> None:
    if not args.yes:
        sys.exit("This changes how the device operates; add --yes to confirm.")
    client = await _connect(args.port)
    try:
        await client.set_remote_panel_state(Mode(args.mode), args.limit)
        config = await client.read_config()
        print(
            f"Mode now {config.mode} (remote {config.remote_mode}), "
            f"limit {config.actual_current_limit} A"
        )
    finally:
        await client.close()


async def cmd_set_setting(args: argparse.Namespace) -> None:
    if not args.yes:
        sys.exit("This changes a device setting (RAM only); add --yes to confirm.")
    client = await _connect(args.port)
    try:
        await client.complete_setting_info([args.setting])
        before = await client.read_setting(args.setting)
        after = await client.write_setting(args.setting, args.value)
        print(
            f"Setting {args.setting}: {before} -> {after} (RAM only, lost on restart)"
        )
    finally:
        await client.close()


FLAGS = {
    "power-assist": (Setting.FLAGS_0, SettingFlag.ASSIST_ENABLED, False),
    "weak-ac": (Setting.FLAGS_0, SettingFlag.WEAK_AC_INPUT, False),
    "ups": (Setting.FLAGS_0, SettingFlag.DISABLE_WAVE_CHECK, True),
    "solar-wind-priority": (Setting.FLAGS_2, SettingFlag.SOLAR_WIND_PRIORITY, False),
}


async def cmd_set_flag(args: argparse.Namespace) -> None:
    if not args.yes:
        sys.exit("This changes a device setting (RAM only); add --yes to confirm.")
    setting, flag, inverted = FLAGS[args.flag]
    enable = args.state == "on"
    client = await _connect(args.port)
    try:
        raw = await client.set_setting_flag(setting, flag, enable != inverted)
        print(f"Setting {int(setting)} is now 0x{raw:04x} (RAM only, lost on restart)")
    finally:
        await client.close()


async def cmd_force(args: argparse.Namespace) -> None:
    if not args.yes:
        sys.exit("This changes the charge state; add --yes to confirm.")
    client = await _connect(args.port)
    try:
        info = await client.force_charge_state(ForceChargeState[args.state.upper()])
        print(f"Device state {info.state} / {info.charge_state}")
    finally:
        await client.close()


# Seconds between two writes of the setpoint, and between two readings.
ESS_INTERVAL = 5.0

_ON_OFF = {"on": True, "off": False}


def _flag(value: bool | None) -> str:
    return "?" if value is None else ("on" if value else "off")


async def _print_ess(client: VeBusClient, address: int, label: str) -> None:
    """Print the assistant's setpoint, its flags and the powers.

    AC in: positive = from the grid. Battery: positive = charging (the
    Multi's own DC side; a solar charger on the battery is not in it).
    """
    state = await client.read_ess(address)
    power = await client.read_ram_vars(
        (RamVar.INVERTER_POWER_2, RamVar.OUTPUT_POWER, RamVar.INVERTER_POWER_1)
    )
    ac_in = power.get(RamVar.INVERTER_POWER_2)
    setpoint = None if state.setpoint is None else -state.setpoint

    def watts(value: float | None) -> str:
        return "?" if value is None else f"{value:+.0f} W"

    print(
        f"{label}: assistant setpoint {watts(setpoint)}, AC in"
        f" {watts(None if ac_in is None else -ac_in)}, AC out"
        f" {watts(power.get(RamVar.OUTPUT_POWER))}, battery"
        f" {watts(power.get(RamVar.INVERTER_POWER_1))}, disable feed-in"
        f" {_flag(state.disable_feed_in)}, disable charge"
        f" {_flag(state.disable_charge)}"
    )


async def cmd_ess_status(args: argparse.Namespace) -> None:
    """Read the ESS assistant without writing anything."""
    client = await _connect(args.port)
    try:
        if args.address not in client.ess_records:
            sys.exit(f"No ESS assistant at address {args.address}")
        record = client.ess_records[args.address]
        header = await client.read_ess_header(args.address)
        if header is None:
            print(f"ESS record at RAM {record}: the ID/size word could not be read")
        else:
            print(
                f"ESS record at RAM {record}: ID/size word 0x{header:04X}"
                f" (assistant id {header >> 4}, {header & 0x0F} words)"
            )
        loop = asyncio.get_running_loop()
        start = loop.time()
        await _print_ess(client, args.address, "    0 s")
        while loop.time() - start < args.watch:
            await asyncio.sleep(ESS_INTERVAL)
            await _print_ess(client, args.address, f"{loop.time() - start:5.0f} s")
    finally:
        await client.close()


async def cmd_ess_setpoint(args: argparse.Namespace) -> None:
    """Hold a setpoint, then optionally write a release value and watch.

    Nothing is written at the end unless --release is given: 0 W is not a
    safe release value (the battery carries the whole load). --watch keeps
    reading without writing, to see what the assistant falls back to.
    """
    if not args.yes:
        sys.exit(
            "This controls how much power the Multi takes from the grid; add --yes."
        )
    client = await _connect(args.port)
    try:
        if args.address not in client.ess_records:
            sys.exit(f"No ESS assistant at address {args.address}")
        loop = asyncio.get_running_loop()
        # Home Assistant/GX sign (positive = import) -> MK3 sign.
        value = -round(args.watts)
        feed_in = _ON_OFF.get(args.disable_feed_in)
        charge = _ON_OFF.get(args.disable_charge)
        if feed_in is not None or charge is not None:
            # Before the setpoint, so the setpoint never acts on the old flags.
            state = await client.write_ess_flags(
                args.address, disable_charge=charge, disable_feed_in=feed_in
            )
            print(
                f"Flags written: disable feed-in {_flag(state.disable_feed_in)},"
                f" disable charge {_flag(state.disable_charge)}"
            )
        end = loop.time() + args.seconds
        while loop.time() < end:
            await client.write_ess_setpoint(args.address, value)
            await _print_ess(client, args.address, f"Holding {args.watts:+.0f} W")
            await asyncio.sleep(ESS_INTERVAL)
        written = False
        if args.then_hold:
            state = await client.write_ess_flags(
                args.address, disable_charge=False, disable_feed_in=True
            )
            print(
                f"Hold written once: disable feed-in {_flag(state.disable_feed_in)},"
                f" disable charge {_flag(state.disable_charge)}"
            )
            written = True
        if args.release is not None:
            await client.write_ess_setpoint(args.address, -round(args.release))
            print(f"Release setpoint {args.release:+.0f} W written once")
            written = True
        if not written:
            print("Stopped refreshing; nothing written")
        start = loop.time()
        while loop.time() - start < args.watch:
            await asyncio.sleep(ESS_INTERVAL)
            await _print_ess(client, args.address, f"{loop.time() - start:5.0f} s")
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    info = sub.add_parser("info", help="identify the device and read everything once")
    info.add_argument("port")
    info.add_argument("--json", action="store_true", help="also dump the state as JSON")
    info.set_defaults(func=cmd_info)
    monitor = sub.add_parser("monitor", help="poll continuously")
    monitor.add_argument("port")
    monitor.add_argument("--interval", type=float, default=2.0)
    monitor.set_defaults(func=cmd_monitor)
    sniff = sub.add_parser("sniff", help="print every frame received (no requests)")
    sniff.add_argument("port")
    sniff.set_defaults(func=cmd_sniff)
    set_mode = sub.add_parser("set-mode", help="set the remote panel mode")
    set_mode.add_argument("port")
    set_mode.add_argument("mode", choices=[m.value for m in Mode])
    set_mode.add_argument("--limit", type=float, help="AC input current limit in A")
    set_mode.add_argument("--yes", action="store_true")
    set_mode.set_defaults(func=cmd_set_mode)
    set_setting = sub.add_parser(
        "set-setting", help="change a numeric setting in RAM only, e.g. 3 27.0"
    )
    set_setting.add_argument("port")
    set_setting.add_argument("setting", type=int, help="setting id, e.g. 3 = float")
    set_setting.add_argument("value", type=float)
    set_setting.add_argument("--yes", action="store_true")
    set_setting.set_defaults(func=cmd_set_setting)
    set_flag = sub.add_parser("set-flag", help="switch a flag setting in RAM only")
    set_flag.add_argument("port")
    set_flag.add_argument("flag", choices=list(FLAGS))
    set_flag.add_argument("state", choices=["on", "off"])
    set_flag.add_argument("--yes", action="store_true")
    set_flag.set_defaults(func=cmd_set_flag)
    force = sub.add_parser("force", help="force a charge state")
    force.add_argument("port")
    force.add_argument("state", choices=["absorption", "float", "equalise"])
    force.add_argument("--yes", action="store_true")
    force.set_defaults(func=cmd_force)
    ess = sub.add_parser(
        "ess-setpoint",
        help="hold an ESS grid setpoint for a while (positive = import)",
    )
    ess.add_argument("port")
    ess.add_argument("watts", type=float)
    ess.add_argument("--seconds", type=float, default=60)
    ess.add_argument("--address", type=int, default=0, help="phase master (0..2)")
    ess.add_argument(
        "--release",
        type=float,
        help="write this setpoint once at the end (W, positive = import);"
        " default: write nothing",
    )
    ess.add_argument(
        "--watch",
        type=float,
        default=0,
        help="keep reading for this many seconds afterwards, without writing",
    )
    ess.add_argument(
        "--disable-feed-in",
        choices=list(_ON_OFF),
        help="write the assistant's disable feed-in flag first (on = the battery"
        " is not discharged); default: leave it as it is",
    )
    ess.add_argument(
        "--disable-charge",
        choices=list(_ON_OFF),
        help="write the assistant's disable charge flag first; default: leave it",
    )
    ess.add_argument(
        "--then-hold",
        action="store_true",
        help="at the end write disable feed-in on and disable charge off once,"
        " so the battery is not discharged afterwards",
    )
    ess.add_argument("--yes", action="store_true")
    ess.set_defaults(func=cmd_ess_setpoint)
    status = sub.add_parser(
        "ess-status",
        help="read the ESS assistant's record, setpoint, flags and the powers"
        " (writes nothing)",
    )
    status.add_argument("port")
    status.add_argument("--address", type=int, default=0, help="phase master (0..2)")
    status.add_argument(
        "--watch",
        type=float,
        default=0,
        help="keep reading for this many seconds",
    )
    status.set_defaults(func=cmd_ess_status)
    args = parser.parse_args()
    try:
        asyncio.run(args.func(args))
    except KeyboardInterrupt:
        pass
    except VeBusError as err:
        sys.exit(f"Error: {err}")


if __name__ == "__main__":
    main()
