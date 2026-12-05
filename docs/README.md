# Documentation

[← Back to the README](../README.md)

| Page | What it covers |
|---|---|
| [Features](features.md) | The complete feature list |
| [Risks, responsibility and disclaimer](disclaimer.md) | No warranty and no liability, what you are responsible for, what can go wrong, ESS in particular |
| [Installation and setup](installation.md) | A new installation step by step, the optional features, updating the integration step by step, device path and Docker, options |
| [Entities](entities.md) | Every sensor, switch, number and button, and multi-unit, Quattro and Compact devices |
| [Energy](energy.md) | The kWh sensors and how to use them in the Energy dashboard |
| [Alarm notifications](alarms.md) | The Alarm event entity, repair issues and a notification example |
| [Connection health and keep awake](connection.md) | Link quality, timeouts and the *Keep awake* switch |
| [Controlling the Multi](controls.md) | The *Allow critical changes* lock, saving permanently, stopping grid charging, the modes compared, the risks, the guided dialog and how settings are written |
| [Actions](actions.md) | `set_mode`, `set_setting`, `set_feature`, `equalise`, `restart`, `save_settings` and `set_remote_panel_state` for automations |
| [ESS and battery operational limits](ess-and-bms.md) | ESS: what to know first, the requirements, turning it on and going back; ESS external control and BMS-style battery limits (optional, experimental) |
| [ESS controller (design)](ess-controller.md) | Design draft: running ESS without a GX device, with Home Assistant calculating the setpoint |
| [ESS without a GX device (research)](ess-without-gx.md) | What Victron documents about ESS over the MK3, the alternatives, the control model with the two flags, and the hardware tests that remain |
| [ESS hardware tests: the winter run](ess-winter-test.md) | The test order for a newly installed ESS assistant: installing it, each test with its command, when to stop, how to leave the Multi, and the results to record |
| [The grid code for ESS in Sweden (research)](grid-code-sweden.md) | What Victron requires, the entries in VE Configure, the certificates, the Swedish protection values compared with Victron's defaults, and what to ask the grid operator |
| [Peak shaving on price](peak-shaving.md) | Charge at low spot prices, let the battery carry the loads at high ones, without mode switching. The plan is shown as advice (since 1.1.17); controlling the Multi is planned |
| [Command line tool](cli.md) | Testing on the hardware without Home Assistant |
| [Development](development.md) | Tests, code layout and releasing |
| [Analysis and roadmap](ANALYSIS.md) | Protocol notes, the version history and what still needs verifying on hardware |
| [Release notes](releases/) | Notes of the stable releases |
