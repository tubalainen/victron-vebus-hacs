# Peak shaving on spot price — plan

[← Back to the README](../README.md) · [Documentation index](README.md) ·
[ESS without a GX device](ess-without-gx.md) · [ESS controller design](ess-controller.md)

Plan for a new feature, 2026-12-05. **Nothing is implemented.** It builds on the ESS
controller and uses the three actions of
[ESS without a GX device §5](ess-without-gx.md#5-the-control-model), so it depends on
the same hardware test (H1). The planner itself is pure calculation and can be built
and shown as advice before that (§9, phase 0).

## 1. What it does

In winter the sun gives little and the spot price is high for some hours every day.
The feature moves the loads' grid energy away from those hours:

- **charge** the battery from the grid when the price is low,
- **hold** it while the price is in between,
- let the battery **carry the loads** while the price is high,

and it never exports. In summer the same plan mostly says "self-consume", which is
plain ESS: the sun first, then the battery, the grid for the rest.

**No mode switching, no relays.** All three states are the ESS assistant's two flag
bits and its setpoint, written to RAM over the MK3 while the Multi stays connected to
the grid: "The internal transfer relay is closed when AC input is available."
([ESS mode 2 and 3][m23] §3.5). *Inverter only* and *ignore AC input* are not used.

### Names

Victron uses "peak shaving" for something else: "Peak shaving limits the power drawn
from, or fed into, the utility grid at the grid connection point." ([ESS
configuration][ess-conf] §5.14), a limit on *current*. What is planned here is what
Victron calls **scheduled charge levels** (charge from the grid in set time windows,
§5.15) and **Dynamic ESS** (a schedule from prices, [Dynamic ESS manual][dess]). Both
need a GX device, and Dynamic ESS also VRM and a grid meter ([prerequisites][dess-pre]).
The feature keeps the owner's name, "peak shaving", and means price peaks. Limiting
power peaks is a possible later addition (§9, phase 4).

## 2. Design principles, taken from Victron's Dynamic ESS

The feature is not Dynamic ESS and shares no code with it, but it follows the
documented behaviour where that fits a system without export:

