# Installation and setup

[← Back to the README](../README.md) · [Documentation index](README.md)

## Requirements

- Home Assistant 2026.8 or newer.
- A Victron **MK3-USB** interface. The older MK2-USB also works, but without the keep
  awake function.
- Exactly one program may use the MK3 at a time. Close VictronConnect and VEConfigure
  while Home Assistant is running.
- **The Multi must already be configured with Victron's own software.** The
  integration doesn't set up a Multi from scratch. See the next section.

## Before you start: configure the Multi with Victron's software

The integration reads the Multi and changes a selection of settings on it, but it can't
do the basic setup. Do that first with Victron's configuration software (VEConfigure, or
VictronConnect where it covers your device), through the same MK3-USB, and check that the
Multi works on its own before adding the integration:

- the system configuration: a single unit, or units in parallel, split-phase or
  three-phase
- the grid code and the AC input settings
- the battery type and its charge voltages and currents (these can be changed later in
  Home Assistant, but must be right from the start)
- **assistants, such as ESS**: an assistant can only be installed or changed with
  VEConfigure. If you want [ESS external control](ess-and-bms.md#ess-external-control-experimental),
  install and configure the ESS assistant first.

Settings that need a higher access level, firmware updates and factory resets are also
only done with Victron's software.

**Changing the configuration later:** only one program may use the MK3. Disable the
integration first (*Settings → Devices & services → Victron VE.Bus → ⋮ → Disable*),
or stop Home Assistant, then run VEConfigure, close it and enable the integration
again. The integration reads the device again when it starts, so a newly installed or
removed ESS assistant shows up (or disappears) then.

## Installation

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

## Updating

Update in HACS and restart Home Assistant. Nothing else is needed: the configuration,
the options and the entities (with their history, dashboards and automations) are kept.
Entities that a release removes are deleted by the integration itself, and the release
notes say so.

Read the [release notes](releases/) before updating. Some releases change behaviour, for
example 1.1.16 for ESS external control (see
[Updating to 1.1.16](ess-and-bms.md#updating-to-1116)). While Home Assistant restarts the
Multi carries on by itself: if ESS external control was on, the hold setpoint is
written when Home Assistant stops, and the control switch starts off afterwards.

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
