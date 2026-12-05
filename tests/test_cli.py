"""Tests for the ESS commands of the command line tool."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import sys
from types import ModuleType

import pytest

from .vebus.simulator import FakeMK3, SimulatedMultiPlus

CLI_PATH = Path(__file__).resolve().parent.parent / "tools" / "vebus_cli.py"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the tool as a module, with short waits."""
    path = list(sys.path)
    spec = importlib.util.spec_from_file_location("vebus_cli", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The tool puts the integration's folder on the path; undo that here.
    monkeypatch.setattr(sys, "path", path)
    monkeypatch.setattr(module, "ESS_INTERVAL", 0.01)
    return module


def _device(*, ess: bool = True) -> SimulatedMultiPlus:
    device = SimulatedMultiPlus()
    if ess:
        device.enable_ess((0,))
    return device


def _connect_to(
    cli: ModuleType, monkeypatch: pytest.MonkeyPatch, device: SimulatedMultiPlus
) -> None:
    async def connect(port: str) -> object:
        client = cli.VeBusClient(port, opener=FakeMK3(device), request_timeout=0.05)
        await client.connect()
        await client.initialize()
        return client

    monkeypatch.setattr(cli, "_connect", connect)


def _setpoint_args(**kwargs: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "port": "/dev/fake",
        "watts": 50.0,
        "seconds": 0.03,
        "address": 0,
        "release": None,
        "watch": 0.0,
        "disable_feed_in": None,
        "disable_charge": None,
        "then_hold": False,
        "yes": True,
    }
    return argparse.Namespace(**{**values, **kwargs})


async def test_ess_status_writes_nothing(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The status command reads the record, the setpoint and the flags."""
    device = _device()
    device.assistant_ram[0][131] = -300  # MK3 sign: 300 W from the grid
    device.assistant_ram[0][132] = 0x02
    _connect_to(cli, monkeypatch, device)
    await cli.cmd_ess_status(
        argparse.Namespace(port="/dev/fake", address=0, watch=0.02)
    )
    out = capsys.readouterr().out
    assert "ESS record at RAM 130: ID/size word 0x0052" in out
    assert "(assistant id 5, 2 words)" in out
    assert "assistant setpoint +300 W" in out
    assert "disable feed-in on, disable charge off" in out
    assert device.ram_writes == []


async def test_ess_status_without_assistant(
    cli: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the assistant the command stops with a message."""
    _connect_to(cli, monkeypatch, _device(ess=False))
    with pytest.raises(SystemExit, match="No ESS assistant"):
        await cli.cmd_ess_status(
            argparse.Namespace(port="/dev/fake", address=0, watch=0)
        )


async def test_ess_setpoint_writes_the_flags_first(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Hold: the flag is written before the first setpoint."""
    device = _device()
    _connect_to(cli, monkeypatch, device)
    await cli.cmd_ess_setpoint(
        _setpoint_args(disable_feed_in="on", disable_charge="off")
    )
    assert device.ram_writes[0] == (0, 132, 0x02)
    assert device.ram_writes[1] == (0, 131, -50)
    assert {write[1] for write in device.ram_writes[1:]} == {131}
    out = capsys.readouterr().out
    assert "Flags written: disable feed-in on, disable charge off" in out
    assert "Stopped refreshing; nothing written" in out


async def test_ess_setpoint_leaves_the_flags_alone(
    cli: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a flag option only the setpoint is written."""
    device = _device()
    device.assistant_ram[0][132] = 0x01
    _connect_to(cli, monkeypatch, device)
    await cli.cmd_ess_setpoint(_setpoint_args(watts=300.0))
    assert device.ram_writes
    assert all(write == (0, 131, -300) for write in device.ram_writes)
    assert device.assistant_ram[0][132] == 0x01


async def test_ess_setpoint_then_hold(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """At the end the hold flags are written once."""
    device = _device()
    device.assistant_ram[0][132] = 0x01
    _connect_to(cli, monkeypatch, device)
    await cli.cmd_ess_setpoint(_setpoint_args(then_hold=True))
    assert device.ram_writes[-1] == (0, 132, 0x02)
    out = capsys.readouterr().out
    assert "Hold written once: disable feed-in on, disable charge off" in out
    assert "nothing written" not in out


async def test_ess_setpoint_needs_yes(cli: ModuleType) -> None:
    """Nothing is done without --yes."""
    with pytest.raises(SystemExit, match="--yes"):
        await cli.cmd_ess_setpoint(_setpoint_args(yes=False))
