# Installation and setup

[← Back to the README](../README.md) · [Documentation index](README.md)

> [!CAUTION]
> You use the integration entirely at your own risk, and you are responsible for your
> installation and for the rules that apply to it. Read
> [Risks, responsibility and disclaimer](disclaimer.md) first.

Two tracks: [a new installation](#new-installation-step-by-step) and
[updating the integration](#updating-the-integration-step-by-step) to a newer version.
In both, the integration only reads the Multi until you turn something else on:
[everything beyond monitoring is optional](#optional-features).

## Requirements

- Home Assistant 2026.8 or newer.
- A Victron **MK3-USB** interface. The older MK2-USB also works, but without the keep
  awake function.
- Exactly one program may use the MK3 at a time. Close VictronConnect and VEConfigure
  while Home Assistant is running.
- **A Multi that is already configured with Victron's own software** and works
  correctly on its own. The integration doesn't set up a Multi from scratch.

## New installation, step by step

### 1. Before you start: the Multi itself

Do this with Victron's software (VEConfigure, or VictronConnect where it covers your
device), and check that the Multi works on its own before adding the integration:

- the system configuration: a single unit, or units in parallel, split-phase or
  three-phase
- the grid code and the AC input settings
- the battery type and its charge voltages and currents, from the battery maker's data
- assistants, such as ESS, if you want them. An assistant can only be installed or
  changed with VEConfigure.

The integration can't do any of this, and it can't do firmware updates, factory resets
or settings behind a higher access level either.

### 2. Install the integration

1. In HACS, open *Integrations* → ⋮ → *Custom repositories*. Add
   `https://github.com/tubalainen/victron-vebus-hacs` with category *Integration*.
2. Install **Victron VE.Bus (MK3)** and restart Home Assistant.
3. Close VictronConnect and VEConfigure, then plug in the MK3. Home Assistant should
   discover it. Otherwise go to *Settings → Devices & services → Add integration →
   Victron VE.Bus (MK3)*, then choose the serial port or enter a path or URL.

### 3. Choose **Monitor only**

The setup asks how Home Assistant may use the Multi. Choose **Monitor only**. Home
Assistant then reads values and never changes how the Multi operates. This is the
recommended choice, and the only one this guide needs.

### 4. Check that it works

- The device page shows the AC input and output, the battery and the state of the
  Multi, and the values match what the Multi itself shows.
- *Link quality* is high and there are no repair issues.

Let it run like this for some days before you consider anything else.

### 5. Only if you want more: the optional features

Nothing below is needed. Each one is off until you turn it on, and each has its own
page to read first: see [Optional features](#optional-features).

## Optional features

Everything in this table is **off after a new installation and stays off through every
update** until you turn it on yourself. Turn on one at a time, and only what you need.

| Feature | Changes the Multi? | Turn it on in | Read first |
|---|---|---|---|
| **Monitor and control**: the controls on the device page, the device actions and the automation actions | **Yes.** Critical changes are locked behind *Allow critical changes* | When adding the integration, or *⋮ → Reconfigure*. Shows a warning you must confirm | [Controlling the Multi](controls.md) |
| **Battery operational limits** (experimental) | **Yes.** Once sent, the Multi stops charging and inverting if they stop arriving | *Configure → Integration settings*, only with *Monitor and control*. Asks you to confirm the risks | [Battery operational limits](ess-and-bms.md#battery-operational-limits-advanced-experimental) |
| **ESS external control** (experimental) | **Yes.** Sets how much power is taken from or fed into the grid | *Configure → Integration settings*, only with *Monitor and control* and the ESS assistant in the Multi. Asks you to confirm the risks | [ESS: read this first](ess-and-bms.md#ess-read-this-first) |
| **Price plan** (peak shaving on price, advice only) | No. Nothing is sent to the Multi | *Configure → Peak shaving on price → Enable the price plan* | [Peak shaving on price](peak-shaving.md#11-phase-0-as-built) |
| Price plan: **no grid charging while another battery discharges** | No | The same step; off unless turned on, and it needs that battery's power sensor | [Peak shaving on price](peak-shaving.md#setting-it-up) |
| Price plan: **solar forecast** and **solar charger's power** | No | The same step; *None* and empty by default | [The sun](peak-shaving.md#the-sun) |

One function is **on** from the start, also with *Monitor only*: *Keep awake*. It sets
a flag in the MK3 so that a Multi that is switched off doesn't go to sleep, and it
changes nothing in how the Multi operates. It can be turned off with the *Keep awake*
switch on the device page: see
[Connection health and keep awake](connection.md#keep-awake).

Turning a feature off again is done in the same place. Two need care:

- **Battery operational limits:** the Multi keeps expecting them until it is
  restarted, and a restart power cycles everything on AC out 1 and AC out 2. See its
  page before turning it on.
- **ESS:** see [Going back from ESS](ess-and-bms.md#going-back-from-ess).

## Updating the integration, step by step

This is about updating **this integration** to a newer version in HACS. Updating the
Multi's own firmware is something else: it is done with Victron's software and by
Victron's instructions, and is not covered here.

### 1. Before you update

- Read the [release notes](releases/) of every version between yours and the new
  one. Each says what changed and whether you need to do anything.
- If *ESS external control* is on: Home Assistant restarts during the update. When it
  stops, the hold setpoint is written and control ends; **the control switch starts
  off afterwards** and stays off until you turn it on again.
- If *Battery operational limits* is enabled: the Multi stops charging and inverting
  if it receives none for 5 minutes. Restart Home Assistant directly after the update
  and don't leave it stopped.

### 2. Update

1. In HACS, open **Victron VE.Bus (MK3)** and choose *Update* (or *Redownload* and
   pick the version).
2. Restart Home Assistant.

### 3. After the update

- Your configuration, options and entities are kept, with their history, dashboards
  and automations. Entities that a release removes are removed by the integration
  itself, and the release notes say so.
- **Nothing new is turned on by an update.** New functions are optional and off; they
  are listed under [Optional features](#optional-features).
- Check the device page and the repair issues, as after a new installation.
- If you use *ESS external control*, turn it on again yourself when you have checked
  that everything is as you expect.

### What each update asks of you

| Updating to | What you must do | What is new, and off until you turn it on | What behaves differently by itself |
|---|---|---|---|
| **1.1.19** | Nothing | – | Nothing: a documentation release |
| **1.1.18** | Nothing | The price plan's solar forecast and solar charger's power | The price plan's rule for a second battery is off by default in a new setup. If you saved the price plan's options in 1.1.17, your choice is kept |
| **1.1.17** | Nothing | The price plan (*Peak shaving on price*) | *Configure* opens a menu also with *Monitor only* |
| **1.1.16** | Nothing, unless an automation expects *ESS external control* to stay on: see [When control turns itself off](ess-and-bms.md#when-control-turns-itself-off) | – | Turning ESS external control off writes the hold setpoint instead of 0 W. An MK3 reconnect or a restart of the Multi turns the control off. While the control is on, changing or saving a setting is refused |
| Older | See the [release notes](releases/) of each version | | |

### Going back to an older version

In HACS, choose *Redownload* and pick the older version, then restart Home Assistant.

- Turn off a newer feature before you go back to a version that doesn't have it.
  Options that only the newer version knows are not used by the older one, and
  entities that only the newer version has stay in Home Assistant as no longer
  provided until you delete them.
- **Don't go back to a version before 1.1.16 while you use ESS external control.** Up
  to 1.1.15, turning it off wrote 0 W, which makes the battery carry the whole load
  with no minimum state of charge.

### Running VEConfigure later

Only one program may use the MK3. Disable the integration first (*Settings → Devices &
services → Victron VE.Bus → ⋮ → Disable*), or stop Home Assistant, then run
VEConfigure, close it and enable the integration again. The integration reads the
device again when it starts, so an ESS assistant that was installed or removed is
found (or gone) then.

## Device path and Docker

A path such as `/dev/ttyUSB0` can change when USB devices are plugged in or the host
restarts. A `/dev/serial/by-id/...` path always names the same MK3. The integration
stores the by-id path when Home Assistant can see it. To change the path later, use
*Reconfigure*. The serial number of the MK3 must stay the same.

**Home Assistant in Docker (Container):** inside the container a device exists only if it
is mapped in `devices:`. There are two ways to give the MK3 a stable name:

```yaml
# docker-compose.yml
services:
  homeassistant:
    devices:
      # A: the by-id path, under the same name inside the container
      - /dev/serial/by-id/usb-VictronEnergy_MK3-USB_Interface_HQ0000XXXXX-if00-port0
      # B: or the by-id path under a fixed short name
      # - /dev/serial/by-id/usb-VictronEnergy_MK3-USB_Interface_HQ0000XXXXX-if00-port0:/dev/ttyMK3
```

Docker resolves the link when the container starts and creates a device node of its own
at the container path. That node is not a link, so Home Assistant can't read the MK3's
serial number from it. Since 1.1.15 the integration recognizes the by-id name
(it contains the serial number) and accepts the path in *Reconfigure*. With B, enter
`/dev/ttyMK3`. Up to 1.1.14 *Reconfigure* wrongly reported "a different MK3
interface" for a path without a readable serial number. A path that isn't mapped
doesn't exist in the container, and setup and *Reconfigure* say so.

If the same MK3 is also mapped as `/dev/ttyUSB0`, both names lead to the same device;
the integration uses only the path it is configured with.

## Options

| Option | Default | Description |
|---|---|---|
| Polling interval | 2 s | The MK3 runs at 2400 baud and a full poll takes about one second. |
| Show alarms as repair issues | on | Raise a repair issue while an overload, low battery or temperature alarm is active. See [Alarm notifications](alarms.md). |
| Enable battery operational limits | off | Experimental. Only with *Monitor and control*. See [Battery operational limits](ess-and-bms.md#battery-operational-limits-advanced-experimental). |
| Enable ESS external control | off | Experimental. Only with *Monitor and control* and the ESS assistant. See [ESS external control](ess-and-bms.md#ess-external-control-experimental). |

Monitoring or control is not an option here: it is chosen when the integration is
added, or with *Reconfigure*.

*Configure* opens a menu: *Integration settings* (the table above), *Peak shaving on
price* (since 1.1.17: a price plan shown as advice, see
[Peak shaving on price](peak-shaving.md#11-phase-0-as-built)) and, with *Monitor and
control*, the device actions.
