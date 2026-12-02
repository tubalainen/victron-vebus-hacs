"""ESS controller: Home Assistant calculates the ESS setpoint (experimental).

See docs/ess-controller.md. Only the pure parts exist so far: the control
logic and fail-safe levels (``logic``), the input health checks
(``health``), the house surplus of profile B (``surplus``) and the watchdog
checks (``watchdog``). They import neither Home Assistant nor the VE.Bus
package, so they can be tested on their own. The wiring into Home Assistant
waits for hardware test H1 (§9.4).

Conventions in every module: power in W, setpoints positive = taken from
the grid (the Home Assistant / GX sign), battery power positive = charging,
times in seconds on one monotonic clock.
"""
