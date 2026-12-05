# ESS Controller for Home Assistant — Design Notes

> **Status:** design draft for a new feature of
> [`victron-vebus-hacs`](https://github.com/tubalainen/victron-vebus-hacs), reviewed
> once (§14). The integration changes I1–I7 (§5.7) are in 1.1.16; the controller
> itself is not implemented yet.
>
> **Gate:** hardware test H1 (§9.4) must pass before the controller is built beyond
> the pure logic and tests. Its result decides the release behaviour (§7.3).
>
> **2026-12-05:** the battery is installed and configured; ESS is **postponed** and the
> Multi runs without the ESS assistant (§11). Victron's documentation was then read in
> full: see **[ESS without a GX device](ess-without-gx.md)**. It confirms the approach
> (Victron documents ESS mode 3 over the MK3, unsupported) and **overrides this
> document** in three places: `ess_disable_feed_in` is not kept on (it stops the
> battery from discharging) but becomes the HOLD actuator; the controller outputs an
> action (two flags and a setpoint); and H1 (§9.4) is replaced by its §7. The price
> layer of §13.1 is planned in **[Peak shaving on price](peak-shaving.md)**.
>
> **Goal:** run a MultiPlus-II in ESS mode without a GX device, behaving towards the
> rest of the house as **a load on one phase**. The integration takes over the part of
> Venus OS (`hub4control` + DVCC) that *calculates* the ESS setpoint. The VE.Bus side
> (setpoint writes, refresh, flags) already exists in the integration.

> [!CAUTION]
> Unofficial and unsupported by Victron. A wrong setpoint sign turns import into
> export, and a controller bug can drain the battery or cut power to the loads.
> Battery protection must never depend on Home Assistant alone (§7).

---

## 1. Use case

The Multi supplies a **storage building and the IT infrastructure** from its AC
output. It is *not* the house's main energy system. The house already has a Ferroamp
EnergyHub with a large battery, three PV strings, ACE phase balancing and export of
surplus.

- Solar from the Multi's own MPPT and its battery supply the Multi's loads first.
- The Multi takes from the grid only what its own solar and battery can't cover.
- When the house exports surplus, the Multi can soak it up (optional, profile B).
- The battery discharges down to a configurable minimum SoC, then the grid takes over.
- **When the controller can't trust its inputs, it degrades step by step to safe
  behaviour instead of continuing blind (§7).**

## 2. Design principle: the Multi is a single-phase load

Towards the house, the grid and Ferroamp, the Multi must look like **an ordinary load
on one phase**, never like a generator.

| Rule | How |
|---|---|
| The setpoint never goes below `+grid_target_w` | Clamp in `logic.py` at every level (S1) |
| Feed-in disabled | `ess_disable_feed_in` always on (S1) |
| Short transients accepted | When a large load on AC-out switches off, the ESS regulation can overshoot briefly, by a few watt-seconds up to single Wh. **This is accepted** and documented, not treated as a fault. |
| No regulation against the house's grid point | Ferroamp (ACE, battery) regulates against its EnergyMeter. The Multi never does, so two controllers never compete for the same measuring point (§6.3). |

For Ferroamp's ACE, the Multi is just a load on its phase that varies a little, and
ACE balances the phases as usual.

## 3. Reference system

| Component | Model | Notes |
|---|---|---|
| Inverter/charger | MultiPlus-II 24/3000/70-32 | VE.Bus, MK3-USB, ESS assistant required, single phase |
| Solar charger | SmartSolar MPPT 100/30 | DC-coupled, max 30 A at 24 V. Read over **Bluetooth** with Home Assistant's built-in **Victron BLE** integration (Instant Readout). Read-only. |
| Battery monitor | SmartShunt | The SoC source. Read over **Bluetooth** with the built-in **Victron BLE** integration (Instant Readout). Read-only. |
| Battery | Humsienk ORIGIN 24 V 200 Ah Plus LiFePO4 (8s, 25.6 V nominal, 5120 Wh) | Internal 250 A BMS, **no communication** (no CAN/RS485), charge temperature 0–55 °C. The maker's data is in §3.1. |
| Interface | MK3-USB | Used by `victron_vebus` |
| House system | Ferroamp EnergyHub + battery + 3 PV strings + EnergyMeter | ACE phase balancing, exports surplus. **All sensors already in Home Assistant.** |

### 3.1 Battery: the maker's data

Humsienk ORIGIN 24 V 200 Ah Plus LiFePO4 (250 A BMS), maker's part name
HS24V200AH250PLUS. The values come from the maker's datasheet (V1.0, 2025-12-29) and
the *24V Batteries Series User Manual* (§15). The manual covers the whole 24 V series;
this battery is its column "24V200Ah Plus", not "24V200Ah Plus V1", which has a
different case. The maker states that the datasheet values are averages, not
minimums. Nothing here has been measured on this battery.

**Ratings (datasheet unless noted)**

| Item | Value |
|---|---|
| Nominal voltage / capacity / energy | 25.6 V / 200 Ah / 5120 Wh |
| Charge | CC/CV at **28.8 V ±0.2 V**; 40 A recommended, 250 A max continuous |
| Discharge | 100 A recommended, 250 A max continuous, cut-off voltage 20 V |
| Efficiency | Charge 100 % at 0.2C, discharge 96–99 % at 0.5C |
| Cycle life | 6000 cycles at 80 % DOD |
| Self-discharge | ≤ 3 % per month |
| Temperature | Charge 0–55 °C, discharge −20–60 °C, storage 0–45 °C |
| Terminals | M8 |
| Case | ABS, IP65, 635 × 244 × 218 mm, 46.15 kg ±3 % |
| Series / parallel | At most 2 in series and 4 in parallel, identical batteries bought within a month (manual) |
| Shipped at | 25.6–29.2 V, 60 % capacity (manual) |
| Warranty | 5 years, after registration (manual) |

**BMS protection (manual; pack-level values, the same for the whole 24 V series)**

| Protection | Trips at | Releases at |
|---|---|---|
| Over-charge voltage | 29.2 V ±0.2 V | 29.2 V ±0.2 V (as printed) |
| Over-discharge voltage | 20 V ±0.24 V | 21.6 V ±0.2 V |
| Charging, high temperature | 55 °C ±5 °C | 50 °C ±5 °C |
| Charging, low temperature | 0 °C ±5 °C | 2 °C ±5 °C |
| Discharging, high temperature | 60 °C ±5 °C | 55 °C ±5 °C |
| Discharging, low temperature | −20 °C ±5 °C | −15 °C ±5 °C |
| Short circuit | Supported | Release condition: "cut load" |

The datasheet also lists over-current protection, but neither document gives a trip
level or delay for it.

**Curves (datasheet, 25 °C unless noted; read off the graphs, so approximate)**

- Discharge at 0.1C (20 A): about 26 V for most of the discharge, about 25.4 V with
  some 15 % left, then steeply down to 20 V after 10 h. Higher rates run lower: the
  1C curve lies around 25 V and ends after 1 h.
- Capacity at 0.5C by temperature: about 200 Ah at 20 °C and above, 193 Ah at 10 °C,
  182 Ah at 0 °C and 155 Ah at −10 °C.
- Charging at 0.2C (40 A) from empty takes about 5 h: SoC rises linearly to about
  90 % in 3.3 h and then tapers. At 0.5C the constant-voltage phase starts at about
  87 % and the current falls to about 2 A.
- Cycles at 1C until 160 Ah (80 %) remain: about 5000 at 100 % DOD, 6000 at 80 % and
  15 000 at 60 %.
- Remaining capacity after 12 months of storage: about 193 Ah at 10 °C, 184 Ah at
  25 °C and 179 Ah at 30 °C.

**What the two documents leave open**

- **Charge voltage.** The datasheet says 28.8 V ±0.2 V. The manual says 29.2 V ±0.2 V
  as the "standard charging voltage" for every 24 V model, which is the same figure
  as its own over-charge protection level. This design goes by the model-specific
  datasheet and never by the manual's 29.2 V: absorption is set to 28.6 V (§11), the
  lower end of the datasheet's range and the top of the baseline rule (§9.3).
- **Storage temperature.** The datasheet says 0–45 °C, the manual 0–60 °C.
- **Not stated at all:** the per-cell protection thresholds, the over-current trip
  level and delay, the peak (short-time) discharge current (§12), and the balancing
  start voltage and current.

## 4. How ESS works, and what `victron_vebus` already provides

### 4.1 ESS with a GX device

1. The **ESS assistant** runs in the Multi and does the fast, grid-parallel
   regulation itself. It synchronises to the grid's phase and frequency. With grid
   code EN 50549-1 it also provides the certified voltage, frequency and loss-of-mains
   protection.
2. The GX device (`hub4control` in Venus OS) calculates an **AC power setpoint** for
   the Multi's AC input and writes it over VE.Bus every few seconds.
3. Victron documents this external control as **ESS mode 3**.
4. **DVCC** on the GX device sets a system-wide charge current limit. Without a GX
   device, each charger follows its own setting.

This feature replaces steps 2 and 4.

### 4.2 Already in `victron_vebus`

All of this is behind the experimental option *Enable ESS external control*.

| Entity (translation key) | Type | Behaviour |
|---|---|---|
| `ess_grid_setpoint` | number | W. Positive = take from grid. One per phase master. |
| `ess_external_control` | switch | Sends the setpoint only while on. Re-sent at least every 10 s. Off → writes the hold setpoint once (since 1.1.16, I1; 0 W before). Always starts **off** after a restart. |
| `ess_disable_charge` | switch | ESS assistant flag |
| `ess_disable_feed_in` | switch | ESS assistant flag |
| `ess_active_setpoint` | sensor | What the assistant currently uses |
| `ac_input_power`, `ac_output_power` | sensor | From RAM vars 15 and 16 |
| battery voltage, link quality | sensor | From VE.Bus, independent of Bluetooth |

**Not yet verified on hardware** (see `docs/ANALYSIS.md` §5): the sign of the setpoint
over the MK3, and what the assistant does when the setpoint stops being refreshed. The
commissioning self-test (§5.4) must answer both.

## 5. Architecture and configuration

### 5.1 Where the code lives

The controller is a **new feature of `victron-vebus-hacs`**, in its own sub-package.

- **The VE.Bus side is called directly.** The controller calls the coordinator's ESS
  methods (`async_set_ess_setpoint`, `async_set_ess_control`, the flag writes). It
  reads AC power and the Multi's battery voltage from the coordinator data.
- **External sensors are selected in the options flow** and stored by their **entity
  registry ID** (not the `entity_id` string), so renaming an entity doesn't break the
  configuration: the SmartShunt's SoC and voltage, the MPPT's PV power, the battery
  temperature, and (profile B) Ferroamp's grid power, PV power, battery power and
  house load.
- **The control logic is a pure module** (`logic.py`) with no Home Assistant or VE.Bus
  imports, so it can be unit-tested on its own.

```
 SmartShunt ─────┐                 victron_vebus
 MPPT (BLE)     ─┤  (entity IDs)   ┌────────────────────────────────────┐
 Ferroamp (opt.) ┘ ───────────────►│ ess_controller                     │
                                   │  inputs → health → state machine   │
                                   │        │ every 5 s                 │
                                   │        ▼                           │
                                   │ coordinator: ESS setpoint,         │
                                   │ external control, flags ───────────┼──► MK3 ──► Multi
                                   │ watchdog (independent timer)       │
                                   └────────────────────────────────────┘
```

Proposed layout:

```
custom_components/victron_vebus/ess_controller/
    __init__.py      # start/stop with the config entry, control timer
    profiles.py      # the configuration profiles (§5.2) and their defaults
    inputs.py        # reads coordinator data + external entities
    health.py        # freshness, plausibility and cross-checks per input (§7.2)
    logic.py         # pure state machine (§6) + fail-safe levels (§7.3), no HA imports
    surplus.py       # profile B: slow filter on the house's export (§6.3)
    watchdog.py      # independent heartbeat check (§7.5)
    selftest.py      # commissioning self-test (§5.4)
    entities.py      # select/sensor/binary_sensor/number/button (§5.5)
tests/ess_controller/
    test_logic.py      # SoC sweeps, hysteresis, clamps
    test_surplus.py    # filter, threshold, hysteresis, step limits
    test_health.py     # stale, frozen, implausible inputs
    test_failsafe.py   # degradation and recovery paths
    test_controller.py
```

### 5.2 Configuration profiles

The user picks **one profile** that describes the installation. The profile sets
which inputs are needed and safe defaults. Everything can be fine-tuned afterwards.

| Profile | For whom | Needs | Behaviour |
|---|---|---|---|
| **A — Single-phase load (default)** | All controlled loads are on the Multi's AC-out | SmartShunt SoC + voltage | Setpoint is a constant `+grid_target_w`. The Multi regulates against its own AC-in. SoC logic in HA. |
| **B — Single-phase load + house surplus** | As A, and the house has its own PV that exports (Ferroamp) | As A + Ferroamp's grid power (EnergyMeter), PV power, battery power and house load | As A, but when the house exports steadily, the setpoint is raised slowly so the Multi soaks up the surplus and charges its battery with it (§6.3). Falls back to A if Ferroamp data is lost. |
| **C — Backup only** | The battery is only for grid outages | SmartShunt SoC (optional) | Keeps the battery full from the grid. No discharge while the grid is present. |
| **D — Voltage only (no battery monitor)** | No SmartShunt, or as a fallback | Only VE.Bus data | Conservative: discharges only between two voltage limits. Not recommended for LiFePO4 because of the flat curve. |

Profile D is also the **automatic fallback** when the SmartShunt is lost (§7.3).

**Not supported, on purpose:** regulating the Multi against the house's total grid
flow ("whole house"). With Ferroamp in the house it would make two controllers compete
for the same measuring point (§2).

### 5.3 Reconfigure flow

The integration already has *Monitor only / Monitor and control* in **Reconfigure**.
The ESS controller extends the same flow, so the approach is chosen in one place:

```
Reconfigure
 └─ Step 1: Operation
     ○ Monitor only
     ○ Monitor and control
     ○ Monitor, control and ESS controller (experimental)
         └─ Step 2: Profile            (A / B / C / D, with a short description each)
             └─ Step 3: Inputs         (entity selectors, filtered by device class and unit;
             │                          only the fields the profile needs are shown)
             └─ Step 4: Limits         (min SoC, grid target, voltages, fail-safe
             │                          timeouts; profile defaults pre-filled)
             └─ Step 5: Preflight      (automatic checks incl. the settings baseline,
             │                          §5.4 and §9.3 — must all pass; checklist of
             │                          settings set in VE.Configure)
             └─ Step 6: Confirm risks  ("I understand" checkbox, like the other
                                        experimental options)
```

**Rules:**

- **Validation in step 3:** every selected entity must exist, have the right unit
  (`%`, `V`, `W`), and have reported within `stale_timeout_s` (§7.2). Otherwise the
  step shows which entity fails and why. For profile B, the sign convention of the
  Ferroamp grid power is shown with its current value, so the user can confirm that
  export is negative (or flip it with a checkbox).
- **Switching profile** or **leaving the controller mode** always turns external
  control off first (RELEASE, §7.3), then applies the new
  configuration. The controller starts in `off` after every reconfigure.
- **Runtime tuning** (min SoC, grid target and so on) stays in the **options flow** and
  as number entities. Reconfigure is for *what kind of system this is*; options are
  for *how it should behave*.
- **The profile is visible** as an attribute of `sensor.ess_controller_state` and in
  the diagnostics.

### 5.4 Preflight checks and commissioning self-test

**Preflight (automatic, in Reconfigure step 5):**

| Check | Pass condition |
|---|---|
| ESS assistant found | `ess_records` not empty |
| Feed-in flag readable and writable | `ess_disable_feed_in` reads back **on** after writing |
| VE.Bus link | link quality ≥ 95 % over the last 5 min |
| Inputs fresh and plausible | all required inputs `OK` according to §7.2 |
| SmartShunt vs. Multi voltage | differ by < 0.5 V (§7.2, cross-check) |
| Settings baseline | all rules in §9.3 pass, and the checklist of settings the integration can't read is confirmed |
| Self-test passed | a passed self-test is stored for this device and firmware |
| Battery operational limits | the option is **off** (S4) |
| AC input current limit | covers the largest expected AC-out load, otherwise a warning (V4) |
| Battery temperature sensor | present and `OK` if the option *battery space can freeze* is set (V7) |
| Hardware test H1 | recorded as passed in the diagnostics (§9.4) |

**Self-test (button `ess_controller_run_self_test`, supervised):**

1. Require a load on AC-out ≥ 200 W, SoC between 30 and 90 %, and the grid present.
2. Write +100 W, then +300 W. Confirm AC-in power goes **up** each time. This is the
   sign check; it aborts on the wrong direction.
3. Write `grid_target_w`. Confirm AC-in power falls to near the target and the battery
   current turns to discharge.
4. Stop refreshing and measure how long the assistant keeps the setpoint and what it
   falls back to. Store the result as `assistant_fallback_s` (used in §7.4). This needs
   a test hook in the coordinator that pauses the automatic 10 s refresh (§5.7).
5. Switch a load of about 1 kW off and on, and record the largest negative AC-in power
   and its duration (the transient in §2). Store it in the diagnostics.
6. Write the release setpoint, stop refreshing and confirm the fallback found in H1.

The result (pass/fail, measured values, firmware version) is stored in the config
entry and shown in the diagnostics. **The controller can't be enabled without a passed
self-test.** A Multi firmware change invalidates it.

### 5.5 Entities the controller creates

- `select.ess_controller_mode`: `off`, `optimized`, `keep_charged`
- `sensor.ess_controller_state`: `off`, `normal`, `absorbing_surplus`, `hold`,
  `recharge`, `island`, `degraded`, `safe_hold`, `handback` (see the scenario matrix
  in §7.9)
- `sensor.ess_controller_failsafe_reason`: e.g. `smartshunt_stale`, `soc_implausible`
- `sensor.ess_controller_setpoint`: the last calculated value
- `sensor.ess_controller_surplus_used` (W, profile B)
- `binary_sensor.ess_controller_inputs_ok`, plus one diagnostic binary sensor per input
- `button.ess_controller_run_self_test`
- `button.ess_controller_resume`: manual resume after `handback` (§7.3)
- `number` entities for the runtime options (§5.6)

### 5.6 Runtime options (options flow and number entities)

| Option | Default | Meaning |
|---|---|---|
| `grid_target_w` | 30 | Minimum import, and the lowest setpoint ever sent. Keeps the Multi a load (§2). |
| `min_soc` | 20 % | Discharge floor |
| `soc_hysteresis` | 5 % | Hysteresis around `min_soc` |
| `slow_charge_w` | 300 | Grid charge power below `min_soc − hysteresis` |
| `max_setpoint_w` | 2400 | Upper clamp |
| `update_interval_s` | 5 | Control loop period |
| `surplus_threshold_w` | 200 | Profile B: the house must export at least this much before the Multi soaks it up |
| `surplus_filter_s` | 60 | Profile B: averaging time of the export signal |
| `surplus_step_w` | 100 | Profile B: largest setpoint change per cycle |
| `max_charge_w` | 1000 | Profile B: largest extra power for charging the battery from the surplus (40 A ≈ 1.1 kW) |
| `stale_timeout_s` | 30 | An input older than this is `STALE` (§7.2) |
| `frozen_timeout_s` | 300 | A value that hasn't changed for this long while the battery current isn't 0 is `FROZEN` |
| `degraded_timeout_s` | 600 | Time in `degraded` before escalating to `safe_hold` |
| `v_hold` | 25.6 V | Profile D / fallback: stop discharging below this Multi battery voltage (3.2 V/cell) |
| `v_resume` | 26.4 V | Profile D / fallback: allow discharge again above this (3.3 V/cell) |
| `auto_resume` | on | Leave `degraded` / `safe_hold` automatically when inputs recover (§7.3) |
| `max_hold_trim_w` | 150 | Upper bound of `hold_trim` (§6.2) |
| `ferroamp_idle_w` | 100 | Profile B: Ferroamp battery power above −this counts as "charging or idle" (§6.3) |
| `min_dwell_s` | 300 | Profile D / SAFE_HOLD: minimum time in discharge or hold before switching again (V8) |
| `voltage_filter_s` | 60 | Profile D / SAFE_HOLD: averaging time of the Multi's battery voltage (V8) |
| `resume_after_ha_restart` | off | Owner's decision (V11): resume normal control automatically after a Home Assistant restart when the self-test is valid and all inputs have been `OK` for 10 min |

### 5.7 Required changes in `victron_vebus` (before the controller)

Found in the review (§14). Each is a separate, small PR in the integration, with
tests, before the controller sub-package is built.

| # | Change | Why |
|---|---|---|
| I1 | Turning ESS external control off and unloading must **not** write 0 W. Make the release value a parameter (decided by H1). | K1: 0 W makes the battery carry the whole load |
| I2 | Reset `ess_control` to off when the MK3 link is re-established and when a Multi restart is detected (boot frames). Expose both as events for the controller. | K3, S5, C3, C9 |
| I3 | Count failed ESS writes and expose the count and the time of the last successful write. Today a failure is only logged. | K3, S14 |
| I4 | An **ownership lock**: while the controller is enabled, the ESS entities, the mode select and the critical actions refuse changes (S13). | V1 |
| I5 | A test hook that pauses and resumes the automatic ESS refresh, only for the self-test. | Self-test step 4 |
| I6 | No long-frame sessions (setting range retries, permanent writes) while ESS control is on, so they can't delay the setpoint refresh. Settings are read in Winmon mode only. | Minor finding M4 |
| I7 | Expose the battery power (RAM 14) and the "AC input connected" state to the controller, if not already in the coordinator data. | `hold_trim`, island detection |

## 6. Control algorithm

### 6.1 Profile A: constant setpoint

All loads are on the Multi's AC output, so the Multi's own AC-in measurement is the
only grid flow that matters. In normal operation the setpoint is the constant
`grid_target_w`. The ESS assistant regulates against its own AC input, which is fast
and stable. Home Assistant only handles the SoC logic.

**Solar surplus from the Multi's own MPPT** needs no special handling. The Multi only
takes from the battery what the loads need, and the rest of the PV power stays in the
battery. When the battery is full, the MPPT throttles itself.

### 6.2 State machine (`optimized` mode, inputs healthy)

```python
def compute(inp, cfg, state, surplus_w):
    if state == RECHARGE:
        if inp.soc >= cfg.min_soc:
            state = HOLD
    elif inp.soc <= cfg.min_soc - cfg.soc_hysteresis:
        state = RECHARGE
    elif state == HOLD:
        if inp.soc >= cfg.min_soc + cfg.soc_hysteresis:
            state = NORMAL
    elif inp.soc <= cfg.min_soc:
        state = HOLD

    if state == RECHARGE:      # grid covers the loads and slow-charges the battery
        sp = inp.ac_out_power + cfg.slow_charge_w
    elif state == HOLD:        # no discharge: grid covers the loads and the Multi's losses
        sp = inp.ac_out_power + cfg.grid_target_w + hold_trim(inp)
    else:                      # NORMAL: profile A, plus profile B's surplus (§6.3)
        sp = cfg.grid_target_w + surplus_w

    # Never below grid_target → the Multi is always a load (§2)
    sp = clamp(sp, cfg.grid_target_w, cfg.max_setpoint_w)
    return state, sp
```

In profile A, `surplus_w` is always 0. The fail-safe layer (§7.3) runs **before** this
function and can override its state and setpoint.

**`hold_trim` (review finding V3).** `AC-out + grid_target_w` doesn't always cover the
Multi's own consumption and conversion losses, and the Multi's power measurement is
coarse at low power. In `HOLD` the battery would then still discharge slowly. So
`hold_trim` is a slow integrator on the **battery power from VE.Bus** (RAM 14, positive
when charging): it grows while the battery discharges and decays slowly while it
charges, bounded to 0–`max_hold_trim_w` (default 150 W). The goal is battery current
≥ 0 in `HOLD`, not a fixed margin. The same trim is used by the hold setpoint of the
fail-safe levels.

**AC input current limit (V4).** If the load is larger than the AC input current
limit allows, the battery supplies the rest, even in `HOLD` and below `min_soc`. The
preflight warns when the limit can't cover the largest expected load, and the
controller raises a repair issue when `HOLD` can't stop the discharge.

**`keep_charged` mode** (profile C) sets the setpoint to `ac_out_power +
slow_charge_w` until the battery is full. The battery is used only during grid
outages.

### 6.3 Profile B: soaking up the house's surplus

When Ferroamp exports, the energy the Multi takes on AC-in is effectively the house's
own solar, worth about the export price. Then it is better for the Multi to run its
loads from AC-in, and charge its battery from it, than to drain its own battery.

```python
# surplus.py — runs every cycle, slow on purpose
export_w = max(0, -filtered(house_grid_power, cfg.surplus_filter_s))   # + = import

surplus_ok = (
    export_w > cfg.surplus_threshold_w
    and inp.soc < 100
    and inp.ferroamp_battery_power >= -cfg.ferroamp_idle_w   # Ferroamp battery charging or idle
    and inp.ferroamp_pv_power > inp.house_load_power          # the export comes from PV
    and not charge_blocked                                    # §7.10
)
if surplus_ok:
    target = min(export_w - cfg.surplus_threshold_w / 2,
                 inp.ac_out_power + cfg.max_charge_w)
else:
    target = 0

surplus_w += clamp(target - surplus_w, -cfg.surplus_step_w, cfg.surplus_step_w)
```

**Rules so the Multi never competes with Ferroamp:**

- **Ferroamp is fast, the Multi is slow.** The export signal is averaged over
  `surplus_filter_s`, and the setpoint changes by at most `surplus_step_w` per cycle.
  Ferroamp (ACE and its battery) always reacts first, and the Multi only takes the
  surplus that is left.
- **Threshold and hysteresis.** Nothing happens until the house exports more than
  `surplus_threshold_w` for a while, so a passing cloud doesn't move the Multi.
- **Ferroamp's battery has priority, and its battery is never drained into the
  Multi's (V5).** Ferroamp can export from its *battery*, for example at high prices or
  by its own strategy. Then the Multi would buy Ferroamp's battery energy, with losses
  both ways. So surplus is only taken while Ferroamp's battery is charging or idle and
  Ferroamp's PV power exceeds the house load. These Ferroamp sensors become required
  inputs for profile B; if one is bad, profile B degrades to A (F7).
- **Decreases are faster than increases** if the export drops sharply (for example
  `surplus_step_w × 3` down). The house is then never pushed into import by the Multi
  for long.
- The Multi's setpoint is still never below `grid_target_w` (§2).

## 7. Fail-safe design

### 7.1 Principles

1. **Fail towards the grid, never towards the battery.** When in doubt, the grid
   covers the loads and the battery is not discharged. Running out of battery is worse
   than buying a little energy.
2. **The Multi stays a load.** Every level keeps `ess_disable_feed_in` on and the
   setpoint ≥ `grid_target_w` (in `release`, the release setpoint decided by H1, with
   feed-in disabled).
3. **Degrade in steps.** Losing an optional input (PV power, Ferroamp) changes little.
   Losing the SoC source switches to voltage-based limits. Losing VE.Bus or the
   controller itself hands control back to the Multi.
4. **Every input is checked every cycle**, not only when it changes.
5. **Independent last line:** the Multi's DC low shutdown/restart and the battery's
   BMS protect the battery whatever Home Assistant does.

### 7.2 Input health checks

Each input gets one status per cycle: `OK`, `STALE`, `FROZEN`, `IMPLAUSIBLE` or
`MISSING`.

| Check | Rule | Status |
|---|---|---|
| Missing | entity doesn't exist, or its state is `unavailable` / `unknown` | `MISSING` |
| Stale | `now − last_reported > stale_timeout_s`. Use `last_reported`, not `last_changed`: a sensor whose value stays the same only updates `last_reported`. | `STALE` |
| Frozen | the value hasn't changed for `frozen_timeout_s` although the Multi's battery current (from VE.Bus) is clearly non-zero. Catches an integration that keeps re-reporting an old value. | `FROZEN` |
| Range | SoC outside 0–100 %, voltage outside 20–30 V, power outside ±5 kW (Multi) or ±30 kW (house) | `IMPLAUSIBLE` |
| Jump | SoC changes more than 5 % between two readings 5 s apart | `IMPLAUSIBLE` |
| Cross-check voltage | SmartShunt voltage and the Multi's VE.Bus battery voltage differ by > 0.5 V for 30 s | `IMPLAUSIBLE` (SmartShunt) |
| Cross-check SoC vs voltage | Only **at rest**: battery current below 0.02C (4 A) for 5 min (V9). Then SoC > 50 % while the voltage < 24.8 V (3.1 V/cell), or SoC < 20 % while the voltage > 26.8 V. Never evaluated while charging. | `IMPLAUSIBLE` (SoC) |
| SoC not synchronised | The controller records when the SoC last reached 100 % (Instant Readout doesn't carry "time since last full charge"). More than 14 days ago → | `OK`, but `min_soc` is raised by 10 % (SoC drift) |
| VE.Bus link | the coordinator's last successful update is > 15 s old, or link quality < 80 % | `STALE` (VE.Bus) |

The battery current, voltage and AC power from VE.Bus come over the **same link the
controller writes through**. If they are fresh, the controller knows the Multi is
reachable. They are the reference for the cross-checks.

### 7.3 Fail-safe levels

| Level | Trigger | Behaviour | Exit |
|---|---|---|---|
| **NORMAL** | all required inputs `OK` | §6.2 | — |
| **DEGRADED** | an *optional* input is bad (PV power, Ferroamp grid power, or SoC not synchronised) | Ferroamp lost → profile B behaves as A: `surplus_w` ramps down to 0. PV lost → ignored. SoC drift → raised `min_soc`. | inputs `OK` for 3 consecutive cycles |
| **SAFE_HOLD (voltage)** | SmartShunt SoC or voltage is `STALE`, `FROZEN`, `IMPLAUSIBLE` or `MISSING`; or DEGRADED longer than `degraded_timeout_s` | Switches to profile D logic with the **Multi's own VE.Bus voltage**: discharge only while voltage > `v_resume`, hold (`setpoint = ac_out + target`) below `v_hold`. Repair issue raised. | SmartShunt `OK` for 60 s → back to NORMAL (if `auto_resume`) |
| **HANDBACK** | Controller exception; watchdog timeout (§7.5); setpoint read-back mismatch (S7); repeated ESS write failures (S14); Multi low-battery or overload alarm; Multi restart or MK3 reconnect (K3) | Normal control stops. As long as the VE.Bus link works, the controller keeps sending the **hold setpoint** (`AC-out + grid_target_w + hold_trim`): the grid carries the loads and the battery is not discharged. `ess_disable_feed_in` stays on. Critical repair issue. | **Manual** (`button.ess_controller_resume`), or automatic if `auto_resume` and the cause has been gone for 5 min |
| **RELEASE** | Home Assistant stopping, the config entry unloading, the user turning the controller off, or the VE.Bus link lost | Writes the **release setpoint** once (if the link works) and stops refreshing. The Multi then runs on the ESS assistant's own fallback. | Explicit user action (S5) |

In `SAFE_HOLD` the controller still controls, but conservatively, with data from the
link it writes through. In `HANDBACK` it no longer trusts its own logic, so it only
holds the safe "grid carries the loads" setpoint. `RELEASE` is the only level where
the Multi is left to itself.

**The release setpoint is not 0 W (review finding K1).** In ESS mode 3, 0 W means
"regulate the grid to zero": the **battery carries the whole load**, without any
minimum SoC (minimum SoC is a GX function, not an assistant function). The current
integration writes 0 W on unload and when external control is turned off; that must
change (§5.7). The release value is decided by hardware test H1 (§9.4):

- If the assistant falls back to a safe state (passthru with the UPS function intact,
  or "grid carries the loads") shortly after the refresh stops: write the hold
  setpoint and let it expire into the fallback.
- If the fallback is unsafe or the timeout is very long: the release setpoint is the
  hold setpoint, and the design must be reconsidered (see §14, K2).

### 7.4 What happens when Home Assistant itself stops

| Situation | Who protects | Result |
|---|---|---|
| Home Assistant stops cleanly | `victron_vebus` unload → RELEASE | Release setpoint written, then the assistant's own fallback (§7.3) |
| Home Assistant crashes or hangs | the ESS assistant's own fallback when the setpoint isn't refreshed (`assistant_fallback_s`, measured in the self-test) | The last setpoint applies for at most `assistant_fallback_s`, then the fallback |
| MK3 unplugged | the same assistant fallback | as above |
| Fallback longer than acceptable | the controller never sends a setpoint that would drain the battery below `min_soc` within `assistant_fallback_s` at the current load | bounds the damage of a hang |

The last row: the controller caps the discharge setpoint so that `battery energy above
min_soc ≥ discharge power × assistant_fallback_s × 2`. This only matters close to
`min_soc`. A high profile B setpoint left in place by a hang only means the Multi
keeps taking from the grid, which is safe.

### 7.5 Watchdog

- A separate timer, not the control loop, checks the controller's heartbeat (last
  completed cycle).
- If no cycle has completed for `3 × update_interval_s`, the watchdog triggers
  `HANDBACK`.
- The watchdog also checks that `ess_active_setpoint` follows the written setpoint
  within 3 cycles. If not, it triggers `HANDBACK` (S7).
- **Limitation (V2):** the watchdog runs in Home Assistant's event loop. It catches a
  controller that stops or misbehaves, but **not** a hung Home Assistant: if the event
  loop hangs, the watchdog hangs too. The only protections that are truly independent
  of Home Assistant are the Multi's own settings (DC low shutdown, sustain), the
  battery's BMS and the ESS assistant's own timeout and fallback (H1).

### 7.6 Safety requirements

| # | Requirement |
|---|---|
| S1 | `ess_disable_feed_in` is always on and is **re-written every cycle** (V6: the flag is a RAM variable and probably returns to its default after a Multi restart). The setpoint is clamped at ≥ `grid_target_w` at every level. Short transients when loads switch off are accepted (§2). |
| S2 | Every input is health-checked every cycle (§7.2). **The controller never keeps running on a last value it can't verify.** |
| S3 | The Multi's DC low shutdown/restart and the battery BMS stay configured as the last line of protection, independent of Home Assistant. |
| S4 | Do **not** use the battery operational limits (`F` 9) for discharge blocking. Their 5-minute watchdog stops charging *and* inverting when Home Assistant stalls. Use the `HOLD` setpoint instead. |
| S5 | After a Home Assistant restart, a reconfigure or a profile change, the controller starts in **`off`**. External control is never resumed without an explicit user action. |
| S6 | Every state change, fail-safe transition and setpoint write is logged and visible in the diagnostics (last 100 events). |
| S7 | The watchdog checks that `ess_active_setpoint` follows the written setpoint (§7.5). |
| S8 | A passed self-test (§5.4) is required to enable the controller, and is invalidated by a Multi firmware change. |
| S9 | Every fail-safe transition raises a repair issue and fires an event (`victron_vebus_ess_failsafe`) that automations can use for notifications. |
| S10 | The controller never regulates against the house's grid point. Ferroamp data is only used as a slow, filtered signal for profile B (§6.3). |
| S11 | **AC-out 1 continuity:** the controller never changes the Multi's mode, never restarts it, never uses the battery operational limits, never writes settings that take effect only after a restart, and never turns on `ess_disable_charge` (§7.10). |
| S13 | **Ownership (V1):** while the controller is enabled it owns the ESS entities. `ess_grid_setpoint`, `ess_external_control`, `ess_disable_charge`, `ess_disable_feed_in`, the mode select and the critical actions (`set_mode`, `set_setting`, `set_feature`, `restart`, `equalise`, remote panel) are refused or read-only. |
| S14 | Every failed ESS write is counted. Three consecutive failures, or no successful write for `2 × ESS refresh interval`, → `HANDBACK` (K3). |
| S12 | The Multi's settings baseline (§9) is verified at preflight and while the controller runs. A deviation stops the controller (HANDBACK). While the controller is enabled, the integration's critical setting changes (charge voltages, charge current, mode, PowerAssist, UPS) are refused. |

### 7.7 Fail-safe tests

Each row of §7.2 and §7.3 gets a test in `test_health.py` / `test_failsafe.py`:

- SmartShunt `unavailable` → `SAFE_HOLD` within one cycle.
- SmartShunt stops reporting (no `last_reported` update) → `SAFE_HOLD` after
  `stale_timeout_s`.
- SmartShunt keeps reporting the same SoC while VE.Bus shows 20 A discharge →
  `FROZEN` → `SAFE_HOLD`.
- SoC jumps from 60 % to 5 % → `IMPLAUSIBLE` → `SAFE_HOLD`, no `RECHARGE`.
- SmartShunt voltage 0.8 V off the Multi's → `IMPLAUSIBLE`.
- Ferroamp grid power lost in profile B → `DEGRADED`, `surplus_w` ramps to 0.
- Ferroamp export drops from 2 kW to 0 in one step → `surplus_w` falls at the faster
  rate, never below 0.
- PV power lost → no change.
- VE.Bus stale → `HANDBACK` (hold setpoint) while writes get through, `RELEASE` when
  the link is lost. 0 W is never written (K1).
- Exception inside `compute()` → `HANDBACK`.
- Control loop blocked → the watchdog triggers `HANDBACK`.
- No setpoint below `grid_target_w` is ever produced, for any input (property test).
- Recovery: inputs `OK` for 3 cycles / 60 s → back to `NORMAL` (with `auto_resume`).
  From `HANDBACK` only after the resume button or 5 minutes, depending on settings.

### 7.8 Optional: independent AC-in meter

A separate energy meter on the Multi's AC input (not built into the Multi) can be
added as an **independent check**:

- It verifies the sign during the self-test without relying on the Multi's own
  measurement.
- It detects sustained export independently. Export beyond the accepted transient
  (for example < −50 W for more than 5 s) → `HANDBACK`.
- It is more accurate than the Multi's measurement at low power, so `grid_target_w`
  could be set closer to 0.

Not required, since all loads are on AC-out and the Multi measures its own AC-in.

### 7.9 Scenario matrix

Every scenario the controller must handle, how the Multi reacts on its own, what the
controller does, and which fail-safe level (§7.3) applies. All rows assume profile A
or B, ESS, `ess_disable_feed_in` on and grid code EN 50549-1.

Rows marked **(verify)** describe how ESS normally behaves with a GX device and must be
confirmed on this Multi without one (§12).

#### 7.9.1 Normal operation (grid present, all inputs healthy)

| # | Scenario | The Multi | The controller | Level |
|---|---|---|---|---|
| N1 | PV > load, battery not full | The MPPT supplies the load through the Multi and charges the battery. AC-in ≈ `+grid_target_w`. | `NORMAL`, constant setpoint | NORMAL |
| N2 | PV > load, battery full | The MPPT throttles itself; surplus PV is curtailed. No export. AC-in ≈ `+grid_target_w`. | `NORMAL`. Profile B takes no house surplus at SoC 100 %. | NORMAL |
| N3 | PV < load | The battery covers the deficit. AC-in ≈ `+grid_target_w`. | `NORMAL` | NORMAL |
| N4 | Night, no PV | The battery carries the load | `NORMAL` until SoC reaches `min_soc` | NORMAL |
| N5 | SoC reaches `min_soc` | The grid carries the load through AC-in. No battery discharge. | `HOLD`: setpoint = AC-out + `grid_target_w` | NORMAL |
| N6 | SoC below `min_soc − hysteresis` | The grid carries the load and slow-charges the battery | `RECHARGE`: setpoint = AC-out + `slow_charge_w` | NORMAL |
| N7 | The house exports (profile B) | Takes more from AC-in: the loads run on the grid and the battery charges from the house's surplus | `absorbing_surplus`: setpoint raised slowly (§6.3) | NORMAL |
| N8 | Sudden load increase | Brief extra import for about a second, then back to `+grid_target_w` | Nothing | NORMAL |
| N9 | Sudden load drop | **Brief export**, a few Wh at most, before the regulation catches up | Nothing. Accepted (§2). Logged if the independent meter (§7.8) is fitted. | NORMAL |
| N10 | Load above the inverter's rating (> about 2.4 kW) | Grid and inverter supply in parallel. The grid share is limited by the AC input current limit; beyond that, overload. | Nothing. Size the AC input current limit correctly. | NORMAL |
| N11 | Overload alarm from the Multi | Warns, then switches off if it persists, and tries to restart | `HANDBACK`, critical repair issue | HANDBACK |

#### 7.9.2 Grid events

| # | Scenario | The Multi | The controller | Level |
|---|---|---|---|---|
| G1 | Grid outage | Opens the input relay within milliseconds (anti-islanding) and keeps running as an inverter. The loads see < 20 ms. The setpoint has no effect. | Shows `island`. Stops writing setpoints. | NORMAL (island) |
| G2 | Long outage | Discharges the battery, probably **below `min_soc`**, down to the assistant's own limit or the DC low shutdown **(verify)**, then shuts down | Alarm on low SoC during the outage | NORMAL (island) |
| G3 | Grid returns | Waits until the grid is stable (the grid code's reconnect delay, often about 60 s), synchronises, closes the relay, resumes ESS | Resumes writing the setpoint once AC-in is connected again | NORMAL |
| G4 | Voltage or frequency outside the grid code's limits | Disconnects as in G1 | As G1 | NORMAL (island) |

#### 7.9.3 Battery events

| # | Scenario | The Multi | The controller | Level |
|---|---|---|---|---|
| B1 | Low battery voltage with the grid present | The ESS assistant has its own protection level (*sustain*, about 25 V for 24 V LiFePO4). Below it, the Multi stops discharging and slow-charges from the grid, independently of Home Assistant **(verify the level)**. | Should have gone to `HOLD` long before. If B1 happens in `NORMAL`, raise a warning: SoC and voltage disagree. | NORMAL (warning) |
| B2 | The BMS cuts **discharge** (low voltage: 20 V ±0.24 V at pack level, released at 21.6 V ±0.2 V, §3.1) | The DC side disappears. The Multi alarms and switches off or restarts. With the grid present it may go to passthru, but don't rely on it. | `HANDBACK`, critical repair issue | HANDBACK |
| B3 | The BMS cuts **charge** (high voltage, 29.2 V ±0.2 V, or cold, 0 °C ±5 °C, §3.1) | The chargers keep pushing into a disconnected battery. Voltage spikes; the MPPT and Multi may alarm. | Shouldn't happen with the charge voltages in §11. On a detected voltage spike: charge block by setpoint (§7.10), repair issue. | SAFE_HOLD |
| B4 | Battery below about 5 °C | The MPPT stops charging (VE.Smart Networking with the temperature sensor). The Multi still charges if the setpoint asks for it. | Charge block by setpoint below about 5 °C (§7.10, §8). **Not** `ess_disable_charge`. | NORMAL |
| B5 | Battery temperature sensor stale | No change in the Multi | Treated as "too cold": charge block by setpoint (§7.10, §8) | DEGRADED |

#### 7.9.4 Input failures (fail-safe, §7.2–7.3)

| # | Scenario | The Multi | The controller | Level |
|---|---|---|---|---|
| F1 | SmartShunt `unavailable` / `unknown` | No change | Voltage-based control with the Multi's VE.Bus voltage (`v_hold` / `v_resume`). Repair issue. | SAFE_HOLD |
| F2 | SmartShunt stops reporting (no `last_reported` within `stale_timeout_s`) | No change | As F1 | SAFE_HOLD |
| F3 | SmartShunt value frozen while VE.Bus shows battery current | No change | As F1 | SAFE_HOLD |
| F4 | SoC implausible (out of range, jump > 5 %, contradicts the voltage) | No change | As F1. No `RECHARGE` triggered by a bad SoC. | SAFE_HOLD |
| F5 | SmartShunt voltage differs from the Multi's by > 0.5 V | No change | As F1 | SAFE_HOLD |
| F6 | SoC not synchronised for > 14 days | No change | `min_soc` raised by 10 % until the next full charge | DEGRADED |
| F7 | Ferroamp grid power lost (profile B) | No change | Profile B behaves as A: `surplus_w` ramps to 0 | DEGRADED |
| F8 | Ferroamp export drops sharply | No change | `surplus_w` falls at the faster rate, never below 0 | NORMAL |
| F9 | MPPT PV power lost | No change | Ignored (optional input) | NORMAL |
| F10 | DEGRADED for longer than `degraded_timeout_s` | No change | Escalates | SAFE_HOLD |
| F11 | Inputs healthy again | No change | Back to `NORMAL` after 3 cycles (DEGRADED) or 60 s (SAFE_HOLD), if `auto_resume` | NORMAL |

#### 7.9.5 Control and communication failures

| # | Scenario | The Multi | The controller | Level |
|---|---|---|---|---|
| C1 | Home Assistant stops cleanly | Gets the release setpoint, then runs the ESS assistant's own fallback **(H1)** | Writes the release setpoint, stops refreshing | RELEASE |
| C2 | Home Assistant crashes or hangs | Keeps the last setpoint until the assistant's timeout, then its fallback **(verify time and behaviour)** | Can't act. The discharge cap in §7.4 bounds the damage. | — |
| C3 | MK3-USB unplugged | As C2 | RELEASE while the link is down; `HANDBACK` (hold setpoint) once it is back. Normal control needs an explicit action (K3). | RELEASE → HANDBACK |
| C4 | VE.Bus data stale (> 15 s) or link quality < 80 % | Depends on whether writes still arrive. Otherwise as C2. | Hold setpoint as long as writes get through; RELEASE if the link is lost | HANDBACK / RELEASE |
| C5 | Exception inside the controller | Keeps the last setpoint until the refresh stops, then as C2 | Caught: hold setpoint | HANDBACK |
| C6 | Control loop blocked (no cycle for `3 × update_interval_s`) | As C5 | The watchdog (§7.5) triggers HANDBACK | HANDBACK |
| C7 | `ess_active_setpoint` doesn't follow the written setpoint | Unknown: the writes don't take effect as intended | The watchdog (§7.5) triggers HANDBACK | HANDBACK |
| C8 | Sustained export beyond the accepted transient (independent meter, §7.8) | Feeds in. Sign error or regulation fault. | Immediate HANDBACK, critical repair issue | HANDBACK |
| C9 | Multi restarts (alarm, firmware, DC power loss) | ESS flags and setpoint reset to their defaults | Detected from the boot frames (K3). Feed-in flag re-written at once (S1), hold setpoint. Normal control needs an explicit action. A firmware change invalidates the self-test (S8). | HANDBACK |
| C10 | Home Assistant restarts | — | Starts in `off` (S5) | OFF |

**The three to verify first**, because the rest of the design depends on them:

1. What the ESS assistant does when the setpoint stops being refreshed, and after how
   long (C1, C2).
2. How deep the Multi discharges the battery during a grid outage (G2).
3. Which sustain / low-voltage level the assistant itself uses with the grid present
   (B1).

### 7.10 AC-out 1 continuity

AC-out 1 supplies the IT infrastructure, so **no control action may interrupt it or
restart the Multi**.

**Actions that don't affect AC-out 1** (all the controller uses):

- writing the ESS setpoint (a RAM variable);
- turning external control on or off, and the hold and release setpoints (§7.3);
- `ess_disable_feed_in` (always on);
- every fail-safe level (DEGRADED, SAFE_HOLD, HANDBACK).

**Actions the controller must never take** (S11):

| Action | Why |
|---|---|
| Changing the mode (*Off*, *Charger only*, *Inverter only*) | *Off* cuts AC-out. *Charger only* removes the UPS function: a grid outage then cuts AC-out. |
| The integration's *restart* | Power cycles AC-out 1 and AC-out 2 |
| Battery operational limits (`F` 9) | Turning them off again requires a restart (S4) |
| Settings that take effect only after a restart | They force a restart sooner or later |
| `ess_disable_charge` together with `ess_disable_feed_in` | With both on, the Multi goes to **passthru** (per the integration's documentation). Whether the inverter still takes over in a grid outage in passthru is unverified. Since feed-in is always disabled, `ess_disable_charge` is never used. |

**Charge block by setpoint.** When charging from the grid must be prevented (cold
battery, B4/B5; voltage spike, B3), the controller clamps the setpoint instead of
using the flag:

```python
if charge_blocked:
    sp = min(sp, inp.ac_out_power + cfg.grid_target_w)   # grid carries the loads, no grid charging
    surplus_w = 0                                         # profile B pauses
```

The battery is then neither charged from the grid nor discharged beyond what the
state machine allows. The MPPT's own low-temperature cut-off still stops solar
charging. The Multi stays in normal ESS operation, so the UPS function is unaffected.

**Scenarios that can still interrupt AC-out 1**, none caused by the controller:

| Scenario (§7.9) | Effect on AC-out 1 | Mitigation |
|---|---|---|
| G1/G4 grid outage or grid fault | Transfer in < 20 ms with *UPS function* on. IT power supplies normally ride through. | *UPS function* on (§11) |
| G3 grid returns | No interruption: the Multi synchronises before closing the relay | — |
| G2 long outage, battery empty | AC-out off at the DC low shutdown, back when the grid returns | Unavoidable. Alarm early on low SoC during an outage. |
| N10/N11 overload | The Multi switches off and restarts: AC-out off for a few seconds | Size the load and the AC input current limit |
| B2 BMS cuts discharge | DC lost: the Multi switches off | The Multi's DC low shutdown (22.4 V) and the ESS assistant's sustain level lie above the BMS's 20 V ±0.24 V (§3.1), so the BMS should never trip first. If it does, it releases only at 21.6 V ±0.2 V. **Peak current:** the Multi's 5.5 kW peak means about 250 A DC, close to the BMS's 250 A continuous rating. Unlikely with IT loads, but the BMS's peak trip current is unknown: the maker's documents don't state it (§12). |
| B3 BMS cuts charge | Voltage spike, possible high DC voltage alarm and shutdown | Charge voltages (28.6 V, within the maker's 28.8 V ±0.2 V) are at least 0.4 V below the lowest point of the BMS's over-charge protection, 29.2 V ±0.2 V (the maker's series manual, §3.1). The maker gives pack-level values only, so a badly unbalanced pack could trip earlier. |
| Commissioning (§9) | Installing the ESS assistant, changing the grid code, firmware updates and sometimes *Send settings* in VE.Configure restart the Multi | One-off. Do it in a planned maintenance window with the IT loads prepared. |

## 8. Replacing DVCC (charge current)

**Constraint: the MPPT is read-only.** Home Assistant can read the MPPT's data over
Bluetooth (Instant Readout, §8.1) but cannot control it. Only the Multi is controlled. This is by design and
not a blocker: with feed-in disabled, ESS doesn't need to control a DC-coupled MPPT.
On a GX device, MPPT control is only used for DC-coupled feed-in and DVCC, and we use
neither.

What the MPPT handles on its own, configured once in VictronConnect:

| Function | How |
|---|---|
| Charge voltages | 28.6 V / 27.0 V (§11.2). **Must be kept identical to the Multi's by hand**, since no DVCC aligns them. |
| Full battery | Reaches absorption/float and throttles PV by itself. No export, no control needed (N2). |
| Maximum charge current | Its own setting, 30 A |
| Low temperature | Its own cut-off at 5 °C, active only with a temperature source in the VE.Smart network. There is none (§11.2); the room stays ≥ 10 °C. The BMS protects at 0 °C ±5 °C (§3.1). |

How charging is limited without DVCC:

1. **Static limits:** the sum of the chargers' own limits stays within the battery's
   limit. The Multi charger at 40 A plus the MPPT at 30 A gives 70 A at most, against
   the battery's 250 A max and 40 A recommended. Acceptable for LiFePO4, and the worst
   case (the Multi charging at full current while the sun is strong) is short.
2. **The Multi's share is controlled:** the controller can lower the Multi's charging
   with the setpoint (profile B's `max_charge_w`, `slow_charge_w`) or stop it with the
   charge block (§7.10). The MPPT's share can't be changed from Home Assistant.
3. **Low temperature:** the MPPT stops by itself through VE.Smart Networking. The
   Multi receives no battery temperature from it, so the controller applies the
   charge block (§7.10) below about 5 °C. **If the battery space can freeze, a battery
   temperature sensor is required (V7)**: the controller can't stop the MPPT, so
   without the sensor and VE.Smart Networking the MPPT would charge a frozen battery
   and only the BMS would remain. A stale temperature sensor counts as "too cold" (charging disabled),
   following principle 1. As the last line, the battery's BMS has its own
   low-temperature charge protection, at 0 °C ±5 °C (§3.1). With that tolerance it
   may not act until −5 °C, so it is no substitute for the 5 °C limits above.
4. **Monitoring only:** the MPPT's state (bulk/absorption/float, errors) and PV power
   are read for diagnostics and plausibility. A MPPT error raises a repair issue but
   doesn't change the controller's level, since the Multi and the battery keep working
   without solar.

### 8.1 Bluetooth (Victron BLE) as the data path

The SmartShunt and the MPPT are read with Home Assistant's built-in **Victron BLE**
integration. It listens to the devices' encrypted **Instant Readout** advertisements.
It is enough for the controller, with these consequences:

| Topic | Consequence for the design |
|---|---|
| **Read-only** | Instant Readout is one-way. Nothing can be written to the SmartShunt or the MPPT, which matches §8. |
| **Data available** | SmartShunt: voltage, current, SoC, consumed Ah, remaining time, alarm, and the Aux value (temperature when Aux is set to temperature). MPPT: battery voltage and current, PV power, yield, charge state, error. **"Time since last full charge" is not included**, so the controller tracks the SoC drift itself (§7.2). |
| **`unavailable` comes late** | Home Assistant marks a passive Bluetooth device unavailable only after a long silence (on the order of 15 minutes). **The `unavailable` state can't be the fail-safe trigger.** The `STALE` check on `last_reported` (§7.2, `stale_timeout_s` = 30 s) is what catches a lost device. |
| **Update rate** | Advertisements arrive about every second or two when reception is good, which is ample for a 5 s loop. Weak reception gives gaps; `stale_timeout_s` must tolerate a few missed advertisements (30 s does). |
| **Single point of failure** | Both devices depend on the same Bluetooth receiver (the Home Assistant host's adapter or an ESPHome Bluetooth proxy). If it fails, the SmartShunt and the MPPT go stale **at the same time**. The controller then goes to SAFE_HOLD on the Multi's own VE.Bus voltage (F1/F2), which still works because VE.Bus uses the MK3, not Bluetooth. Optionally, two Bluetooth proxies near the battery give redundancy. |
| **Encryption keys** | Each device's Instant Readout key comes from VictronConnect. Instant Readout must be enabled on both devices (commissioning, §9.2 step 8). A device reset or a new key silently stops the data, which the `STALE` check catches. |
| **VE.Smart Networking** | It uses the same radio. Confirm that Instant Readout and VE.Smart Networking run at the same time (§12). |
| **Verification** | Before `health.py` is built, log a few hours of `last_reported` and `last_changed` for the SmartShunt SoC with a constant SoC, to confirm that `last_reported` advances (V10). If it doesn't, use the SmartShunt's current or voltage, which change constantly, as the freshness signal for the device. |

## 9. Commissioning: settings baseline and hardware verification

### 9.1 Why a settings baseline

Most of the Multi's configuration lives in its own memory and **can't be set through
`victron_vebus`**. It must be set with Victron's software (VE.Configure, VictronConnect)
and saved in the Multi **before** the Multi is connected to Home Assistant and the ESS
controller is taken into use.

What the integration can and can't do today (from the repo's `CLAUDE.md` backlog and
feature list):

| Category | Settings |
|---|---|
| **Writable by the integration** (RAM or permanent) | Absorption and float voltage, charge current, AC input current limit, PowerAssist, weak AC input, UPS function, solar & wind priority, mode, ESS setpoint and flags |
| **Readable only** | Maximum absorption time, charge characteristic, low battery shutdown and restart voltage, inverter output voltage |
| **Planned (1.2), not yet available** | Absorption time, low battery shutdown/restart, battery capacity, charge curve, dynamic current limiter, accept wide input frequency, AES |
| **Never possible over the MK3** | Installing or configuring assistants (ESS), grid code and loss-of-mains settings, ground relay, the lithium / VE.Bus BMS options, system configuration, firmware updates, configuration files, 50/60 Hz, settings behind a higher access level |
| **Not mapped** | Virtual switch conditions, repeated absorption time/interval, pre-alarm offset, assist current boost factor |

**Rule:** the baseline is set **only** with Victron's software, even the settings the
integration could write. The integration and the controller only **verify** it (§9.3,
S12). This keeps one source of truth, and a Home Assistant mistake can't silently
change the battery's charge voltages.

### 9.2 Order of work

Do this in a **planned maintenance window**: several steps restart the Multi, which
interrupts AC-out 1 (§7.10).

1. **Release the MK3.** Disable the `victron_vebus` config entry in Home Assistant.
   Only one program can use the MK3 at a time.
2. **Back up.** In VE.Configure, save the current settings to a file (`.rvsc`).
3. **Update the VE.Bus firmware** to the latest version. **An update resets all
   settings to factory defaults**, so it comes before the configuration.
4. **Configure every tab** in VE.Configure according to the baseline in §11.1.
5. **Install the ESS assistant** and select grid code **EN 50549-1**. Changing the
   grid code normally requires a password from a Victron dealer. Record every value
   the assistant wizard asks for (battery type, sustain and cut-off voltages) in the
   baseline.
6. **Send the settings.** The Multi restarts.
7. **Save the new settings to a file** and keep it as the reference baseline, for
   example `docs/baseline/multiplus-ii.rvsc` in a private location.
8. **Configure the MPPT and the SmartShunt** in VictronConnect according to §11.2 and
   §11.3. Set up VE.Smart Networking and, if the battery space can freeze, the
   temperature sensor. Enable **Instant Readout** on both and add them to Home
   Assistant's Victron BLE integration with their encryption keys (§8.1).
9. **Update the notification to the grid operator** if required (§12).
10. **Reconnect Home Assistant.** Enable the config entry, run *Reconfigure → ESS
    controller*. The preflight (§5.4) includes the baseline check (§9.3), followed by
    the self-test.
11. **Manual verification** (§9.4), then normal operation.

After any later change made with VE.Configure, repeat steps 1, 7 and 10: the controller
must be re-enabled and the baseline re-checked.

### 9.3 Baseline check (preflight and runtime)

**Readable settings** are checked against fixed safety rules, not only against a
snapshot:

| Setting | Rule |
|---|---|
| Absorption voltage | 28.0–28.6 V |
| Float voltage | 26.8–27.2 V, and below absorption |
| Charge current | ≤ 40 A |
| Maximum absorption time | ≤ 2 h |
| Charge characteristic | Fixed (if readable) |
| Low battery shutdown | ≥ 22.0 V |
| Low battery restart | ≥ shutdown + 1 V |
| UPS function | on |
| Solar & wind priority | off |
| ESS assistant | found |
| `ess_disable_feed_in` | on |
| `ess_disable_charge` | off (§7.10) |

**When the controller is enabled**, the values read are also stored as a snapshot.
Any later change → `HANDBACK` and a repair issue that names the setting.

**When it is checked:** at preflight, every 10 minutes, and after every Multi restart
(C9).

**Settings the integration can't read** (grid code, ground relay, virtual switch,
the ESS assistant's parameters, the lithium option): the user confirms them with a
checklist in Reconfigure step 5 ("I have set these in VE.Configure: …"), and the
confirmation is stored with the date in the diagnostics.

### 9.4 Manual verification before the first self-test (supervised)

The self-test (§5.4) automates most of this. Do it by hand once first.

**H1 — the gate test (do first, review finding K2).** With the ESS assistant installed
and no GX device on the bus, find out:

- what the Multi does after power-on **before** anything is written over the MK3;
- what it does when the setpoint stops being refreshed, and after how long;
- what it does with setpoint 0 W (expected: the battery carries the whole load);
- whether it still switches to the inverter in a grid outage in each of those states
  (pull the AC-in breaker with a test load on AC-out 1). **This decides whether AC-out
  1 is protected while Home Assistant is down.**
- whether the ESS assistant accepts setpoints from the MK3 at all without a GX device.

Record the results in `docs/ANALYSIS.md`. If the assistant rejects MK3 setpoints, or
its fallback loses the UPS function, the ESS approach is not viable and the design
falls back to mode switching without ESS (relay open/closed, hardware watchdog on
AUX1), as discussed before the ESS decision.

Then:

1. With `tools/vebus_cli.py ess-setpoint`, write **+100 W**, then **+300 W**, with a
   small load on AC out and the battery not full. Confirm that grid import goes **up**
   (sign check).
2. Write `+grid_target`, for example 30 W, with a 400 W load. Confirm the battery
   supplies about 370 W.
3. Stop refreshing. Measure how long until the assistant falls back and what it falls
   back to. Record this in `docs/ANALYSIS.md`.
4. Turn on `ess_disable_feed_in`, write −200 W and confirm there is **no export**.
5. Switch a large load off and on, and record the size and length of any transient
   export on AC-in.
6. Unplug the MK3 while external control is on. Confirm safe behaviour.
6b. Restart the Multi while external control is on. Confirm that the integration
   detects it, re-writes the feed-in flag and goes to HANDBACK (K3, S1).
7. Only then enable the controller in `optimized` mode, first with a high `min_soc`
   (for example 60 %).
8. Test the fail-safes live: disable the SmartShunt integration in Home Assistant and
   confirm `SAFE_HOLD` and the repair issue; re-enable it and confirm recovery.
9. Profile B: watch Ferroamp and the Multi together on a sunny day. Confirm that
   Ferroamp's battery and ACE are unaffected and that the system doesn't oscillate.

## 10. Testing

- Unit-test the state machine, the surplus filter and the health checks as pure
  functions: SoC sweeps, hysteresis edges, clamps, and every fail-safe path (§7.7).
- Integration tests with fake entity states, using the HA test harness, including
  `last_reported` handling.
- Optionally extend `tests/vebus/simulator.py` with a simple plant model (battery SoC,
  AC load, PV, house export, assistant fallback timer) for closed-loop tests.

## 11. Settings baseline

**State on 2026-12-05: the Humsienk battery is installed and configured, ESS is
postponed.** The Multi runs **without the ESS assistant** and with grid code *None*
(path C): it passes the grid through to the loads, charges the battery and inverts only
when the grid is lost. The values below are what is set now. Values for ESS are kept
in §11.1.1 for later and are **not** sent. The owner's requirement for this baseline:
every value is backed by a Victron source or the battery maker's datasheet; where it is
an own choice, it says so.

Battery maker ([datasheet HS24V200AH250PLUS v1.0](https://cdn.shopify.com/s/files/1/0929/0894/5687/files/HS24V200AH250PLUS_-V1.0-2025.12.29.pdf?v=1791205283)):
charge voltage 28.8 V ±0.2 V (CC/CV), 40 A recommended and 250 A max continuous charge
current, 100 A recommended and 250 A max continuous discharge current, 20 V discharge
cut-off, charge temperature 0–55 °C, discharge −20–60 °C, 6000 cycles at 80 % DoD. It
lists a BMS low-temperature charge protection but no trip temperature, no BMS
over-voltage limit, no float voltage and no peak discharge current.

The maker's *24V Batteries Series User Manual* fills in the BMS levels (all of the
maker's data is in §3.1): over-charge protection at 29.2 V ±0.2 V, over-discharge at
20 V ±0.24 V with release at 21.6 V ±0.2 V, and low-temperature charge protection at
0 °C ±5 °C with release at 2 °C ±5 °C. The float voltage and the peak discharge
current are in neither document.

The storage building never goes below 10 °C (owner, 2026-12-05; 16 °C measured).

Sources used below:
[ESS configuration](https://www.victronenergy.com/media/pg/Energy_Storage_System/en/configuration.html),
[ESS system design](https://www.victronenergy.com/media/pg/Energy_Storage_System/en/system-design.html),
[ESS depth of discharge](https://www.victronenergy.com/media/pg/Energy_Storage_System/en/controlling-depth-of-discharge.html),
[ESS FAQ](https://www.victronenergy.com/media/pg/Energy_Storage_System/en/frequently-asked-questions.html),
[grid codes and LOM](https://www.victronenergy.com/live/ve.bus:grid-codes-and-loss-of-mains-detection),
[VE.Configure grid settings](https://www.victronenergy.com/media/pg/VEConfigure_Manual/en/grid-settings.html),
[MPPT 100/30 operation](https://www.victronenergy.com/media/pg/Manual_SmartSolar_MPPT_100-30__100-50/en/operation.html),
[MPPT 100/30 configuration](https://www.victronenergy.com/media/pg/Manual_SmartSolar_MPPT_100-30__100-50/en/configuration-and-settings.html),
[MPPT 100/30 installation](https://www.victronenergy.com/media/pg/Manual_SmartSolar_MPPT_100-30__100-50/en/installation.html),
[SmartShunt settings](https://www.victronenergy.com/media/pg/SmartShunt/en/all-features-and-settings.html).

### 11.1 MultiPlus-II (VE.Configure, sent 2026-12-05)

**General**

| Setting | Value | Note |
|---|---|---|
| System frequency | 50 Hz | |
| AC input current limit | **9.0 A** | Owner's choice. In ESS it caps what the grid can supply in `HOLD`/`RECHARGE` (N10); above it PowerAssist takes the rest from the battery. |
| Overruled by remote | off | |
| Dynamic current limiter | off | Generator function |
| External current sensor | off | |
| Enable battery monitor | **on** | The ESS assistant turns it on (ESS configuration §5.2 step 4). Not used by the controller: it doesn't see the MPPT's current, so its SoC drifts. SoC comes from the SmartShunt. |
| SoC when bulk finished | 95 % | |
| Battery capacity | **200 Ah** | |
| Charge efficiency | **0.98** | Own choice; the datasheet gives 100 % at 0.2 C. |

**Grid**

| Setting | Value | Note |
|---|---|---|
| Country / grid code | **None** (for now) | See §11.1.1 for ESS. Once sent, changing or removing a grid code needs a password (VE.Configure). |
| Accept wide input frequency range | on | |
| AC low disconnect / connect, high connect / disconnect | 180 / 187 / 265 / 270 V | Defaults; set by the grid code once one is chosen. |
| UPS function | **on** | VE.Configure: "UPS Function determines whether the Multi should be critical of the distortion in the supply waveform." The transfer time (< 20 ms, §7.10) is **not** confirmed from a Victron source yet. |

**Inverter**

| Setting | Value | Note |
|---|---|---|
| Inverter output voltage | 230 V | |
| Ground relay | on | On this tab on this firmware. |
| PowerAssist | on, boost factor 2.0 | |
| DC input low shut-down / restart / pre-alarm | **22.4 / 25.0 / 24.0 V** | Own choice, above the BMS's 20 V. VE.Configure proposes restart = shut-down + 1.5 V and pre-alarm = shut-down + 0.5 V (23.9 / 22.9 V); kept higher because an empty LiFePO4 battery rebounds to about 24.5–25 V without load, so a low restart would cycle the inverter. With the ESS assistant installed these three are ignored (ESS configuration §5.2 step 5). |
| Shut-down on SoC | off | The Multi's own SoC misses the MPPT current. |
| Do not restart after short-circuit | off | |
| AES | off | |

**Charger**

| Setting | Value | Note |
|---|---|---|
| Enable charger | on | |
| Weak AC input / Stop after excessive bulk | off / off | |
| Lithium batteries | **on** | Must match the battery type in the ESS assistant (ESS configuration §5.2). |
| Configured for VE.Bus BMS | **off** | The battery has no Victron BMS. |
| Disable VSense | off | |
| Charge curve | Fixed | Own choice, so that the 2 h is exact |
| Absorption / float voltage | **28.60 V / 27.00 V** | 28.6 V is the low end of the maker's 28.8 V ±0.2 V. Victron's LiFePO4 default is 28.4 V, adjustable "if the battery manufacturer specifications advise otherwise" (MPPT operation §6.2). Same values as the MPPT. |
| Absorption time | 2 h | Victron LiFePO4 default (MPPT operation §6.2) |
| Repeated absorption | 1 h every 7 days | Own choice, for cell balancing |
| Charge current | **40 A** | Battery maker's recommendation |
| Stop charger below | **on, 5 °C** | Own choice, margin to the maker's 0 °C. Uses the Multi's battery temperature sensor (RAM 21). |
| Storage mode | not used | The ESS assistant disables it (ESS configuration §5.2). |
| Equalisation | off | |

**Virtual switch:** probably still the factory setting: *drive multifunctional (aux.)
relay*, inverted, set on the temperature, low-battery, overload and ripple pre-alarms
(an alarm relay). Nothing is wired to the relay. It was changed to *Do not use VS*
while preparing ESS, but that was not sent; confirm with *Get settings*. Set it to
*Do not use VS* together with the ESS assistant: "Virtual switch tab: do not use VS.
This enables adding an assistant." (ESS configuration §5.2 step 2). No *Ignore AC
input* conditions.

**Advanced:** *Limit internal charger to prioritize other energy sources* (solar & wind
priority) **off**.

**Assistants:** none.

#### 11.1.1 For ESS later (not sent)

| Item | Value | Source / status |
|---|---|---|
| GX device | **Victron requires one**: "ESS requires at least: … one GX device" | [ESS introduction §2.6](https://www.victronenergy.com/media/pg/Energy_Storage_System/en/ess-introduction-and-features.html). Running ESS from Home Assistant over the MK3 is outside Victron's support (H1). |
| Grid code | Required even without export: "Where this setting is left as None, the system will not supply battery energy to support local AC loads while the grid is connected. It must be changed even where there is no intention to export DC energy to the grid." | ESS configuration §5.2. **Which** code applies in Sweden is for the grid operator to say; *Europe: EN50549-1:2019* was looked at. |
| AC input related settings | **Above selected gridcode plus LOM B (compliant)** | LOM is required with ESS, also without feed-in (grid codes FAQ Q4, ESS system design §3.7). "On the MultiPlus-II models, all grid codes use Type B" (grid codes §2.7). The "no LOM detection (not compliant)" option is only allowed with external anti-islanding equipment (§2.6). |
| Use AUX1 as disable FeedIn signal | **off** | Nothing is wired to AUX1. ESS FAQ Q26: feed-in "can be blocked unintentionally"; "clear the relevant grid code option if it is not wanted". Its behaviour with AUX1 open is not documented in what was read. |
| Other European grid code settings | as set by the grid code | Don't change. |
| Virtual switch | Do not use VS | ESS configuration §5.2 step 2 |
| Battery type | LiFePO4, no BMS communication | Wizard list not seen yet. |
| Sustain voltage | 25.0 V | Lithium, 24 V (ESS depth of discharge §6.3); exit 0.2 V above. |
| Dynamic cut-off | 26.00 / 25.00 / 24.60 / 24.00 V at 0.005 / 0.25 / 0.7 / 2 C | Victron's LiFePO4 16S values divided by two, as §6.2 says for 24 V. The curve "can be adjusted there". The owner wants to discharge to 5 % SoC; lower values for that have **no** Victron source and need a discharge log first. |
| Restart offset | wizard default, record it | Victron gives only 1.2 V for 48 V (§5.2). |

### 11.2 SmartSolar MPPT 100/30 (VictronConnect, set 2026-12-05)

| Setting | Value | Note |
|---|---|---|
| Battery voltage | 24 V | Auto-detected, checked before PV was connected (installation §4.6: battery first, verify, then PV). |
| Max charge current | 30 A | |
| Charger enabled | on | |
| Battery preset | User defined, expert mode on | |
| Absorption / float | **28.60 V / 27.00 V** | Same as the Multi. Victron's LiFePO4 preset is 28.4 / 27.0 V (operation §6.2); the table in §6.4 of the same manual gives float 26.4 V, so the manual contradicts itself. |
| Re-bulk voltage offset | 0.20 V | Victron LiFePO4 default (float − 0.1 V, ×2 for 24 V, §6.2) |
| Absorption duration / time | Fixed, 2 h | §6.2 |
| Tail current | disabled (0 A) | §6.2: "so that the full absorption time is available for cell balancing" |
| Equalization | disabled | §6.2 |
| Temperature compensation | disabled | §6.2 |
| Low temperature cut-off | on, 5 °C | **Inactive**: "only active when the solar charger is part of a VE.Smart network and is receiving a battery temperature reading" (configuration §5.5). There is no temperature sensor on the SmartShunt and none is needed while the room stays ≥ 10 °C. |
| VE.Smart Networking | network *Förrådet* with the SmartShunt | Battery voltage sense from the SmartShunt. No temperature. |

Without DVCC the Multi (40 A) and the MPPT (30 A) can charge at up to 70 A together:
below the 250 A maximum, above the 40 A recommendation.

In path C the Multi keeps the battery full from the grid, so the MPPT mostly sits in
float and the solar is only used after an outage. Victron's documented way for
DC-coupled PV to supply the loads while the grid is present is ESS: "When it is
disabled, the PV power is still used to supply the AC loads" (ESS system design §3.6,
about DC-coupled feed-in on the GX device).

### 11.3 SmartShunt 300 A (VictronConnect, set 2026-12-05)

| Setting | Value | Note |
|---|---|---|
| Battery capacity | 200 Ah | |
| Charged voltage | 27.8 V | Victron, lithium 24 V |
| Discharge floor | 5 % | Owner's choice; only affects time-to-go. Victron: "for lithium set it lower" (no number). |
| Tail current | 4 % | Default |
| Charged detection time | 3 min | Default |
| Peukert exponent | 1.01 | Victron: 1.01 for lithium if unknown |
| Charge efficiency factor | 98 % | Own choice |
| Current threshold / time-to-go period | 0.10 A / 3 min | Defaults |
| Battery SoC on reset | Keep SoC | |
| Current direction | Normal | Check: positive while charging |
| Aux input | not used | No temperature sensor. |
| Synchronised | **not yet** | Showed 100 % after setup; synchronises at the first full charge (above 27.8 V and below 8 A for 3 min). |

### 11.4 Controller (owner's choices, for when it is built)

- Discharge to **5 % SoC**: `min_soc` 5 %, `soc_hysteresis` 2 % (`HOLD` at 5 %,
  `RECHARGE` at 3 %, back to `NORMAL` at 7 %). With 5 % hysteresis `RECHARGE` would
  start at 0 %. The SoC-drift rule (§7.2) still raises `min_soc` by 10 % after 14 days
  without a full charge. Until the controller runs, nothing enforces 5 %.
- **No feed-in to the grid.** Only solar and battery before grid for the AC-out loads.

## 12. Open questions

- **ESS without a GX device is not supported by Victron**, but the control path over
  the MK3 is documented by Victron. The sources, the alternatives and the reasons for
  the choice are in [ESS without a GX device](ess-without-gx.md).
- **Disable feed-in also stops discharge** (resolved by reading, to be confirmed in
  H1). Victron: "1: … the inverter will not feed power into the grid and the battery
  will not discharge." The flag is therefore the HOLD actuator, and "no export" rests
  on the setpoint never being negative: [ESS without a GX device](ess-without-gx.md)
  §3.3, §5 and §6.
- Whether the assistant feeds in excess solar when the battery is full, without a GX
  device to switch that off ([ESS without a GX device](ess-without-gx.md) §6, T9).
- Which grid code the grid operator requires (the choice is locked once sent).
- Dynamic cut-off values for discharging to 5 % SoC (§11.1.1): no Victron values;
  needs a discharge log.
- The MultiPlus-II transfer time with *UPS function* on, from a Victron source.
- **H1 (gate, §9.4):** the ESS assistant's behaviour without a GX device — at
  power-on, at 0 W, when the refresh stops, and in a grid outage in each of these
  states — and whether it accepts MK3 setpoints at all. §7.3, §7.4 and §7.10 depend
  on it.
- The default value of `ess_disable_feed_in` after a Multi restart (V6).
- The size and length of the transient export when a large load switches off (§5.4,
  step 5).
- Whether the Victron BLE integration writes a state for every advertisement, so that
  `last_reported` advances even when the value is unchanged (V10, §8.1).
- Whether Instant Readout and VE.Smart Networking work at the same time on the
  SmartShunt and the MPPT.
- Which Ferroamp entity is the best export signal (EnergyMeter total power or per
  phase), its sign convention and update rate.
- The right voltage limits for profile D on this battery under typical loads (needs a
  discharge log; the datasheet curves in §3.1 are for 25 °C and fixed rates).
- What the grid operator requires when a second grid-parallel inverter is added to an
  installation that already has Ferroamp.
- The battery BMS's peak (short-time) discharge trip current, compared with the
  Multi's peak of about 250 A DC (§7.10). Neither the datasheet nor the manual states
  it (§3.1), so it has to be asked of the maker.
- Which settings the integration can actually read on this Multi's firmware, for the
  baseline check (§9.3).

## 13. Future work (noted, not designed yet)

### 13.1 Smart charging: spot price and house surplus

**The spot price part now has a plan: [Peak shaving on price](peak-shaving.md).** The
notes below are the original outline.

An optional layer **on top of** the ESS logic that decides *when* to charge the
Multi's battery, and from what:

- **Spot price:** charge from the grid when the price is low (night, windy hours) and
  avoid discharging the battery to save cheap hours for expensive ones. Inputs: a
  Nord Pool / spot price sensor with today's and tomorrow's prices.
- **The house's solar surplus:** prefer charging from Ferroamp's export (profile B)
  over grid charging. Possibly use a solar forecast to decide whether tomorrow's sun
  will fill the battery, so grid charging tonight isn't needed.
- **All Ferroamp sensors are already in Home Assistant** (EnergyMeter, PV, battery
  SoC and power), so no new data sources are needed for the house side.
- It should work by adjusting existing parameters (`min_soc`, `slow_charge_w`,
  `max_charge_w`, `keep_charged` mode) according to a plan, not by bypassing the
  state machine or the fail-safe layer. All rules in §2 and §7 still apply.
- To be designed later.

## 14. Design review log

### Review 1 (2026-12-02)

Reviewed against the design above and the integration's code (`coordinator.py`,
`vebus/client.py`). Verdict: **no fundamental blocker found**, provided H1 passes. The
design and the integration need the changes below. The pure logic, health checks and
tests can be built in parallel with H1.

**Critical**

| # | Finding | Resolution |
|---|---|---|
| K1 | "HANDBACK = 0 W" is unsafe: in ESS mode 3, 0 W means the battery carries the whole load, with no minimum SoC. The integration writes 0 W on unload and when control is turned off. | HANDBACK keeps a hold setpoint; RELEASE only on stop/link loss with a release value decided by H1 (§7.3). Integration change I1. |
| K2 | The Multi's behaviour with the ESS assistant and no GX device (power-on, refresh stopped, 0 W, grid outage in each state) is unknown. AC-out 1 continuity depends on it. | Gate test H1 (§9.4). Fallback design: mode switching without ESS. |
| K3 | The integration keeps `ess_control` on after an MK3 reconnect or a Multi restart, and only logs failed ESS writes. | Integration changes I2, I3; S14. |

**Important**

| # | Finding | Resolution |
|---|---|---|
| V1 | Users and automations can still change the ESS entities, the mode and the critical actions while the controller runs (`ess_disable_charge` → passthru). | Ownership lock S13, change I4 |
| V2 | The watchdog isn't independent of Home Assistant's event loop. | Stated as a limitation (§7.5) |
| V3 | `HOLD` with a fixed margin can still discharge the battery (the Multi's own consumption, measurement error). | `hold_trim` on battery power (§6.2) |
| V4 | Loads above the AC input current limit discharge the battery even in `HOLD`. | Preflight warning and repair issue (§6.2, §5.4) |
| V5 | Profile B could buy Ferroamp's *battery* energy when Ferroamp exports from its battery. | Extra Ferroamp conditions (§6.3) |
| V6 | `ess_disable_feed_in` probably returns to its default after a Multi restart. | Re-written every cycle (S1); default verified (§12) |
| V7 | Without a battery temperature sensor the MPPT can charge a frozen battery; the controller can't stop it. | Sensor required when the space can freeze (§8, preflight) |
| V8 | Profile D / SAFE_HOLD can oscillate: moving the load to the grid raises the voltage above `v_resume`. | `min_dwell_s` and `voltage_filter_s` (§5.6) |
| V9 | The SoC/voltage cross-check is fragile for LiFePO4's flat curve and wrong while charging. | Evaluated only at rest (§7.2) |
| V10 | `last_reported` depends on how the Victron BLE integration writes states. | Verify before building `health.py`; otherwise use a heartbeat entity (§12) |
| V11 | "Always start off" (S5) leaves the system in the Multi's fallback after every Home Assistant restart until someone acts. | Owner's decision: option `resume_after_ha_restart`, default off (§5.6) |

**Minor**

| # | Finding | Resolution |
|---|---|---|
| M1 | Entity selection by `entity_id` breaks when entities are renamed. | Entity registry IDs (§5.1) |
| M2 | Self-test step 4 needs to pause the automatic refresh. | Change I5 |
| M3 | Preflight didn't check that the battery operational limits are off. | Added (§5.4) |
| M4 | Long-frame sessions could delay the setpoint refresh. | Change I6 |
| M5 | The Multi's ~250 A DC peak is close to the BMS rating. | Ask the battery maker (§12) |

**Order of work after the review**

1. Hardware test H1 and the sign check (`vebus_cli.py`).
2. Integration changes I1–I7, each as its own PR.
3. `logic.py`, `health.py`, `surplus.py` and their tests (can start in parallel with 1).
4. The controller wiring, Reconfigure flow, self-test and preflight.
5. Profile B with the Ferroamp conditions last.

## 15. References

- Victron: [ESS mode 2 and 3](https://victronenergy.com/live/_export/xhtml/ess:ess_mode_2_and_3)
- Victron: [ESS Design and Installation Manual](https://www.victronenergy.com/upload/documents/Energy_Storage_System/6292-ESS_Design_and_Installation_Manual_-_VE_Bus-pdf-en.pdf)
- Victron: [VictronConnect configuration guide for VE.Bus products](https://www.victronenergy.com/upload/documents/VictronConnect_configuration_guide_for_VE.Bus_products/15296-VE_Bus_Configuration_guide-pdf-en.pdf)
- Victron: [Lithium Battery Smart manual](https://www.victronenergy.com/upload/documents/Lithium_Battery_Smart/15958-Manual_Lithium_Smart_Battery-pdf-en.pdf)
- Victron: [MPPT 100/30 & 100/50 manual](https://www.victronenergy.com/upload/documents/Manual_SmartSolar_MPPT_100-30__100-50/29694-MPPT_solar_charger_manual-pdf-en.pdf)
- Victron: [BMV/SmartShunt manual](https://www.victronenergy.com/upload/documents/SmartShunt/9172-Manual_BMV_and_SmartShunt-pdf-en.pdf)
- Victron: [VE.Smart Networking manual](https://www.victronenergy.com/upload/documents/VE.Smart_Networking/20723-VE_Smart_Networking-pdf-en.pdf)
- Victron: *Interfacing with VE.Bus products – MK2 Protocol 3.14*
- Home Assistant: [State objects (`last_reported`, `last_changed`, `last_updated`)](https://www.home-assistant.io/docs/configuration/state_object/)
- Community: [pv-baxi/esp32ess](https://github.com/pv-baxi/esp32ess) (ESS control without a GX device from an ESP32)
- Community: [Setting the setpoint over MK3-USB (Victron Community)](https://community.victronenergy.com/questions/154743/configuring-setpoint-on-multiplus-ii-via-mk3-usb.html)
- Battery: [Humsienk ORIGIN 24 V 200 Ah Plus (250 A BMS)](https://eu.humsienk.com/sv/products/24v-200ah-plus-lifepo4-battery-250bms?variant=52527306047767)
- Battery: [Humsienk datasheet HS24V200AH250PLUS, V1.0, 2025-12-29](https://cdn.shopify.com/s/files/1/0929/0894/5687/files/HS24V200AH250PLUS_-V1.0-2025.12.29.pdf?v=1791205283)
- Battery: [Humsienk 24V Batteries Series User Manual](https://cdn.shopify.com/s/files/1/0929/0894/5687/files/24V_Batteries_Series_User_Manual.pdf?v=1776238564)
