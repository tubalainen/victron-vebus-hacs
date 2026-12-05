# ESS and battery operational limits

[← Back to the README](../README.md) · [Documentation index](README.md)

> [!CAUTION]
> **Both functions on this page are optional, off by default and experimental.** They
> change how the Multi uses the battery and the grid, and they have only been tested
> against a simulator. You turn them on at your own risk, and you are responsible for
> your installation and for the rules that apply to it: see
> [Risks, responsibility and disclaimer](disclaimer.md). Nothing else in the
> integration needs them.

## ESS: read this first

ESS (Energy Storage System) is Victron's name for a Multi that stays connected to the
grid and uses the battery and the sun in parallel with it. It is the most demanding
and the most risky thing this integration touches. Read this whole section before
installing the ESS assistant or turning the option on.

### What you must know

- **Victron's ESS includes a GX device, and Victron gives no support for running it
  without one.** The ESS manual lists "one GX device" under what ESS requires. Setting
  the power over the MK3 is documented by Victron ("ESS mode 3"), with the words "We
  cannot give support on it unless there is a huge commercial value behind the
  project". Sources: [ESS without a GX device](ess-without-gx.md) §3.
- **This integration is not Victron's ESS.** In Victron's ESS a GX device measures the
  grid, calculates the setpoint and looks after the minimum state of charge. Here, Home Assistant only
  sends the setpoint and the two flags **you** give it. Nothing calculates them for
  you: the [ESS controller](ess-controller.md) is a design that is not built.
- **A negative setpoint exports.** The Multi regulates the power on its AC input to
  the setpoint, and Victron says of a negative one that "it will feed 400W back
  through its input". The setpoint number accepts negative values. If you must not
  export, never set one.
- **"No export" is not a switch.** Victron's default of 50 W from the grid exists
  because it "prevents unintentional export when a large load switches off before the
  system can react": short moments of export are part of how ESS works. Whether
  excess solar is fed in when the battery is full is not documented for the MK3 and
  **not tested**. See [ESS without a GX device](ess-without-gx.md) §6.
- **A fixed setpoint charges or discharges the battery, depending on the loads.** The
  battery's power is the power on the AC input minus the power on the AC output. Home
  Assistant applies **no minimum state of charge**; only the Multi's own battery
  protection (sustain, low battery) remains.
- **Untested on a real Multi:** the sign of the setpoint, and what the assistant does
  when the setpoint stops arriving (Home Assistant stopped, the cable unplugged).
- **The ESS assistant changes the Multi by itself.** Once it is installed, the Multi
  behaves differently also when Home Assistant does nothing. Plan for a restart of the
  Multi when the assistant is installed or removed: a restart power cycles everything
  on AC out 1 and AC out 2.
- **The grid.** Victron: "ESS always requires anti-islanding", also without feed-in.
  That means a grid code and loss-of-mains protection set in the Multi with
  VEConfigure, and in most countries the grid operator's approval. The integration
  can't set or check any of it. **Whether you may run ESS, and with which settings, is
  for you to find out and your responsibility.**

### Requirements

1. A Multi that works correctly on its own, configured with Victron's software. See
   [Installation and setup](installation.md#1-before-you-start-the-multi-itself).
2. **The ESS assistant, installed and configured in the Multi with VEConfigure**,
   together with the grid code your grid operator accepts. The integration can't
   install or configure assistants.
3. The integration set to *Monitor and control*.
4. The option *Enable ESS external control (experimental)* turned on, in
   *Settings → Devices & services → Victron VE.Bus → Configure → Integration
   settings*. It asks you to confirm the risks.

Nothing else: ESS external control as it is today uses only the Multi's own data over
the MK3. A SmartShunt, a solar charger or a GX device is not needed for it, and no
other entities are connected to it.

### Turning it on, step by step

1. Run the integration as *Monitor only* until you know it works
   ([Installation and setup](installation.md#new-installation-step-by-step)).
2. Decide what the Multi shall do, and check with your grid operator what you are
   allowed to do.
3. Disable the integration (only one program may use the MK3), install and configure
   the ESS assistant and the grid code with VEConfigure, close it, and enable the
   integration again. Plan for the restart of the Multi.
4. Watch, still without any control from Home Assistant, what the Multi does on its
   own with the assistant. That is what it falls back to when Home Assistant stops.
5. Switch to *Monitor and control* (*⋮ → Reconfigure*) and turn the option on.
6. Be present the first times. Start with a small setpoint, for example 100 W, and
   watch the AC input power and the battery current: the sign is not verified, so
   check that the power moves the way you expect. Turn *ESS external control* off if
   anything is not as you expect. Trying the setpoint with the
   [command line tool](cli.md) first is the safer way.
7. Never leave it unattended until you have seen what happens when Home Assistant
   stops, when the MK3 is unplugged and when the grid fails.

### Going back from ESS

Pick the level you want:

1. **Stop controlling from Home Assistant, keep ESS in the Multi:** turn *ESS external
   control* off. The hold setpoint is written once, then nothing more, and the ESS
   assistant runs on its own settings. What the assistant does once the setpoint stops
   being refreshed is not verified on hardware.
2. **Remove the ESS entities from Home Assistant:** turn the option *Enable ESS
   external control* off. The integration reloads, writes the hold setpoint if the
   control was on, and no longer provides the ESS entities. Home Assistant keeps them
   in the entity list as no longer provided; delete them there if you don't want them.
   Monitoring and the other controls stay.
3. **Run the Multi as a plain inverter/charger without ESS:** remove the ESS assistant
   with VEConfigure (it can't be done from the integration). Disable the integration
   while VEConfigure uses the MK3, and plan for a restart of the Multi. When the
   integration starts again it finds no assistant and no longer provides the ESS
   entities.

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

### Which entities are used

None to choose. *ESS external control* sends the setpoint you set in the *ESS grid
setpoint* number, nothing more. If you want the setpoint to follow something (a
battery monitor's state of charge, solar power, the time of day), you write that logic
yourself as a Home Assistant automation that sets the number, and you are responsible
for what it does. The Multi's own battery protection (sustain, low battery) always
takes priority.

The planned [ESS controller](ess-controller.md) is meant to calculate the setpoint
itself. It is a design draft and is not built. In that design you choose a profile
that describes the installation and pick its input entities (for example a battery
monitor's state of charge and voltage) in *Reconfigure*; what each profile needs is in
its §5.2 and §5.3. Parts of the draft are overridden by
[ESS without a GX device](ess-without-gx.md), so it may change before it is built.
Until it exists, nothing here needs a battery monitor or a solar charger.

### The entities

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

### When control turns itself off

Since 1.1.16 an MK3 reconnect or a restart of the Multi turns *ESS external control*
off, and it stays off until someone turns it on. An automation that expects the control
to stay on doesn't get that any more. Listen for the `victron_vebus_reset` event and
let it tell you:

```yaml
triggers:
  - trigger: event
    event_type: victron_vebus_reset
    event_data:
      ess_control_stopped: true
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: "Victron: ESS external control was turned off"
      message: >
        Reason: {{ trigger.event.data.reason }}.
        Check the Multi, then turn the control on again.
```

`reason` is `reconnected` or `device_restarted`. Without the `event_data` filter the
automation also runs for resets while the control was off.

An automation can turn the switch on again by itself instead. That removes the
protection this reset gives: after a restart the Multi's ESS setpoint and flags are
back at their defaults, and nobody has looked at why it restarted. A notification is
the safer choice; turning it on automatically is your decision and your responsibility.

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
