# ESS and battery operational limits

[← Back to the README](../README.md) · [Documentation index](README.md)

## ESS external control (experimental)

> [!WARNING]
> Not verified on a real Multi: the sign of the setpoint and what the assistant does
> when the setpoint stops being refreshed over the MK3 are untested. A wrong sign turns
> import into export. Supervise the system while using it.

When the ESS assistant is installed on the Multi and the option *Enable ESS external
control (experimental)* is on (off by default since 1.1.11, with a warning to confirm),
Home Assistant can set the power taken from or fed into the grid, like a GX device in
"ESS mode 3". The assistant is found at startup by walking its RAM records (the ESS
wiki §3.6). Without the assistant or the option, no ESS control entities are created.

### Requirements

- **The ESS assistant, installed and configured in the Multi with VEConfigure.** The
  integration can't install or configure assistants. See
  [Before you start](installation.md#before-you-start-configure-the-multi-with-victrons-software).
- *Monitor and control*, and the option *Enable ESS external control (experimental)*
  turned on (*Settings → Devices & services → Victron VE.Bus → Configure*).
- Nothing else. ESS external control as it is today uses only the Multi's own data over
  the MK3. **A SmartShunt, an MPPT solar charger or a GX device is not needed**, and no
  other entities are connected to it.

### Which entities are used

None to choose. *ESS external control* sends the setpoint you set in the *ESS grid
setpoint* number, nothing more. If you want the setpoint to follow something (the
battery's SoC from a SmartShunt, solar power, the time of day), write that logic as a
Home Assistant automation that sets the number. The Multi's own battery protection
(sustain, low battery) always takes priority.

The planned [ESS controller](ess-controller.md) will calculate the setpoint itself. It
is not built yet. In its design you choose a profile and pick the input entities
(SmartShunt SoC and voltage, MPPT PV power and so on) in *Reconfigure*; what each
profile needs is in its §5.2. Until it exists, nothing here needs a SmartShunt or an
MPPT.

### Using it

- **ESS grid setpoint:** positive takes power from the grid, negative feeds power
  into the grid. This is the same sign as the GX device's AcPowerSetpoint; the
  integration inverts it for the MK3. On three-phase systems there is one setpoint per
  phase master (L1–L3).
- **ESS external control:** the setpoint is only sent while this switch is on. While
  it is on, the setpoint is re-sent at least every 10 seconds, because the assistant
  falls back when it receives no updates. Turning it off writes the **hold setpoint**
  once (the AC output power plus 50 W, so the grid carries the loads and the battery
  isn't discharged) and then stops refreshing it, so the assistant falls back to its own
  control when it expires. Unloading the integration and stopping Home Assistant do the
  same. Up to 1.1.15 this wrote 0 W, which in ESS mode 3 makes the battery carry the
  whole load with no minimum SoC. The switch always starts **off**: control is never
  resumed without someone turning it on; the setpoint numbers keep their values.
- **Reconnects and restarts turn control off (1.1.16).** When the MK3 connection is
  re-established (unplugged, link lost) or the Multi restarts (it sends boot frames;
  its ESS setpoint and flags return to their defaults), external control is turned off
  and the hold setpoint is written once. Turn it on again yourself. Each such reset
  fires a `victron_vebus_reset` event with `config_entry_id`, `reason` (`reconnected`
  or `device_restarted`) and `ess_control_stopped`, also when control was off, which
  automations can use for a notification.
- **Failed writes (1.1.16).** The *ESS external control* switch shows the failed ESS
  writes in a row and in total, and the time of the last successful write, as
  attributes. A successful write resets the count in a row. The diagnostics also show
  the last error.
- **Ownership lock (1.1.16, for the planned ESS controller).** While the ESS
  controller (see [ESS controller design](ess-controller.md)) controls the Multi, every
  entity and action that changes the device is refused with a message naming it: the
  ESS switches and setpoints, the mode, the settings and features, the buttons and all
  `victron_vebus` actions. Reading, and the *Allow critical changes* switch, still work.
  The *ESS external control* switch shows who is in control (*Controlled by*). Nothing
  takes the lock yet.
- **No setting changes while in control (1.1.16).** Changing or saving a setting
  holds the bus for a long-frame session, which could delay the setpoint refresh. While
  *ESS external control* is on, these are refused with a message, and setting ranges
  that are still missing are not read. Settings are still read as usual.
- **ESS disable charge / disable feed-in:** the assistant's flags, written to every
  phase master. With both on, the Multi goes to passthru.
- Battery protection in the Multi (sustain, low battery) always takes priority over
  the setpoint.

### Updating to 1.1.16

The update needs nothing from you: the configuration and the entities are unchanged.
What behaves differently:

- Turning *ESS external control* off, and stopping or reloading the integration, write
  the hold setpoint instead of 0 W.
- An MK3 reconnect or a restart of the Multi turns the control off. An automation that
  expects the control to stay on should listen for the `victron_vebus_reset` event and
  turn it on again, or notify you.
- While the control is on, changing or saving a setting is refused. Turn the control
  off first.

### Going back from ESS to normal operation

Pick the level you want:

1. **Stop controlling from Home Assistant, keep ESS in the Multi:** turn *ESS external
   control* off. The hold setpoint is written once, then nothing more, and the ESS
   assistant runs on its own settings. What the assistant does once the setpoint stops
   being refreshed is not yet verified on hardware (see the warning above).
2. **Remove the ESS entities from Home Assistant:** turn the option *Enable ESS external
   control* off (*Settings → Devices & services → Victron VE.Bus → Configure*). The
   integration reloads, writes the hold setpoint if the control was on, and no longer
   provides the ESS entities. Home Assistant keeps them in the entity list as no longer
   provided; delete them there if you don't want to keep them. Monitoring and the other
   controls stay.
3. **Run the Multi as a plain inverter/charger without ESS:** remove the ESS assistant
   with VEConfigure (it can't be done over the integration). Disable the integration
   while VEConfigure uses the MK3, see
   [Changing the configuration later](installation.md#before-you-start-configure-the-multi-with-victrons-software).
   When the integration starts again it finds no assistant and no longer provides the
   ESS entities (delete them as in 2); the Multi is then controlled with the mode select
   (on, charger only, inverter only, off).

## Battery operational limits (advanced, experimental)

> **Warning.** This is a BMS function for lithium batteries. Once the Multi has
> received battery limits, it **stops charging and inverting if it receives none for 5
> minutes**, and keeps expecting them until it is restarted. Only enable this if Home
> Assistant runs reliably, and restart the Multi after turning it off. **A restart power
> cycles every device connected to AC out 1 and AC out 2.**

The option *Enable battery operational limits* (which also needs *Monitor and
control*, device firmware 415 and MK3 firmware 203) creates four numbers:

- charge voltage and charge current limit
- discharge voltage and discharge current limit (0 A stops discharging)

The limits are sent on every poll, before anything else and independently of the ESS
setpoint. If they can't be sent for 2 minutes, a critical repair issue appears. They
start from the device's absorption voltage and charge current, 0 V (no limit) and
1000 A, and keep their values across restarts. Changing a limit is a critical change
(behind *Allow critical changes*), and the voltages must lie within the range of the
absorption voltage setting. Not verified on a real Multi; never use it with lead
batteries.

Turning the option on asks you to confirm the risks. Turning it off, in the options
or by switching to *Monitor only* with Reconfigure, asks for confirmation, because the
Multi must then be restarted within 5 minutes, which power cycles every device on AC
out 1 and AC out 2.
