"""Watchdog checks of the ESS controller (docs/ess-controller.md §7.5).

Pure: no Home Assistant or VE.Bus imports. The wiring runs them on a timer
of its own, separate from the control loop, and turns a True result into
HANDBACK (WATCHDOG, READBACK_MISMATCH, WRITE_FAILURES).

Limitation (V2): the timer runs in Home Assistant's event loop, so it
catches a controller that stops or misbehaves, not a hung Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Heartbeat:
    """Expired when no cycle completed for ``3 * update_interval_s``."""

    update_interval_s: float
    missed_cycles: float = 3.0
    _last: float | None = None

    def beat(self, now: float) -> None:
        """Record a completed control cycle."""
        self._last = now

    def expired(self, now: float) -> bool:
        """Return True if the control loop has stopped."""
        if self._last is None:
            return False
        return now - self._last > self.missed_cycles * self.update_interval_s


@dataclass(slots=True)
class Readback:
    """The assistant's active setpoint must follow the written one (S7).

    Fires when they differ by more than ``tolerance_w`` for longer than
    ``timeout_s``. The active setpoint is read round-robin with the other
    slow values, so the timeout must cover that round (3 cycles at least).
    A cycle without a new reading (None) neither starts nor ends a mismatch.
    """

    timeout_s: float
    tolerance_w: float = 5.0
    _since: float | None = None

    def update(self, now: float, written: float | None, active: float | None) -> bool:
        """Feed the written and the read-back setpoint (same sign)."""
        if written is None:
            self._since = None
            return False
        if active is None:
            return self._expired(now)
        if abs(written - active) <= self.tolerance_w:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return self._expired(now)

    def _expired(self, now: float) -> bool:
        return self._since is not None and now - self._since > self.timeout_s


@dataclass(slots=True)
class WriteFailures:
    """Three failed ESS writes in a row, or none successful for too long (S14).

    ``max_gap_s`` is twice the ESS refresh interval.
    """

    max_gap_s: float = 20.0
    max_in_a_row: int = 3

    def failed(self, now: float, failures_in_a_row: int, last_ok: float | None) -> bool:
        """Return True if the writes aren't getting through."""
        if failures_in_a_row >= self.max_in_a_row:
            return True
        return last_ok is not None and now - last_ok > self.max_gap_s
