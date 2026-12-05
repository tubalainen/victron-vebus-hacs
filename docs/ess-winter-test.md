# ESS hardware tests: the winter run

[← Back to the README](../README.md) · [Documentation index](README.md) ·
[ESS without a GX device](ess-without-gx.md) · [Peak shaving on price](peak-shaving.md)

> [!CAUTION]
> **A test order for one installation, not instructions for yours.** It installs the
> ESS assistant in a Multi and writes to it over a path Victron documents but gives no
> support for. Nothing in it has been run on hardware yet. You do it at your own risk:
> see [Risks, responsibility and disclaimer](disclaimer.md).

Written 2026-12-05. It puts the hardware tests of
[ESS without a GX device §7](ess-without-gx.md#7-what-victron-doesnt-document-the-revised-h1)
(T1–T13) in the order to run them in winter, with the command for each, what to look
at and when to stop. The purpose is to know whether
[peak shaving on price](peak-shaving.md) can control the Multi: that rests on **hold**
(T5), **grid charging** (T6), **self-consumption** (T4) and on what the Multi does
when Home Assistant stops (T7).

"Expected" below is what Victron's documentation for the GX path suggests. It is a
hypothesis until measured. The sources are in
[ESS without a GX device](ess-without-gx.md) §3 and §10.

**Not in this run:** T9 (a full battery with sun on the solar charger). It needs sun
and waits for the summer. Until it is done, nothing here says that the Multi doesn't
export solar power.

## 1. Before the day

| # | Do | Why |
|---|---|---|
| P1 | Pick a day when you are on site for an afternoon and the IT loads can lose power for a moment. | *Send settings* restarts the Multi, which interrupts AC out 1 and AC out 2. |
| P2 | Have the grid code password, the laptop with VEConfigure, and a load of 500 to 1000 W that you can switch on AC-out (for example a fan heater). | The grid code is locked with a password. The load makes the tests readable and takes the battery down. |
| P3 | On the computer that will run the tests (the MK3 must be plugged into it): Python 3.14 or newer, `pip install serialx`, and a copy of this repository. | The [command line tool](cli.md) runs the tests. It writes to the Multi only what each command below says. |
| P4 | Disable the *Victron VE.Bus* entry in Home Assistant and run `python tools/vebus_cli.py info $PORT`. It must print the device and "no ESS assistant found". Enable the entry again. | Proves the tool and the port before the day. Only one program can use the MK3. |
| P5 | Know where the AC-in breaker of the Multi is, and where the Multi's front switch is. | Both are used below. |

`$PORT` is the MK3's path, for example
`/dev/serial/by-id/usb-VictronEnergy_MK3-USB_Interface_...-if00-port0`.

## 2. How to read the output

Every test command prints a line every 5 seconds:

```
Holding +50 W: assistant setpoint +50 W, AC in +52 W, AC out +310 W, battery -290 W, disable feed-in off, disable charge off
```

| Value | Meaning |
|---|---|
| assistant setpoint | What the assistant holds. Positive = from the grid. |
| AC in | Power on the Multi's AC input. **Positive = from the grid, negative = export.** |
| AC out | Power to the loads. |
| battery | The Multi's own DC side. **Positive = charging, negative = discharging.** The solar charger's power is not in it. |
| disable feed-in, disable charge | The assistant's two flags. |

The values are filtered by the Multi and read every 5 seconds, so something shorter
than that is not seen. Keep the SmartShunt's current and state of charge, and the
solar charger's power, open in Home Assistant as a second reading (Home Assistant
keeps running; only the *Victron VE.Bus* entry is disabled).

Save the output of every command to a file, for example by adding
`| tee -a ess-test.log` to each.

## 3. When to stop, and how

**Stop at once when:**

- *AC in* is negative for more than one reading, other than right after a load was
  switched off (T10);
- the state of charge is below 30 %, or the Multi shows a low battery or overload LED;
- AC-out loses power, or the Multi switches off or restarts by itself;
- a value moves the opposite way of what the test says.

