# Risks, responsibility and disclaimer

[← Back to the README](../README.md) · [Documentation index](README.md)

> [!CAUTION]
> **You use this integration, its command line tool and this documentation entirely
> at your own risk.** It is an unofficial community project. It is not made, endorsed
> or supported by Victron Energy. It is provided "as is", without warranty of any
> kind. **The authors and contributors take no responsibility whatsoever** for any
> damage, injury, cost or other loss, or for whether your installation follows the
> rules that apply to it.

This page says the same thing in more detail. It applies to every part of the project
and to every page of the documentation.

## No warranty, no liability

- The project is licensed under the [MIT license](../LICENSE). Its terms apply in
  full: the software is provided "as is", without warranty of any kind, and the
  authors or copyright holders are not liable for any claim, damages or other
  liability.
- That covers, without being limited to: damage to inverters, chargers, batteries,
  solar chargers, connected equipment and property; fire; injury; loss of power to
  your loads; lost data; energy that was bought, sold or exported by mistake; fees or
  penalties from a grid operator or an authority; and a lost manufacturer's warranty.
- The project is not affiliated with Victron Energy. Victron gives no support for it,
  and about the protocol it uses Victron says it "cannot give support on it unless
  there is a huge commercial value behind the project"
  ([ESS mode 2 and 3](https://www.victronenergy.com/live/ess:ess_mode_2_and_3) §3.6.1).

## What you are responsible for

- **The electrical installation.** It must be done and approved as the rules where
  you live require, normally by a qualified electrician. Nothing here replaces that.
- **The rules of your country and your grid operator.** An inverter that runs in
  parallel with the grid usually needs the operator's approval, a grid code and
  loss-of-mains protection set in the Multi. The integration can't set or check any of
  that. Whether you may run it, and with which settings, is for you to find out.
- **The configuration of the Multi.** It is done with Victron's own software. The
  integration assumes a Multi that already works correctly on its own.
- **The battery.** Charge voltages, currents and limits must follow the battery
  maker's data. A wrong value can destroy a battery or start a fire.
- **Every setting you change and every feature you turn on.** If you are not sure
  what something does, don't change it.
- **Supervision.** Home Assistant, the computer it runs on, the USB cable and this
  integration can all stop at any time. Nothing that must not fail may depend on them.

## What can go wrong

- The power on AC out 1 and AC out 2 is cut: every device connected there is switched
  off, some of them again and again.
- The battery is drained, overcharged, or charged or discharged outside its limits.
- Energy is exported to the grid although you didn't want that or aren't allowed to.
- The Multi restarts, stops charging or stops inverting until someone resets it.
- A setting is written to the Multi's permanent memory and stays wrong after a
  restart.
- Home Assistant stops while it is in control, and the Multi keeps the last command.

The protections against these are described where each feature is documented. They
lower the risk; they don't remove it.

## ESS in particular

ESS (the Multi working in parallel with the grid, with Home Assistant setting how much
power is taken from it) is the most demanding and the most risky thing this project
touches.

- Victron's ESS **includes a GX device**. Setting the power from Home Assistant over
  the MK3 is a path Victron documents but gives no support for.
- The ESS functions here are **experimental**. Parts of them have only been tested
  against a simulator, not on a real Multi.
- A wrong sign or a wrong value **exports power to the grid** or drains the battery.
- "No export" is a target the Multi regulates towards. Short moments of export when a
  load switches off can't be ruled out.
- ESS needs the ESS assistant, a grid code and loss-of-mains protection in the Multi,
  set with Victron's software. The assistant changes how the Multi behaves also when
  Home Assistant does nothing.

Read [ESS: read this first](ess-and-bms.md#ess-read-this-first) completely before
installing the assistant or turning any of it on.

## The documentation

- It can be wrong or out of date. Check everything against Victron's own manuals and
  your battery maker's data before you act on it.
- The pages [ESS controller (design)](ess-controller.md),
  [ESS without a GX device](ess-without-gx.md),
  [The grid code for ESS in Sweden](grid-code-sweden.md) and the installation values
  in [Peak shaving on price](peak-shaving.md) are **notes about one installation**.
  They are not instructions for yours: other hardware, another battery, another
  country and another grid operator need other values.
- The price plan's actions and its saving are **estimates from forecasts and
  assumptions**, not a promise of any result. What you do with them is your own
  decision.

## Everything beyond monitoring is optional

After a new installation, and after every update, the integration only reads. Every
function that changes how the Multi operates, and every extra such as the price plan,
is off until you turn it on yourself, and several ask you to confirm the risks first.
The list is in [Installation and setup](installation.md#optional-features).
