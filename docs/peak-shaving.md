# Peak shaving on spot price — plan

[← Back to the README](../README.md) · [Documentation index](README.md) ·
[ESS without a GX device](ess-without-gx.md) · [ESS controller design](ess-controller.md)

> [!IMPORTANT]
> **A plan and notes about one installation, not instructions for yours.** The price plan is optional and off by default. Other hardware, another
> battery, another country and another grid operator need other values. You act on
> anything here at your own risk: see
> [Risks, responsibility and disclaimer](disclaimer.md).

Plan for a new feature, 2026-12-05. It builds on the ESS controller and uses the three
actions of [ESS without a GX device §5](ess-without-gx.md#5-the-control-model), so
controlling the Multi depends on the same hardware test (H1).

> **Phase 0 is built (1.1.17): the plan as advice.** The integration reads the prices,
> makes the plan and shows it in sensors. **Nothing is sent to the Multi.** How to set
> it up, and what the sensors mean, is in [§11](#11-phase-0-as-built). It works
> without the ESS assistant. Since 1.1.18 the plan counts on the sun
> ([§11](#the-sun)).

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
| Prices, today and tomorrow | A Nord Pool entity chosen in the options flow | Phase 0 reads the HACS integration's sensor (below). Home Assistant's own integration needs an action call for the day's prices and is not read yet. |
| What a kWh costs | `price = spot × multiplier + adder` (or a template) | VAT, energy tax, the grid fee per kWh and the supplier's surcharge. Needed because the losses of a cycle are bought at the full price, not at the spot price. |
| SoC | The SmartShunt (already an input of the controller) | |
| Usable energy | 200 Ah × 25.6 V = 5.12 kWh; between `min_soc` and 100 % | 4.86 kWh with 5 %. |
| Load forecast | Statistics of *AC output energy*, average per hour of the day over the last 14 days | Fallback (fewer than 24 hours of statistics): the present AC-out power. |
| Solar forecast (optional, since 1.1.18) | A solar forecast integration (the forecast it gives the Energy dashboard), and where that says nothing the solar charger's own power per hour of the day over the last 7 days | Without either, 0 is assumed: right in midwinter, pessimistic otherwise (the plan then charges from the grid although the sun would have done it). Details in [§11](#the-sun). |
| Round-trip efficiency | A setting, default 75 % | An assumption until it is measured in the hardware test, see §4. |
| Battery cost per kWh | A setting | Victron's formula (§2). |

### The two Nord Pool integrations

| | Home Assistant's own [Nord Pool integration][ha-np] | The HACS integration [custom-components/nordpool][hacs-np] |
|---|---|---|
| Sensor state | "The current (hourly) energy price.", in `[Currency]/kWh`; "VAT and other additional costs are not included." | The current price, per kWh by default, VAT included by default, plus the configured additional cost |
| The whole day | Not in the sensor. The action [`nordpool.get_price_indices_for_date`][ha-np-idx] returns it with `resolution` 15, 30 or 60 minutes: per area a list of `start`, `end` (UTC) and `price` "in the requested currency per MWh" | Attributes `raw_today` and `raw_tomorrow`: lists of `start`, `end` (local time) and `value`; `tomorrow_valid` |
| Tomorrow | "typically released around 13:00 CET/CEST"; the binary sensor *Tomorrow price available* | "Prices become available around 13:00." |
| 15 minutes | The integration follows the market's change to 15-minute intervals | Not described in its README, which says "hourly" (version 0.0.18). Its code lists the intervals as the price service delivers them, each with its own `start` and `end` |

`prices.py` turns the records into 15-minute slots from each record's own `start` and
`end` (an hourly price fills four slots), in one currency per kWh, and applies the cost
formula. It reads the sensor's `unit` attribute (kWh, MWh or Wh) and takes the currency
from its unit of measurement, so *SEK/kWh* and *Öre/kWh* both work.

With the HACS integration, VAT is included by default (its option *VAT*, default on)
and its *additional costs* template is added if one is set; then the multiplier is 1.
**Whatever the sensor doesn't include belongs in the adder:** energy tax, the grid fee
per kWh and the supplier's surcharge. They don't change which hours are cheap, but
they raise every price, and the losses of a cycle are bought at the full price. With
the adder at 0 a cycle looks better than it is.

## 4. When a cycle pays

To deliver 1 kWh to the loads from energy bought earlier, `1 / η` kWh must be bought,
and the battery wears by its cost `c` per kWh taken out of it. Discharging at price
`p_high` instead of buying then is worth it when

```
p_high  >  p_low / η  +  c / √η
```

(`√η` is the discharging half of the round trip: the wear counts per kWh out of the
battery, and `√η` of it reaches the loads.)

- **η, round trip** (grid → battery → loads). Victron gives a maximum inverter
  efficiency of 94 % and a zero-load power of 13 W for the 24/3000/70
  ([specifications][mp2-spec]); the battery maker gives 96–99 % for discharge. No
  Victron figure for the charger or for the whole trip was found (the ESS manual has
  none). At the loads seen during commissioning (about 25–140 VA on AC-out) the 13 W
  alone is roughly 10–50 % of the load, so the real figure is well below the product of the
  maxima. **Default 75 %, an assumption.** It can't be measured in phase 0: without
  the ESS assistant the battery isn't cycled while the grid is present. The hardware
  test (charging and discharging at a known power) gives the figure.
- **c, battery cost.** Victron's formula with this battery, which cost 700 EUR:
  700 / (6000 cycles × 5.12 kWh) = **0.023 EUR/kWh**, inside Victron's "typical" range
  of 0.02–0.08. It is entered in the price sensor's currency.

Example with assumed numbers: bought at 0.60 SEK/kWh, η 75 %, c 0.25 SEK/kWh →
break-even at 0.60 / 0.75 + 0.25 / 0.866 = **1.09 SEK/kWh**. Hours above that are
worth covering from the battery; a day whose prices never exceed it is left alone.

**The saving scales with the load on AC-out.** At a constant 100 W the loads use
2.4 kWh a day. If half of it moves from 2.00 to 0.60 SEK/kWh, the gain in the example
is 1.2 kWh × (2.00 − 1.09) ≈ 1.1 SEK that day. Phase 0 shows the real figure for this
installation before anything is switched.

## 5. The planner

Pure Python, no Home Assistant imports (`planner.py`), like `logic.py`.

- **Horizon:** from now to the last known price (up to about 35 hours after tomorrow's
  prices arrive), in 15-minute slots.
- **State:** the stored energy, on a grid of 0.25 % of the capacity, interpolated in
  between. (At 1 % the plan charged about 8 % of the capacity more than needed.)
- **Per slot, one of three actions**, with the forecast load `L` and solar `S` (kWh):

  | Action | Battery | Bought from the grid |
  |---|---|---|
  | `self_consume` | + S − L / η_inv, not below the floor | the buffer (`grid_target_w`) and what the battery can't cover |
  | `hold` | + S | L (less the sun with PV-following hold) |
  | `charge` | + S + C × η_chg, not above `charge_max_soc` | L + C, with C up to `max_grid_charge_w` |

- **Cost:** bought energy × price, plus discharged energy × battery cost, plus a small
  penalty for changing action (so the plan doesn't flip every slot).
- **What is left at the end** is valued at 95 % of what it costs to replace at the
  cheapest known price (`0.95 × p_min / η_chg` per kWh, never below 0). Otherwise every
  plan would empty the battery by the end of the horizon. The 5 % discount keeps the
  plan from charging more than the horizon needs: without it, extra energy costs
  exactly what it is valued at.
- **Method:** dynamic programming backwards over the slots, then forwards from the
  present SoC. About 140 slots × 401 levels × 3 actions: about 0.1 s, run outside
  Home Assistant's event loop.
- **Result:** per slot the action, the target SoC and the expected cost, plus the
  cost of the same horizon without the battery (the estimated saving).
- **Replanning:** when the price sensor changes, at the start of every 15-minute
  slot, and when the SoC has moved 2 % since the last plan.

The same planner covers the simple cases: with grid charging off it only chooses
between `self_consume` and `hold` (save the battery for the dearest hours). With a flat
price it holds: discharging and buying the energy back at the same price only costs
the losses and the wear. That is right in midwinter. With sun to refill the battery
for free it would be wrong: with a solar forecast (since 1.1.18) the planner sees
that the sun will fill the battery anyway and lets it carry the loads first. Without
one, plain `optimized` is the mode for the sunny months.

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
from one battery to the other, with losses. The owner's rule (2026-12-05): **no grid
charging while the house's battery discharges, unless it has to be charged**, and the
rule is an option that can be switched off. Grid charging is therefore allowed only
while Ferroamp's battery is charging or idle (the same condition as for the surplus,
design §6.3, V5); otherwise the slot is executed as `hold`. Below the minimum state of
charge the rule doesn't apply. Phase 0 already shows this: the action sensor says `hold` with the attribute *charge blocked* (§11).
Ferroamp's battery follows a price strategy of its own; whether the two should be
coordinated further is open (§10).

## 7. Entities and options

Sensors: plan action now, target SoC now, next charge start, next discharge start,
price now (after the formula), break-even price, estimated saving for the horizon.
The whole plan is an attribute of one sensor, for a chart. A binary sensor
*prices OK*.

Options: price entity, multiplier, adder, state of charge entity, battery capacity,
battery cost, round-trip efficiency, minimum SoC, allow grid charging,
`max_grid_charge_w` (default 500 W), `charge_max_soc` (default 95 %), the other
battery's power entity and its sign, the solar forecast and the solar charger's power
sensor. As built: §11.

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
| **0 — advice only** (**built**, §11) | `prices.py`, `planner.py`, their tests, and the plan sensors without any control. Shows what the plan would do and the estimated saving. Works in the present setup (no ESS). | Nothing. The Nord Pool entity and the cost formula. |
| **1 — hardware test** | H1 as revised in [ESS without a GX device §7](ess-without-gx.md#7-what-victron-doesnt-document-the-revised-h1); T6 (grid charging) and T5 (hold) are the ones this feature rests on. Also measures the round-trip efficiency (energy in while charging, energy out while discharging, at the powers the plan uses). | The ESS assistant, the grid operator's answer on the grid code. |
| **2 — the controller with actions** | Changes R1–R4 of [ESS without a GX device §9](ess-without-gx.md#9-what-changes-in-the-code-and-the-design), mode `optimized`. | Phase 1 passed. |
| **3 — `price_optimized`** | The plan drives the actions (§6). | Phase 2 in stable use. |
| **4 — optional** | A solar forecast input (**built in 1.1.18**, [§11](#the-sun)); coordination with Ferroamp; limiting power peaks with the AC input current limit, which is Victron's peak shaving for a system without a grid meter ("Use this method for peak shaving in any system without a grid meter", [ess-conf] §5.14). | — |

Phase 0 is independent of everything else and answers whether the feature is worth
its cycles in this installation.

## 10. Open questions

Answered by the owner on 2026-12-05:

- The Nord Pool integration is the HACS one, [custom-components/nordpool][hacs-np].
- Its sensor holds the spot price only. The other costs per kWh are **not** in it, so
  they go into the adder (§3). The amounts are still to be read from the invoices.
- The battery cost 700 EUR → 0.023 EUR/kWh (§4).
- No power tariff: the grid connection is a fuse subscription (3 × 16 A), metered per
  quarter of an hour, price area SE3. Night charging can't raise a power fee.
- Ferroamp's battery follows a price strategy of its own. Rule: no grid charging of
  the Multi's battery while the house's battery discharges (§6).

Still open:

- The amounts for the cost formula: energy tax, the grid fee per kWh, the supplier's
  surcharge, and whether the sensor includes VAT (the integration's default).
- The sign of Ferroamp's battery power sensor. The integration
  ([henricm/ha-ferroamp][ferroamp]) creates *Battery Power* on the EnergyHub from the
  value `pbat`; neither its code nor its README says whether discharging is positive
  or negative. To be read off in Home Assistant while that battery discharges.
- The typical load on AC-out over a day: the load forecast of phase 0 shows it.
- The efficiency of the Multi's charger and of the whole trip at these powers: no
  Victron figure found; measured in phase 1.
- The grid code for an ESS without export: settled on 2026-12-05,
  *Europe: EN50549-1:2019* with the Swedish values ([The grid code for ESS
  in Sweden](grid-code-sweden.md) §7–8). The invoice's `Områdes-id` is the settlement
  area, not a grid code.

## 11. Phase 0 as built

Since 1.1.17. **Advice only: nothing is sent to the Multi**, whatever the plan says.
It works with *Monitor only* too, and without the ESS assistant.

### Setting it up

*Settings → Devices & services → Victron VE.Bus → Configure → Peak shaving on price*.
**It is optional and off by default.** Nothing else in the integration needs it. Turn
it on with *Enable the price plan*; the values are kept while it is off.

| Field | Value for this installation | Notes |
|---|---|---|
| Enable the price plan | on | Off: no plan, and the sensors below are not created. |
| Price sensor | the Nord Pool sensor (SE3) | Must have the attribute `raw_today`. |
| Price multiplier | 1 if the sensor includes VAT, else 1.25 | The HACS integration includes VAT by default. |
| Added cost per kWh | energy tax + grid fee per kWh + surcharge | In the sensor's currency and unit. See §3. |
| Battery state of charge | the SmartShunt's SoC sensor | The Multi's own SoC misses the MPPT's current. |
| Battery capacity | 5.12 kWh | 25.6 V × 200 Ah |
| Battery cost per kWh | 0.023 EUR, converted to the sensor's currency | Victron's formula, §4. Not 0. |
| Round-trip efficiency | 75 % | An assumption until measured. |
| Minimum state of charge | 5 % | The owner's choice. Default 20 %. |
| Charge from the grid up to | 95 % | |
| Allow charging from the grid | on | Off: the plan only decides when to discharge. |
| Grid charging power | 500 W | The AC input limit of 9 A leaves room for it. |
| No grid charging while the other battery discharges | on | Optional rule, off by default (since 1.1.18; it was on in 1.1.17, without effect until a power sensor was chosen). Off: the other battery is ignored. It is not applied below the minimum state of charge: then the battery has to be charged. |
| Other battery's power | Ferroamp's *Battery Power* (EnergyHub) | Leave empty if there is no other battery. |
| The other battery discharges when its power is | positive or negative | Check in Home Assistant, §10. Counts above 50 W. |
| Solar forecast | a Forecast.Solar entry for the panels on the MPPT, or *None* | Optional, since 1.1.18. See [The sun](#the-sun). |
| Solar charger's power | the MPPT's power sensor | Optional, since 1.1.18. Used where the forecast says nothing. |

### The sensors

| Entity | Meaning |
|---|---|
| Price plan action | What would be done now: `self_consume`, `hold` or `charge`. Attributes: `planned_action` (before the other battery's block), `charge_blocked`, `problem`, `load_forecast` (`statistics`, `present_power` or `none`), `solar_forecast` (`forecast`, `history` or `none`), `plan_made`, and `plan`: one row per 15 minutes with `start`, `price`, `action`, `soc` (expected at the end of the slot), `load` and `solar` (W), for a chart. The plan is not stored in the recorder. |
| Price plan target state of charge | The SoC the plan expects at the end of the present slot. |
| Price plan price | What a kWh costs now, after the formula. |
| Price plan break-even price | Energy already in the battery is used in slots dearer than this: `0.95 × p_min / η + c / √η`. |
| Price plan estimated saving | Over the planned horizon, compared with holding the battery all the time (the present behaviour): energy bought and battery wear, less the value of the change in stored energy. An estimate from the forecast, not a meter reading. |
| Price plan next charge / next discharge | When the next slot with grid charging or with battery discharge starts. Unknown while one is running. |
| Price plan prices OK (binary, diagnostic) | On while the plan covers the present moment. Attributes: `problem` (`no_prices`, `no_soc`), `slots`, `last_slot`. |

Without a price for the present slot the action is `self_consume` (§2), with
`problem: no_prices`. Without the state of charge there is no action.

### The sun

Since 1.1.18. Both inputs are optional; without them the sun counts as nothing, as
before.

**Why it matters.** Without the sun in the plan, a cheap night before a sunny day is
planned like a cheap night in midwinter: the battery is filled from the grid, and the
sun then has nowhere to put its energy. With it, the plan buys only what the sun won't
deliver, and at a flat price it lets the battery carry the loads when the sun will
refill it. The sun is counted on the battery side (the MPPT is DC-coupled): it covers
the loads first, then charges the battery, and what a full battery can't take is lost
to the plan, never exported.

| Input | What is read | Notes |
|---|---|---|
| **Solar forecast** | The forecast a solar forecast integration gives Home Assistant's Energy dashboard: Wh per period. The list in the options holds the config entries of the integrations that have one. | Set up an entry **for the panels on this solar charger**, not for the house's panels. With Home Assistant's own [Forecast.Solar][ha-fs] integration that is the location, the declination, the azimuth and the "Total Watt peak power of your solar modules"; its option for the inverter size can hold the charger's limit. |
| **Solar charger's power** | The hourly mean of a power sensor from the statistics, averaged per hour of the day over the last 7 days. Needs at least 24 hours of statistics. | Used for the slots the forecast says nothing about (beyond its last value, or with no forecast at all). |

The order per slot: the forecast where it covers the slot (a covered slot without a
value has no sun), else the history, else 0. The attribute `solar_forecast` of *Price
plan action* names the first source in use, and each row of `plan` has the `solar`
power the plan counted with.

What to know:

- **How a forecast's values are placed in time.** The Energy dashboard's format is a
  list of moments with Wh; whether a moment is the start or the end of its period is
  up to the integration. Forecast.Solar names each value by the **end** of its period
  ("The API keys each value by the end of its period", in its client library), and is
  read that way. Other integrations are read as naming it by the start; that is an
  assumption, and wrong by up to an hour for one that does it the other way.
- **The history shows what the charger delivered, not what the sun offered.** While
  the battery is full the MPPT holds back. So the history errs towards too little
  sun: the plan then buys a little more than needed, never too little. Today, without
  ESS, the loads run on the grid and the battery is mostly full, so the history is
  close to nothing; it becomes useful once the battery works daily.
- **A forecast is a forecast.** If the sun doesn't come, the battery ends lower than
  planned and the loads fall back on the grid; the plan is made again every 15
  minutes from the real state of charge.
- A forecast that can't be read never stops the plan: the sun then counts as nothing.

### What it leaves out

- It reads the HACS Nord Pool integration only (§3).
- No measured efficiency (§4).
- The option *minimum price spread* of §7 isn't there: the break-even price already
  keeps the plan from acting on a small spread.
- The plan is also in the diagnostics download (`peak_shaving`).

## 12. Sources

- Victron: [ESS mode 2 and 3][m23]; ESS manual, [configuration][ess-conf] (§5.14 peak
  shaving, §5.15 scheduled charge levels); Dynamic ESS manual, [introduction][dess],
  [prerequisites][dess-pre], [setup and configuration][dess-setup],
  [troubleshooting and FAQ][dess-faq]; MultiPlus-II 230 V, [technical
  specifications][mp2-spec]
- Home Assistant: [Nord Pool integration][ha-np],
  [`nordpool.get_price_indices_for_date`][ha-np-idx], [Forecast.Solar
  integration][ha-fs] (its `energy.py`, and `models.py` of its client library
  `forecast-solar` 6.0.0)
- [custom-components/nordpool][hacs-np] (README, `sensor.py`, `const.py` and
  `aio_price.py` of version 0.0.18)
- [henricm/ha-ferroamp][ferroamp] (README and `sensor.py` of version 1.18.0)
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
[ferroamp]: https://github.com/henricm/ha-ferroamp
[ha-fs]: https://www.home-assistant.io/integrations/forecast_solar