**How, in this order:**

1. **Hold.** Press Ctrl-C, then:

   ```bash
   python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in on --disable-charge off --seconds 30 --yes
   ```

   With *disable feed-in* on, Victron says "the inverter will not feed power into the
   grid and the battery will not discharge". This doesn't depend on the sign of the
   setpoint.
2. **The front switch to *charger only*.** Victron's manual: "only the battery
   charger of the inverter/charger will operate (if mains voltage is present). The
   input voltage is also switched through to the 'AC out' terminal in this mode." The
   loads stay on while the grid is there; there is no backup. That the inverter then
   can't feed in is a reading of that text, not a quote.
3. **Go back.** Remove the ESS assistant with VEConfigure and send the settings; the
   file saved in I2 shows how everything was. Plan for a restart of the Multi.

## 4. Installing the assistant

One sitting, directly followed by the tests in §5. **Don't install the assistant and
leave**: what the Multi does with the assistant and nothing controlling it is not
documented for this case, and is the first test.

| # | Do | Source |
|---|---|---|
| I1 | Disable the *Victron VE.Bus* entry in Home Assistant. Move the MK3 to the laptop. | Only one program can use the MK3. |
| I2 | In VEConfigure: read the settings and **save them to a file**. This file is the way back. | [Design §9.2](ess-controller.md#92-order-of-work) |
| I3 | *Virtual switch* → *Do not use VS*. | ESS configuration §5.2 step 2 |
| I4 | Grid tab: *Europe: EN50549-1:2019*, *plus LOM B (compliant)*, *Use AUX1 as disable FeedIn signal* off, and the protection, frequency response and connection values. | [The grid code for ESS in Sweden §8](grid-code-sweden.md#8-the-settings-that-follow) |
| I5 | Add the ESS assistant. In its wizard: a lithium (LiFePO4) battery, sustain 25.0 V, Victron's dynamic cut-off values. **Write down every question and every answer**, also those this table doesn't list. If a question isn't covered by the baseline, stop and decide before going on. | [Baseline §11.1.1](ess-controller.md#1111-for-ess-later-not-sent) |
| I6 | Check that the charger and inverter settings are still those of the [baseline §11.1](ess-controller.md#111-multiplus-ii-veconfigure-sent-2026-12-05). | So that a change made by the wizard isn't missed. |
| I7 | *Send settings*. **The Multi restarts; AC-out is interrupted.** | |
| I8 | Read the settings back and save them to a second file. Keep it in a private place, not in the repository. | [Design §9.2](ess-controller.md#92-order-of-work) step 7 |
| I9 | Close VEConfigure. Move the MK3 to the computer that runs the tests. **Leave the Home Assistant entry disabled.** Go straight on to §5. | |

## 5. The tests

Run them in this order. Each has a result line in §7. Start with the battery as it is
(full); W1 to W4 work at any state of charge, and W4 takes the battery below 90 % for
W6. The extra load is off unless a step says otherwise. Note the solar charger's power
at each step.

### W1 — the state after power-on (T1, T2). Writes nothing

```bash
python tools/vebus_cli.py ess-status $PORT --watch 300
```

- **T2:** the first line shows the record. Expected: `assistant id 5, 2 words`. More
  than 2 words: note the line and go on.
- **T1:** note the setpoint, the two flags, and for 5 minutes *AC in*, *AC out* and
  *battery*. Expected: passthru (*AC in* about *AC out*, *battery* at or above 0).
- **Which of these is it?** (a) the grid carries the loads and the battery isn't
  discharged; (b) the battery carries the loads (*battery* negative, *AC in* near 0);
  (c) export (*AC in* negative). On (c), stop (§3, step 2 or 3). (a) or (b) decides §6.

### W2 — hold (T5, first half). The safe state

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in on --disable-charge off --seconds 120 --yes
```

- Expected: *disable feed-in on* is read back; *battery* at or above 0; *AC in* about
  *AC out*.
- This is the state every later test ends in. If it doesn't hold the battery, stop
  with the front switch (§3 step 2): the other tests have no safe state.

### W3 — the sign of the setpoint (T3). Go / no-go

Switch the extra load on, so that *AC out* is above 300 W: with a full battery a
setpoint above the load shows nothing.

```bash
python tools/vebus_cli.py ess-setpoint $PORT 100 --disable-feed-in off --disable-charge off --seconds 30 --then-hold --yes
python tools/vebus_cli.py ess-setpoint $PORT 300 --disable-feed-in off --disable-charge off --seconds 30 --then-hold --yes
```

- Expected: *AC in* about +100 W, then about +300 W. The battery supplies or takes
  the difference to *AC out*.
- **Wrong sign:** *AC in* goes to about −100 W. The command ends in hold by itself
  after 30 seconds; press Ctrl-C and run the hold command of §3 to end it sooner. That
  is about 100 W out of the Multi's input for less than a minute. **Then stop the run**
  and report: the integration's sign must be corrected before anything else.

### W4 — self-consumption (T4), and a load step (T10)

Leave the extra load on.

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in off --disable-charge off --seconds 1800 --then-hold --yes
```

- Expected: *AC in* about +50 W; *battery* about minus (*AC out* − 50 W), a little
  more because of the losses. If the inverter or the battery can't cover the loads,
  the rest comes from the grid.
- **No discharge?** Victron: the relay test before the first discharge is "performed
  once the battery voltage rises above 14V, 28V or 56V, or the SOC rises above 20%"
  (ESS FAQ Q24). Note the battery voltage and what the Multi does; that is a result.
- Let it run until the SmartShunt shows **below 90 %** (press Ctrl-C and run the hold
  command when it does; the command also ends in hold after 30 minutes).
- **T10, once during this step:** switch the extra load **off** and watch the next
  readings of *AC in*. Note the lowest value and for how many readings it stayed
  below 0. Then switch the load on again. A dip shorter than 5 seconds is not seen
  with this tool; say so in the result.

### W5 — hold from discharge, and a grid failure in hold (T5)

Leave the extra load on.

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in on --disable-charge off --seconds 600 --yes
```

- Expected: within a few readings *battery* goes from negative to at or above 0 and
  *AC in* rises to about *AC out*.
- Then **open the AC-in breaker**. Expected: AC-out stays on and the battery carries
  the loads ("In case of grid failure, this parameter will be ignored and power will
  be supplied to AC Out"). Note whether any load noticed.
- Close the breaker. Expected: the Multi connects again after about **180 seconds**,
  the waiting time set in I4. Note how long it took and what *battery* and *AC in*
  show afterwards (hold again, if the flag was kept; that is part of T8).

### W6 — grid charging (T6)

Needs the battery below 90 %. Read *AC out* from the last lines and add 500.

```bash
python tools/vebus_cli.py ess-setpoint $PORT <AC out + 500> --disable-feed-in on --disable-charge off --seconds 300 --then-hold --yes
```

- Expected: *AC in* about the setpoint; *battery* about +500 W, a little less because
  of the losses. The charge current setting (40 A) and the AC input current limit
  (9 A) bound it.
- Note the SmartShunt's current too: it is the reading that includes everything.

### W7 — both flags on (T11)

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in on --disable-charge on --seconds 120 --then-hold --yes
```

- Expected: passthru. *battery* about 0, *AC in* about *AC out*. The solar charger
  still charges the battery (seen on the SmartShunt, not in *battery*).

### W8 — the refresh stops during self-consumption (T7)

The most important result for running unattended. Extra load on.

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in off --disable-charge off --seconds 60 --watch 600 --yes
```

After 60 seconds nothing more is written; the tool only reads for 10 minutes.

- Expected (documented for the GX path only): passthru after about 60 seconds.
- Note: after how many seconds *battery* stopped being negative, **or that it never
  did**; and what the setpoint and the flags show at the end.
- Afterwards, run the hold command of §3.

### W9 — do the flags stay when the refresh stops (T8)

```bash
python tools/vebus_cli.py ess-setpoint $PORT 50 --disable-feed-in on --disable-charge off --seconds 30 --watch 600 --yes
```

- Note whether *disable feed-in* is still on, and *battery* still at or above 0, after
  10 minutes. Expected: unknown.
- **Optional, costs one more interruption of AC-out:** with the flag on, restart the
  Multi (front switch off and on), then run W1's command. Does the flag survive a
  restart? Skip it if the loads shouldn't be interrupted again; W1 already shows the
  state after a restart.

### W10 — a grid failure in self-consumption and in grid charging (T12)

Run W4's command with `--seconds 600`, open the AC-in breaker for a minute, close it,
and wait for the Multi to connect again (about 180 seconds, as in W5). Then the same with
W6's command. Expected: AC-out uninterrupted both times ("The loads are not
interrupted"). Note what the Multi does after it has connected again while the
command still runs.

### W11 — the MK3 is unplugged during self-consumption (T13)

Extra load on. Start W4's command with `--seconds 600`. When it holds, **unplug the
MK3's USB cable**. The tool stops with an error. Watch the SmartShunt's current in
Home Assistant for 10 minutes.

- Expected: as W8.
- Note after how long the discharge stopped, or that it didn't.
- Plug the MK3 in again and run the hold command of §3, then W1's command once.

## 6. Leaving the Multi afterwards

The controller that would look after the Multi isn't built. So what the Multi may be
left with depends on the results:

| Result | Leave it like this |
|---|---|
| W1 showed (a), and W8 and W11 ended with the battery not discharging | Keep the assistant. Run the hold command once, then `ess-status` to confirm. Enable the Home Assistant entry again and leave *ESS external control* **off**. |
| W1 showed (b), or W8 or W11 never stopped discharging | Without control the battery carries the loads until the Multi's own protection stops it (the dynamic cut-off; below it Victron charges the battery back to the sustain level from the grid). No minimum state of charge applies. Go back (§3 step 3) until the controller exists, unless you decide knowingly to run it like that. |
| W3 showed the wrong sign, W2 didn't hold, or any export that wasn't a load step | Go back (§3 step 3). |

In every case: don't turn on *ESS external control* in Home Assistant, and don't let
an automation write the setpoint, until the results are recorded and the next step is
decided.

## 7. The results

Fill in and send, together with the saved output.

| Step | Test | Result |
|---|---|---|
| W1 | T2: the record line | |
| W1 | T1: setpoint and flags after power-on; (a), (b) or (c) | |
| W2 | T5: hold holds the battery | |
| W3 | T3: *AC in* at +100 W and at +300 W | |
| W4 | T4: *AC in* and *battery* in self-consumption; any delay before the discharge | |
| W4 | T10: lowest *AC in* after the load was switched off, and for how long | |
| W5 | T5: time from the flag to no discharge; AC-out during the grid failure; time to connect again; state afterwards | |
| W6 | T6: setpoint, *AC in*, *battery*, the SmartShunt's current | |
| W7 | T11: *battery* and *AC in* with both flags on | |
| W8 | T7: seconds until the discharge stopped, or "never"; setpoint and flags at the end | |
| W9 | T8: the flag after 10 minutes; after a restart, if tried | |
| W10 | T12: AC-out during the two grid failures; the state after connecting again | |
| W11 | T13: seconds until the discharge stopped, or "never" | |
| – | The assistant wizard's questions and answers (I5) | |
| – | Solar charger power during the run | |
| – | T9 | Not run: waits for the summer |

The results go into [Analysis and roadmap](ANALYSIS.md) §5, and decide the release
state, the fallback time and whether the price plan may control the Multi
([Peak shaving on price §9](peak-shaving.md#9-phases), phases 1 to 3).