| Victron ([Dynamic ESS manual][dess]) | Here |
|---|---|
| "The schedule is divided into intervals, and sets a target for each one."; the target SoC is "the battery level Dynamic ESS aims to reach by the end of that interval." | One action and one target SoC per price interval. |
| It "cycles the battery only when the financial benefit is greater than the cost of the cycle" (§1.1). | A cycle must pay for the conversion losses and the battery wear (§4). |
| Battery cost = "battery price in system's currency / (battery cycle life x battery capacity in kWh)"; "Values between 0,02 and 0,08 EUR/kWh are typical."; don't enter zero (§3.4). | The same setting, with the same formula in its description. |
| Prices are the day-ahead price put through a formula, for example "P x 1,21 + 0,11" for VAT and a fixed fee (§3.5.2); interval length 15 or 60 minutes. | A multiplier and an adder (or a template) turn the spot price into what a kWh really costs. 15-minute slots. |
| The consumption forecast comes from "the previous four weeks" (§1.1). | The loads' average power per time of day from Home Assistant's statistics of the AC-out energy sensor. |
| On a solar shortfall "it will not import from the grid to make up the difference"; it follows "the intent of the schedule rather than the schedule to the letter". | The plan gives permissions (may discharge, may charge up to a target). The controller never forces energy to hit a number. |
| "After 12 hours without a connection, the system reverts to standard ESS operation." (FAQ Q1) | Without valid prices for the current interval: plain self-consumption. |
| Restrictions: sell to grid No; "disable charging from grid" (§3.3–3.4). | Export is never planned. Grid charging can be switched off; then the plan only decides when the battery may discharge. |
| "BatteryLife works against Dynamic ESS and should be switched off." (§3.8) | Nothing to switch off: BatteryLife is a GX function. |
| Minimum SoC is "the floor that Dynamic ESS plans against." (§3.8) | `min_soc` (the owner's 5 %). |

## 3. Inputs

| Input | Source | Notes |
|---|---|---|
| Prices, today and tomorrow | A Nord Pool entity chosen in the options flow | Both common integrations are supported (below). |
| What a kWh costs | `price = spot × multiplier + adder` (or a template) | VAT, energy tax, the grid fee per kWh and the supplier's surcharge. Needed because the losses of a cycle are bought at the full price, not at the spot price. |
| SoC | The SmartShunt (already an input of the controller) | |
| Usable energy | 200 Ah × 25.6 V = 5.12 kWh; between `min_soc` and 100 % | 4.86 kWh with 5 %. |
| Load forecast | Statistics of *AC output energy*, average per slot of the day over the last 14 days | Fallback: the present filtered AC-out power. |
| Solar forecast (optional) | An energy forecast entity, or the MPPT's yield at the same time on the previous days | Without it, 0 is assumed: right in midwinter, pessimistic otherwise (the plan then charges from the grid although the sun would have done it). |
| Round-trip efficiency | A setting, default 75 %, later measured | See §4. |
| Battery cost per kWh | A setting | Victron's formula (§2). |

### The two Nord Pool integrations

| | Home Assistant's own [Nord Pool integration][ha-np] | The HACS integration [custom-components/nordpool][hacs-np] |
|---|---|---|
| Sensor state | "The current (hourly) energy price.", in `[Currency]/kWh`; "VAT and other additional costs are not included." | The current price, per kWh by default, VAT included by default, plus the configured additional cost |
| The whole day | Not in the sensor. The action [`nordpool.get_price_indices_for_date`][ha-np-idx] returns it with `resolution` 15, 30 or 60 minutes: per area a list of `start`, `end` (UTC) and `price` "in the requested currency per MWh" | Attributes `raw_today` and `raw_tomorrow`: lists of `start`, `end` (local time) and `value`; `tomorrow_valid` |
| Tomorrow | "typically released around 13:00 CET/CEST"; the binary sensor *Tomorrow price available* | "Prices become available around 13:00." |
| 15 minutes | The integration follows the market's change to 15-minute intervals | Not described in its README |

`prices.py` turns either into the same list of 15-minute slots (an hourly price fills
four slots) in one currency per kWh, and applies the cost formula. With the HACS
integration the multiplier is normally 1, since VAT and additions are already in the
values; with Home Assistant's own it carries the VAT.

## 4. When a cycle pays

To deliver 1 kWh to the loads from energy bought earlier, `1 / η` kWh must be bought,
and the battery wears by its cost per kWh `c`. Discharging at price `p_high` instead of
buying then is worth it when

```
p_high  >  p_low / η  +  c
```

- **η, round trip** (grid → battery → loads). Victron gives a maximum inverter
  efficiency of 94 % and a zero-load power of 13 W for the 24/3000/70
  ([specifications][mp2-spec]); the battery maker gives 96–99 % for discharge. No
  Victron figure for the charger or for the whole trip was found (the ESS manual has
  none). At the loads seen during commissioning (about 25–140 VA on AC-out) the 13 W
  alone is roughly 10–50 % of the load, so the real figure is well below the product of the
  maxima. **Default 75 %, an assumption.** Phase 0 measures it from the integration's
  energy sensors (battery energy charged and discharged, AC-out energy).
- **c, battery cost.** Victron's formula with this battery: price / (6000 cycles ×
  5.12 kWh). For a price of 8 000 SEK that is 0.26 SEK/kWh (the price is an example;
  the owner's own goes in).

Example with assumed numbers: bought at 0.60 SEK/kWh, η 75 %, c 0.25 SEK/kWh →
break-even at 0.60 / 0.75 + 0.25 = **1.05 SEK/kWh**. Hours above that are worth
covering from the battery; a day whose prices never exceed it is left alone.

**The saving scales with the load on AC-out.** At a constant 100 W the loads use
2.4 kWh a day. If half of it moves from 2.00 to 0.60 SEK/kWh, the gain in the example
is 1.2 kWh × (2.00 − 1.05) ≈ 1.1 SEK that day. Phase 0 shows the real figure for this
installation before anything is switched.

## 5. The planner

Pure Python, no Home Assistant imports (`planner.py`), like `logic.py`.

- **Horizon:** from now to the last known price (up to about 35 hours after tomorrow's
  prices arrive), in 15-minute slots.
- **State:** the stored energy between `min_soc` and 100 %, in steps of 1 %.
- **Per slot, one of three actions**, with the forecast load `L` and solar `S` (kWh):

  | Action | Battery | Bought from the grid |
  |---|---|---|
  | `self_consume` | + S − L / η_inv, not below the floor | the buffer (`grid_target_w`) and what the battery can't cover |
  | `hold` | + S | L (less the sun with PV-following hold) |
  | `charge` | + S + C × η_chg, not above `charge_max_soc` | L + C, with C up to `max_grid_charge_w` |

- **Cost:** bought energy × price, plus discharged energy × battery cost, plus a small
  penalty for changing action (so the plan doesn't flip every slot).
- **What is left at the end** is valued at what it costs to replace at the cheapest
  known price (`p_min / η_chg` per kWh). Otherwise every plan would empty the battery
  by the end of the horizon.
- **Method:** dynamic programming backwards over the slots, then forwards from the
  present SoC. About 140 slots × 96 levels × 3 actions: milliseconds.
- **Result:** per slot the action, the target SoC and the expected cost, plus the
  cost of the same horizon without the battery (the estimated saving).
- **Replanning:** when new prices arrive, every hour, and when the SoC is more than
  5 % from the plan.

The same planner covers the simple cases: with grid charging off it only chooses
between `self_consume` and `hold` (save the battery for the dearest hours); with a
flat price it always returns `self_consume`.

## 6. Execution, and how it fits the ESS controller

`select.ess_controller_mode` gets a fourth value:

| Mode | Behaviour |
|---|---|
| `off` | Control released. |
| `optimized` | Always SELF_CONSUME above `min_soc`: the sun and the battery first. |
| `price_optimized` | The plan's action for the current slot. |
| `keep_charged` | Backup only. |

The plan is a **request**. It enters the controller above the SoC state machine and
below everything that protects:

```
fail-safe level (inputs, link, watchdog)      can force HOLD or release
  └─ SoC limits (min_soc, RECHARGE)           can force HOLD or slow CHARGE
       └─ plan action for this slot           self_consume | hold | charge
            └─ action → flags + setpoint      ESS without a GX device §5
```

- `charge` ends when the slot's target SoC is reached; then `hold`.
- `self_consume` at `min_soc` becomes HOLD, as in `optimized`.
- No valid price for the present slot, or the plan older than 2 hours:
  `self_consume` (§2), with a repair issue after 12 hours.
- A change of action happens at slot boundaries, flags first (stop discharging before
  charging; allow discharging only after the charge setpoint is gone).
- Charging power: `setpoint = AC-out + max_grid_charge_w`, capped below the AC input
  current limit (9 A here) and by the Multi's charge current (40 A).
- Everything in [ESS without a GX device §6](ess-without-gx.md#6-no-export-what-ensures-it-and-what-doesnt)
  holds: no setpoint below `grid_target_w`, and HOLD and CHARGE can't export by
  construction.

**With Ferroamp in the house (profile B):** charging the Multi's battery raises the
house's load. If Ferroamp's battery answers that by discharging, energy only moves
from one battery to the other, with losses. Grid charging is therefore allowed only
while Ferroamp's battery is charging or idle (the same condition as for the surplus,
design §6.3, V5); otherwise the slot is executed as `hold`. Whether Ferroamp's own
price strategy and this one should be coordinated further is an open question (§10).

## 7. Entities and options

Sensors: plan action now, target SoC now, next charge start, next discharge start,
price now (after the formula), break-even price, estimated saving for the horizon,
measured round-trip efficiency. The whole plan is an attribute of one sensor, for a
chart. A binary sensor *prices OK*.

Options (numbers and switches): price entity, multiplier, adder (or template),
battery cost, round-trip efficiency, allow grid charging, `max_grid_charge_w`
(default 500 W), `charge_max_soc` (default 95 %), minimum price spread to act at all.

## 8. Tests

- `planner.py`: flat prices → no cycling; one cheap and one dear block → charge then
  discharge; spread below break-even → nothing; floor and ceiling respected in every
  slot; grid charging off; missing slots; 15-minute and hourly inputs; the plan never
  contains export; the estimated saving equals the difference of two simulated costs.
- `prices.py`: both integrations' formats, UTC and local times, DST days (23 and 25
  hours), MWh → kWh, the formula.
- Execution: plan → action under every fail-safe level; a stale plan; target reached
  early.

## 9. Phases

| Phase | What | Needs |
|---|---|---|
| **0 — advice only** | `prices.py`, `planner.py`, their tests, and the plan sensors without any control. Shows what the plan would do and the estimated saving, and measures the round-trip efficiency. Works in the present setup (no ESS). | Nothing. The Nord Pool entity and the cost formula. |
| **1 — hardware test** | H1 as revised in [ESS without a GX device §7](ess-without-gx.md#7-what-victron-doesnt-document-the-revised-h1); T6 (grid charging) and T5 (hold) are the ones this feature rests on. | The ESS assistant, the grid operator's answer on the grid code. |
| **2 — the controller with actions** | Changes R1–R4 of [ESS without a GX device §9](ess-without-gx.md#9-what-changes-in-the-code-and-the-design), mode `optimized`. | Phase 1 passed. |
| **3 — `price_optimized`** | The plan drives the actions (§6). | Phase 2 in stable use. |
| **4 — optional** | A solar forecast input; coordination with Ferroamp; limiting power peaks with the AC input current limit, which is Victron's peak shaving for a system without a grid meter ("Use this method for peak shaving in any system without a grid meter", [ess-conf] §5.14). | — |

Phase 0 is independent of everything else and answers whether the feature is worth
its cycles in this installation.

## 10. Open questions

- Which Nord Pool integration is installed, and the entity.
- The cost formula: VAT, energy tax, the grid fee per kWh, the supplier's surcharge.
- The battery's purchase price, for the battery cost.
- The typical load on AC-out over a day (the energy sensors will show it in phase 0).
- Is there a power tariff on the grid connection? Then grid charging at night must not
  raise the month's peak, and phase 4's power limit becomes more interesting.
- Ferroamp: does its battery follow a price strategy of its own?
- The efficiency of the Multi's charger and of the whole trip at these powers: no
  Victron figure found; measured in phase 0.

## 11. Sources

- Victron: [ESS mode 2 and 3][m23]; ESS manual, [configuration][ess-conf] (§5.14 peak
  shaving, §5.15 scheduled charge levels); Dynamic ESS manual, [introduction][dess],
  [prerequisites][dess-pre], [setup and configuration][dess-setup],
  [troubleshooting and FAQ][dess-faq]; MultiPlus-II 230 V, [technical
  specifications][mp2-spec]
- Home Assistant: [Nord Pool integration][ha-np],
  [`nordpool.get_price_indices_for_date`][ha-np-idx]
- [custom-components/nordpool][hacs-np] (README and `sensor.py`)
- Battery: Humsienk datasheet, see the [baseline](ess-controller.md#11-settings-baseline)

[m23]: https://www.victronenergy.com/live/ess:ess_mode_2_and_3
[ess-conf]: https://www.victronenergy.com/media/pg/Energy_Storage_System/en/configuration.html
[dess]: https://www.victronenergy.com/media/pg/Dynamic_ESS/en/introduction.html
[dess-pre]: https://www.victronenergy.com/media/pg/Dynamic_ESS/en/prerequisites.html
[dess-setup]: https://www.victronenergy.com/media/pg/Dynamic_ESS/en/setup-and-configuration.html
[dess-faq]: https://www.victronenergy.com/media/pg/Dynamic_ESS/en/troubleshooting.html
[mp2-spec]: https://www.victronenergy.com/media/pg/MultiPlus-II_230V/en/technical-specifications-mp-ii-230v.html
[ha-np]: https://www.home-assistant.io/integrations/nordpool/
[ha-np-idx]: https://www.home-assistant.io/actions/nordpool.get_price_indices_for_date/
[hacs-np]: https://github.com/custom-components/nordpool
