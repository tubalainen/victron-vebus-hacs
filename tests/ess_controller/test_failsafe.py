"""Fail-safe levels and their exits (docs/ess-controller.md §7.3, §7.7)."""

from __future__ import annotations

from custom_components.victron_vebus.ess_controller.health import (
    Reading,
    ShuntHealth,
    VeBusReading,
)
from custom_components.victron_vebus.ess_controller.logic import (
    Config,
    Controller,
    HandbackCause,
    Inputs,
    Level,
    ReleaseCause,
    Signals,
    State,
)

LOAD = 400
HOLD = LOAD + 30


def _controller(**options: object) -> Controller:
    controller = Controller(Config(**options))  # type: ignore[arg-type]
    controller.start()
    return controller


def _inputs(soc: float | None = 60, voltage: float = 26.5) -> Inputs:
    return Inputs(ac_out_power=LOAD, soc=soc, battery_voltage=voltage)


def _run(
    controller: Controller,
    start: float,
    end: float,
    signals: Signals,
    inputs: Inputs | None = None,
) -> Level:
    t = start
    level = controller.failsafe.level
    while t <= end:
        level = controller.step(t, inputs or _inputs(), signals).level
        t += 5
    return level


def test_smartshunt_lost_goes_to_safe_hold_at_once() -> None:
    """Required input bad → SAFE_HOLD in one cycle, holding (F1)."""
    controller = _controller()
    controller.step(0, _inputs(), Signals())
    out = controller.step(
        5, _inputs(soc=None), Signals(required_ok=False, reason="soc_missing")
    )
    assert (out.level, out.state, out.setpoint) == (
        Level.SAFE_HOLD,
        State.SAFE_HOLD,
        HOLD,
    )
    assert out.reason == "soc_missing"


def test_safe_hold_recovers_after_60_s() -> None:
    """SmartShunt OK for 60 s → NORMAL, with auto_resume (F11)."""
    controller = _controller()
    controller.step(0, _inputs(), Signals(required_ok=False))
    assert _run(controller, 5, 60, Signals()) is Level.SAFE_HOLD
    assert _run(controller, 65, 65, Signals()) is Level.NORMAL


def test_safe_hold_without_auto_resume_needs_the_button() -> None:
    """Without auto_resume, only the resume button leaves SAFE_HOLD."""
    controller = _controller(auto_resume=False)
    controller.step(0, _inputs(), Signals(required_ok=False))
    assert _run(controller, 5, 600, Signals()) is Level.SAFE_HOLD
    controller.resume()
    assert _run(controller, 605, 605, Signals()) is Level.NORMAL


def test_degraded_and_its_exit() -> None:
    """Optional input bad → DEGRADED; back after 3 OK cycles (F7, F11)."""
    controller = _controller()
    out = controller.step(
        0, _inputs(), Signals(optional_ok=False, reason="grid_power_stale")
    )
    assert (out.level, out.state, out.setpoint) == (Level.DEGRADED, State.DEGRADED, 30)
    assert controller.step(5, _inputs(), Signals()).level is Level.DEGRADED
    assert controller.step(10, _inputs(), Signals()).level is Level.DEGRADED
    assert controller.step(15, _inputs(), Signals()).level is Level.NORMAL


def test_degraded_escalates_after_the_timeout() -> None:
    """DEGRADED longer than degraded_timeout_s → SAFE_HOLD (F10).

    Escalated, it stays until the optional inputs are back too.
    """
    controller = _controller()
    bad = Signals(optional_ok=False)
    assert _run(controller, 0, 600, bad) is Level.DEGRADED
    assert _run(controller, 605, 605, bad) is Level.SAFE_HOLD
    assert _run(controller, 610, 1200, bad) is Level.SAFE_HOLD
    # The SmartShunt was fine all along: back after 3 OK cycles of the rest.
    assert _run(controller, 1205, 1210, Signals()) is Level.SAFE_HOLD
    assert _run(controller, 1215, 1215, Signals()) is Level.NORMAL


def test_handback_holds_until_resumed() -> None:
    """HANDBACK keeps the hold setpoint; resume once the cause is gone (C5)."""
    controller = _controller()
    out = controller.step(
        0, _inputs(), Signals(handback=frozenset({HandbackCause.EXCEPTION}))
    )
    assert (out.level, out.state, out.setpoint) == (
        Level.HANDBACK,
        State.HANDBACK,
        HOLD,
    )
    assert out.reason == "exception"
    # Resume while the cause is still there: ignored.
    controller.resume()
    out = controller.step(
        5, _inputs(), Signals(handback=frozenset({HandbackCause.WATCHDOG}))
    )
    assert out.level is Level.HANDBACK
    assert controller.failsafe.causes == {
        HandbackCause.EXCEPTION,
        HandbackCause.WATCHDOG,
    }
    assert _run(controller, 10, 100, Signals()) is Level.HANDBACK
    controller.resume()
    out = controller.step(105, _inputs(), Signals())
    assert (out.level, out.setpoint) == (Level.NORMAL, 30)
    assert controller.failsafe.causes == frozenset()


def test_handback_auto_resume_after_5_minutes() -> None:
    """With auto_resume, HANDBACK ends 5 minutes after its cause is gone."""
    controller = _controller()
    controller.step(0, _inputs(), Signals(handback=frozenset({HandbackCause.ALARM})))
    assert _run(controller, 5, 295, Signals()) is Level.HANDBACK
    assert _run(controller, 300, 300, Signals()) is Level.NORMAL
    controller = _controller(auto_resume=False)
    controller.step(0, _inputs(), Signals(handback=frozenset({HandbackCause.ALARM})))
    assert _run(controller, 5, 3600, Signals()) is Level.HANDBACK


def test_vebus_stale_and_link_lost() -> None:
    """VE.Bus stale → HANDBACK; link lost → RELEASE; back → HANDBACK (C3, C4)."""
    controller = _controller()
    out = controller.step(0, _inputs(), Signals(vebus_ok=False))
    assert (out.level, out.setpoint) == (Level.HANDBACK, HOLD)
    out = controller.step(5, _inputs(), Signals(link_up=False))
    assert (out.level, out.setpoint, out.release) == (Level.RELEASE, None, True)
    assert out.reason == "link_lost"
    out = controller.step(10, _inputs(), Signals())
    assert (out.level, out.setpoint) == (Level.HANDBACK, HOLD)
    assert HandbackCause.LINK_RESTORED in controller.failsafe.causes


def test_release_needs_an_explicit_start() -> None:
    """RELEASE from stopping or the user stays until start() (S5)."""
    controller = _controller()
    out = controller.step(0, _inputs(), Signals(release=ReleaseCause.STOPPING))
    assert out.release is True
    assert _run(controller, 5, 1000, Signals()) is Level.RELEASE
    controller.start()
    assert controller.step(1005, _inputs(), Signals()).level is Level.NORMAL


def test_soc_jump_never_triggers_recharge() -> None:
    """SoC 60 % → 5 % in 5 s: IMPLAUSIBLE → SAFE_HOLD, not RECHARGE (§7.7)."""
    controller = _controller()
    shunt = ShuntHealth()
    vebus = VeBusReading(age=1, voltage=26.4, current=-10, link_quality=100)
    last_state = None
    for t, soc in ((0, 60.0), (5, 5.0)):
        result = shunt.update(t, Reading(soc, t, t), Reading(26.4, t, t), vebus)
        out = controller.step(
            t,
            _inputs(soc=soc if result.ok else None),
            Signals(required_ok=result.ok),
        )
        last_state = out.state
    assert last_state is State.SAFE_HOLD
    assert out.setpoint == HOLD
