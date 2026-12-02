"""Watchdog checks (docs/ess-controller.md §7.5)."""

from __future__ import annotations

import ast
from pathlib import Path

from custom_components.victron_vebus.ess_controller.watchdog import (
    Heartbeat,
    Readback,
    WriteFailures,
)

PACKAGE = (
    Path(__file__).parents[2] / "custom_components" / "victron_vebus" / "ess_controller"
)


def test_heartbeat() -> None:
    """No completed cycle for 3 intervals: expired (C6)."""
    heartbeat = Heartbeat(5)
    assert not heartbeat.expired(100)
    heartbeat.beat(0)
    assert not heartbeat.expired(15)
    assert heartbeat.expired(15.1)
    heartbeat.beat(15)
    assert not heartbeat.expired(20)


def test_readback() -> None:
    """The active setpoint must follow the written one within the timeout (C7)."""
    readback = Readback(timeout_s=30)
    assert not readback.update(0, 30, 30)
    assert not readback.update(5, 430, 30)
    assert not readback.update(10, 430, None)
    assert not readback.update(35, 430, 32)
    assert readback.update(36, 430, None)
    assert not readback.update(40, 430, 428)
    assert not readback.update(45, None, 0)


def test_write_failures() -> None:
    """Three failures in a row, or none through for twice the refresh (S14)."""
    check = WriteFailures()
    assert not check.failed(100, 2, 95)
    assert check.failed(100, 3, 95)
    assert check.failed(100, 0, 79)
    assert not check.failed(100, 0, None)


def test_modules_are_pure() -> None:
    """No Home Assistant, VE.Bus or integration imports in the pure modules."""
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                parent = node.level > 1
                names = ["(parent package)"] if parent else [node.module or ""]
            else:
                continue
            for name in names:
                assert not name.startswith(("homeassistant", "custom_components")), (
                    path.name,
                    name,
                )
                assert name != "(parent package)", path.name
