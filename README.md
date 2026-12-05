# Victron VE.Bus (MK3) for Home Assistant

> [!CAUTION]
> **Disclaimer — use at your own risk.** This is an unofficial community project. It is
> not made, endorsed or supported by Victron Energy. It is provided "as is", without any
> warranty of any kind (see the [MIT license](LICENSE)). **The authors and contributors
> take no responsibility whatsoever for any damage** to inverters, chargers, batteries,
> other equipment or property, for injury, or for any other loss caused by using this
> integration, its command line tool or this documentation, or for whether your
> installation follows the rules of your country and your grid operator. Controlling an
> inverter/charger can cut the power to your loads, can damage batteries and can export
> power to the grid. If you are not sure what a setting does, **do not change it**.
> The whole text: [Risks, responsibility and disclaimer](docs/disclaimer.md).

A Home Assistant custom integration for Victron Energy VE.Bus inverter/chargers
(MultiPlus, MultiPlus-II, Quattro, ...). It talks to the device directly through a
**Victron MK3-USB interface**, so no GX device (Cerbo, Venus) is needed.

It is a ground-up rewrite inspired by
[j9brown/victron-mk3-hass](https://github.com/j9brown/victron-mk3-hass). It fixes that
project's known bugs and adds new features. See [docs/ANALYSIS.md](docs/ANALYSIS.md) for
the analysis and the roadmap.

> **Status:** v1.1. Monitoring and mode changes are in daily use on a MultiPlus-II with
> an MK3-USB. Some protocol details (the ESS setpoint, battery operational limits,
> restart, permanent writes, multi-unit systems) have only been tested against a
> protocol simulator so far; they are listed in [docs/ANALYSIS.md](docs/ANALYSIS.md) §5
> and those features are marked *beta* in the docs. Try new controls with the
> [command line tool](docs/cli.md) first, and please report your results.

## Highlights

- **Monitoring** of AC input and output (per phase), battery, charger and inverter,
  state of charge, device and charge state, mode, alarms, the front panel LEDs and the
  charger settings. See [Entities](docs/entities.md).
- **Energy dashboard** sensors for grid import and export, the loads and the battery,
  for the system and every unit. See [Energy](docs/energy.md).
- **Alarm notifications**: an event entity and repair issues for overload, low battery
  and temperature alarms. See [Alarm notifications](docs/alarms.md).
- **Monitor only, or monitor and control**, chosen when you add the integration.
  **Everything beyond monitoring is optional and off until you turn it on**: see
  [Optional features](docs/installation.md#optional-features).
- **Every control in Home Assistant**: routine controls on the device page, and
  critical ones (mode, stop grid charging, charge voltages, PowerAssist, UPS, restart, ...)
  behind an *Allow critical changes* lock. See [Controlling the Multi](docs/controls.md)
  and [Actions](docs/actions.md) for automations.
- **Multi-unit systems** (parallel, split-phase, three-phase), **Quattro** and
  **Compact** devices.
- **ESS** external control and BMS-style **battery operational limits**: optional,
  experimental and off by default. Read
  [ESS: read this first](docs/ess-and-bms.md#ess-read-this-first) before either.
- **Price plan (advice only)**: from the prices of a Nord Pool sensor, when the battery
  would charge from the grid, hold, or carry the loads. Nothing is sent to the Multi.
  It can count on the sun, from a solar forecast integration.
  See [Peak shaving on price](docs/peak-shaving.md#11-phase-0-as-built).
- **Robust connection**: a bundled pure-Python driver that reconnects by itself, keeps
  the last good values through missed replies and reports its link quality. See
  [Connection health](docs/connection.md).

The complete list is in [Features](docs/features.md).

## Requirements

- Home Assistant 2026.8 or newer.
- A Victron **MK3-USB** interface. The older MK2-USB also works, but without the keep
  awake function.
- Exactly one program may use the MK3 at a time. Close VictronConnect and VEConfigure
  while Home Assistant is running.
- **A Multi that is already configured with Victron's own software** and works
  correctly on its own. The integration doesn't set up a Multi from scratch.

## Quick start

1. In HACS, open *Integrations* → ⋮ → *Custom repositories*. Add
   `https://github.com/tubalainen/victron-vebus-hacs` with category *Integration*.
2. Install **Victron VE.Bus (MK3)** and restart Home Assistant.
3. Plug in the MK3. Home Assistant should discover it. Otherwise go to *Settings →
   Devices & services → Add integration → Victron VE.Bus (MK3)*, then choose the serial
   port or enter a path or URL.
4. Choose **Monitor only** (recommended to start with) or **Monitor and control**.
   *Monitor and control* shows a warning you must confirm: **do not change any setting
   if you are not sure what it does.** You can switch between the two later with
   *Settings → Devices & services → Victron VE.Bus → ⋮ → Reconfigure*.

The whole guide is in [Installation and setup](docs/installation.md):
[a new installation, step by step](docs/installation.md#new-installation-step-by-step),
[the optional features](docs/installation.md#optional-features) and
[updating the integration](docs/installation.md#updating-the-integration-step-by-step).

## Documentation

| Page | What it covers |
|---|---|
| [Features](docs/features.md) | The complete feature list |
| [Risks, responsibility and disclaimer](docs/disclaimer.md) | No warranty and no liability, what you are responsible for, what can go wrong, ESS in particular |
| [Installation and setup](docs/installation.md) | A new installation step by step, the optional features, updating the integration step by step, device path and Docker, options |
| [Entities](docs/entities.md) | Every sensor, switch, number and button, and multi-unit, Quattro and Compact devices |
| [Energy](docs/energy.md) | The kWh sensors and how to use them in the Energy dashboard |
| [Alarm notifications](docs/alarms.md) | The Alarm event entity, repair issues and a notification example |
| [Connection health and keep awake](docs/connection.md) | Link quality, timeouts and the *Keep awake* switch |
| [Controlling the Multi](docs/controls.md) | The *Allow critical changes* lock, saving permanently, stopping grid charging, the modes compared, the risks, the guided dialog and how settings are written |
| [Actions](docs/actions.md) | `set_mode`, `set_setting`, `set_feature`, `equalise`, `restart`, `save_settings` and `set_remote_panel_state` for automations |
| [ESS and battery operational limits](docs/ess-and-bms.md) | ESS: what to know first, the requirements, turning it on and going back; ESS external control and BMS-style battery limits (optional, experimental) |
| [Peak shaving on price](docs/peak-shaving.md) | A plan from Nord Pool prices for when the battery charges, holds and carries the loads, shown as advice |
| [Command line tool](docs/cli.md) | Testing on the hardware without Home Assistant |
| [Development](docs/development.md) | Tests, code layout and releasing |
| [Analysis and roadmap](docs/ANALYSIS.md) | Protocol notes, the version history and what still needs verifying on hardware |
| [Release notes](docs/releases/) | Notes of the stable releases |

## Credits

- [j9brown/victron-mk3](https://github.com/j9brown/victron-mk3) and
  [victron-mk3-hass](https://github.com/j9brown/victron-mk3-hass), for the original
  integration and for discovering the MK3 `H` (standby) command and the MultiPlus-II
  quirks.
- [xcellsior/ve-bus-programming](https://github.com/xcellsior/ve-bus-programming), for
  the VE.Bus settings research.
- Victron Energy, *Interfacing with VE.Bus products – MK2 Protocol 3.14*.

This project is not affiliated with Victron Energy.
