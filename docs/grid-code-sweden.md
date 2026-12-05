# The grid code for ESS in Sweden — research

> **Status:** research, read on 2026-12-05. Nothing here is implemented, and the
> integration can't read or write the grid code (it isn't reachable over the MK3).
> Every statement names its source. Statements by forum users are marked as such and
> are not Victron's. Where a line is a reading of the sources and not a quote, it says
> so. **What the grid operator accepts is the operator's decision**; this page
> collects what to ask, what to compare, and the settings that follow from the
> owner's answers.

The installation: one MultiPlus-II 24/3000/70-32 on a single phase behind a three-phase
connection, no GX device, **no export wanted**. The goal is only to let the battery and
the solar carry the loads while the grid is connected, so that less is imported
([ESS without a GX device](ess-without-gx.md) §1).

## 1. Summary

- **A grid code is needed even though nothing is exported.** With the grid code left
  at *None* the Multi "will not supply battery energy to support local AC loads while
  the grid is connected" (Victron, §2).
- **The grid code doesn't decide whether power is exported.** It sets loss-of-mains
  detection and the voltage and frequency protection. Export is kept away by the ESS
  settings: [ESS without a GX device](ess-without-gx.md) §6.
- **There is no Swedish entry** in VE Configure's list, in any Victron document read,
  or in any user report found (§3).
- **The entry Victron has certified for this model is *Europe: EN50549-1:2019***
  (§4). Its default values **differ from the Swedish recommended values** in most
  rows; the Swedish values lie within the ranges the certificate lists as configurable
  (§5). No published source says whether the operator accepts the entry; the
  operator's answer for this installation is in §7.
- **Notification:** the operator's own pages contradict each other on whether a
  battery that never feeds in must be notified (§6).
- **The grid operator's answers**, as reported by the owner on 2026-12-05 (§7): no
  notification, *Europe: EN50549-1:2019* with the values changed to the Swedish ones,
  the unit's own loss-of-mains detection, no documentation of the zero export. They
  are what applies here. The values to enter are in §8.

## 2. What Victron says

| Statement | Source |
|---|---|
| "Where this setting is left as None, the system will not supply battery energy to support local AC loads while the grid is connected. It must be changed even where there is no intention to export DC energy to the grid." | [ESS manual, configuration][ess-conf] §5.2 |
| "Q4: I use ESS, but have disabled feed-back, is a grid-code still required? A: Yes, also in this case LOM is required to make for a safe and also local regulations compliant system." | [Grid codes and loss of mains detection][lom] |
| "ESS always requires anti-islanding." "In case there is no certified product available for the country of installation, install an external anti-islanding device." | [ESS manual, system design][ess-design] §3.7 |
| "BE AWARE: Whether a Multi/Quattro is approved for a certain country CANNOT be concluded from the fact that VEConfigure shows the option. Check the safety certificates on our website to see the allowed models for your country." | [lom] |
| "On the MultiPlus-II models, all grid codes use Type B, and Type A is no longer used." (the kind of loss-of-mains detection) | [lom] |
| "If the local grid code is not supported by the inverter/charger an external certified interface device should be used to connect the inverter/charger to the grid." | [MultiPlus-II manual][mp2-pdf] (Rev 14, 07/2026) |
| "A grid-connected installation is subject to national regulations and to the requirements of the local grid operator. Confirm that the installation is permitted and that any required approval has been obtained before connecting to the grid." | [ESS manual, safety instructions][ess-safety] |
| "Grid code setting is not yet available in VictronConnect." (VE Configure is needed) | [VictronConnect configuration guide for VE.Bus products][vc-guide] (Rev 04, 06/2024) |

**The password.** "Once set, a password will be required to disable grid code
compliance or change grid code related parameters." ([MultiPlus-II manual][mp2-pdf]
§2.4). "Grid tab: configure the country/grid code. A password is required, available
from the supplier." ([ess-conf] §5.2). "Where can I get the password? A: From your
dealer." ([lom]). Victron doesn't publish it, and it is not written down in this
repository. Changing single protection values after a grid code is chosen is one of the
things it is needed for.

**Zero export is a target the control loop regulates to.** "A system regulating to
exactly 0 W will tend to overshoot into export when a large load switches off before
the system can react; a small positive setpoint keeps the flow drawing slightly from
the grid instead." ([ess-conf] §5.12; the default grid setpoint is 50 W.) What that
means without a GX device is in [ESS without a GX device](ess-without-gx.md) §6.

## 3. The entries in VE Configure

Victron publishes no complete list; [lom] names only "None", "Other" and the German
entry in passing. The list can be seen without hardware in VE Configure's demo mode
("Fake target with full options", [VEConfigure manual][vec-demo]). That was not done
here.

Entries found in settings that users exported from VE Configure and posted on
[community.victronenergy.com](https://community.victronenergy.com) (user posts; a
partial list):

- "None: (feeding energy from DC to grid not allowed)"
- "Other: not compliant to any grid code standard"
- "Europe: EN50549-1:2019"
- "Germany: VDE-AR-N 4105:2018-11, internal NS protection" / "… external NS protection"
- "Belgium: C10/11 ed. 2.1:2019-09"
- "Denmark: DK2, Eastern Denmark (Technical regulation 3.3.1)"
- "France: VDE V 0126-1-1 VFR 2019"
- "Australia A / B: AS/NZS 4777.2:2020 …"

Victron's own change notes ([VictronConnect and firmware change log][vc-beta]) add
Denmark (v473) and France (v466); certificates on Victron's site name Czech and Polish
entries. **No source mentions a Swedish entry.** Two Swedish users wrote the same on
Victron's forum: "Sverige finns inte med bland de ca 10 andra länderna i listan"
([2019][sw-2019]) and "Where do you find Grid Codes for Sweden? I'am not feeding in to
the grid, but to configure ESS I need the code." ([2023][sw-2023], unanswered).

The `Områdes-id` on a Swedish grid invoice is not a grid code. It identifies the
settlement grid area (*nätavräkningsområde*) the connection point belongs to
([EIFS 2025:1][eifs-2025]).

## 4. Certificates and listings for the MultiPlus-II 24/3000/70-32

From the downloads of [Victron's product page][mp2-page] unless another source is
given. None of the documents there mentions Sweden, EIFS 2018:2 or a Swedish operator.

| Document | What it says |
|---|---|
| [Kiwa 24-105-01][cert-24] (issued 2025-10-01) | EN 50549-1:2019, tested to EN 50549-10:2022. Covers "MultiPlus-II 24/3000/70-32 230V" and the GX model, software "2611508". Has the table of default values used in §5. Limitation: "if the inverter detects voltages of <80%Un and above >115%Un the inverter immediately switches to a "VRT/UPS" mode": it stops injecting current at AC-in and keeps supplying AC-out. |
| [Kiwa 19-183-02][cert-19] (2021-02-16) | EN 50549-1:2019, the same model. Limitations: "Voltage related active power reduction is not implemented. UVRT capability is not implemented." |
| [Kiwa 20-128-02][cert-62116] (2021-02-17) | IEC 62116:2014, anti-islanding. |
| [Kiwa 20-065-02][cert-dk] (2021-02-17) | Denmark, TR 3.3.1. |
| Rikta Rätt, Energiföretagen's list of 2026-11-23 ([PDF][rikta-pdf], [CSV][rikta-csv]; the two have the same Victron rows) | Row 577: "Victron Energy; MultiPlus-II 230 V 24/3000/70-32; Programvara 471; Effekt 2,4 kW; Antal faser 3; Sol/Batteri; Granskad 2022-02-07; Hybrid". Energiföretagen: the review checks "att anläggningarna kan ställas in rätt, inte att de är inställda rätt", the list "har … ingen legal status", and it is "inte fullt anpassad för energilager" ([Rikta Rätt][rikta]). |

The firmware here is 556, later than the versions on the certificate (508, if the last
three digits of "2611508" are the version, as in Victron's notation "xxxx510"; that is
a reading) and on Rikta Rätt (471). No document was found that lists 556 for this
model. Rikta Rätt's later Victron rows give the software in the certificate's
seven-digit form, for example "2629467" for the MultiPlus-II 48/3000/35-32 (row 2124,
reviewed 2025-08-05); none of them is for a 24 V model.

**The phases column on Rikta Rätt.** The list has 17 Victron rows. The 24 V model is
in two of them, 577 and 578 (the GX model), both reviewed 2022-02-07 and both with
*Antal faser* 3. The Victron rows with *Antal faser* 1 are all 48 V models (rows 1310,
1311, 2118–2125 and 3451). The list has no explanation of the column; the
[application form][rikta-form] has the field "Anslutning: Enfas / Trefas". This
installation is one unit on one phase, so the list has no row that names this model
with one phase. What the 3 stands for on a single-phase unit of 2,4 kW isn't stated
(§9). Energiföretagen on what a listing means: "Att finnas med på Rikta Rätt-listan är
inte en förutsättning för att en växelriktare ska kunna anslutas till elnätet", and it
"innebär inte ett formellt godkännande av växelriktaren" ([Rikta Rätt][rikta]). The
operator's answers for this installation are in §7.

The list is being replaced: "Rikta Rätt 1.0 kommer upprätthållas fram till september
2027", and its CSV version "avpubliceras till årsskiftet 2027/2028" ([Rikta
Rätt][rikta]). The two links to the list above are to the version of 2026-11-23 and
may stop working then.

## 5. The values: Sweden compared with *Europe: EN50549-1:2019*

**Sweden.** The values a Swedish grid operator asks for are the recommended values of
Energiföretagen's handbook ALP. They are printed in Ellevio's form
["Anmälan anslutning av produktionsanläggning (Typ A)"][ellevio-typa] (protection
settings "Ställs in enligt rekommenderade värden (… ALP). Om inte, ska nedan tabell
fyllas i") and in the [Rikta Rätt application form][rikta-form]. The frequency
requirements are from [EIFS 2018:2][eifs-2018] chapter 3. The form says about storage:
"I väntan på uppdaterade regelverk ska samma regler tillämpas på ett energilager."

**Victron.** The defaults and the configurable ranges are from the parameter table in
the annex of [Kiwa 24-105-01][cert-24].

| Function | Sweden (ALP / EIFS 2018:2) | Victron default | Victron configurable range | Compared |
|---|---|---|---|---|
| Overvoltage, slow | 253,0 V for 60 s | No 60 s stage. 10-minute running mean 110 % Un | Stage 1: 100–125 % Un, 0–200 s | Differs |
| Overvoltage, fast | 264,5 V for 0,2 s | Stage 1: 115 % Un, 0,5 s. Stage 2: 120 % Un, 0,2 s | Stage 2: 100–130 % Un, 0–6,5 s | Differs |
| Undervoltage | 195,5 V for 0,2 s | Stage 1: 85 % Un, 0,5 s. Stage 2: 80 % Un, 0,2 s | Stage 1: 78–100 % Un, 0–200 s | Same level, other time |
| Overfrequency | > 51,5 Hz for 0,5 s | Stage 1: 52,70 Hz, 30 s. Stage 2: 53,00 Hz, 0,2 s | Stage 1: 50,00–54,90 Hz, 0–200 s | Differs |
| Underfrequency | < 47,5 Hz for 0,5 s | Stage 1: 47,50 Hz, 30 s. Stage 2: 47,00 Hz, 0,2 s | Stage 1: 45,10–50,00 Hz, 0–200 s | Same level, other time |
| Protection against islanding | 2,5 Hz/s for 0,5 s | No such parameter in the table. Loss-of-mains detection is "Type B" ([lom]); ROCOF *immunity* "expected to be better than 2Hz/s" | – | Can't be compared |
| Power reduction at overfrequency, start | 50,5 Hz | 50,2 Hz | 50–55 Hz | Differs |
| … droop | 8 % | 5 % | 1–12,5 % | Differs |
| Reconnection after a trip | 47,5–50,1 Hz for at least 3 minutes | 49,5–50,2 Hz, 85–110 % Un, 60 s | 45–50 Hz, 50–55 Hz, 15–1200 s | Differs |
| Ramp after connection, 49,9–50,1 Hz | At most 10 % of nominal power per minute | After a trip "100% / 600s (=10%/min)"; when starting, ramp disabled | 0–1200 s | Same after a trip |
| *Use Aux 1 as disable FeedIn signal* | – | **Yes** | yes / no | See [ESS without a GX device](ess-without-gx.md) §8 |

With Un = 230 V, 253,0 V is 110 %, 264,5 V is 115 % and 195,5 V is 85 % (arithmetic,
not a quote).

Readings, not quotes:

- The defaults of *Europe: EN50549-1:2019* are **not** the Swedish values. The entry
  alone doesn't make the settings Swedish.
- Every Swedish value in the table that has a Victron parameter lies within the
  configurable range the certificate lists. Whether the unit still counts as certified
  with changed values is not stated in any published source. The operator's answer for
  this installation is in §7.
- The Multi's AC limits today, without a grid code (180 / 187 / 265 / 270 V,
  [baseline](ess-controller.md#11-settings-baseline)), match
  neither column.

**A user's settings (not Victron, not confirmed by an operator).** A Swedish user of a
three-phase Quattro-II posted an export with "Europe: EN50549-1:2019", "Above selected
gridcode plus LOM B (compliant)" and values that follow the Swedish column: over
voltage stage 1 110 % / 60 s and stage 2 115 % / 0,2 s, under voltage stage 1 85 % /
0,2 s, over frequency stage 1 51,5 Hz / 0,5 s, under frequency stage 1 47,5 Hz / 0,5 s,
and "Use AUX1 as disable FeedIn signal: unchecked"
([community, 2025-09-12][zebban]). The post doesn't say who chose them or whether the
operator asked for them. It shows that the values can be entered, nothing more.

Other operators differ in details: Mälarenergi gives the 60 s stage as "230 V + 11%"
([technical instructions, 2025][malarenergi]), and older documents built on SS-EN 50438
give 51 Hz and 47 Hz (E.ON as quoted by a user in [2019][sw-2019]).

## 6. Must a battery that never feeds in be notified?

The sources disagree, and no source settles it for an inverter that runs in parallel
with the grid and is set not to export.

| Source | Says |
|---|---|
| [Ellevio, battery storage][ellevio-batt] (updated 2026-02-25) | "Om batterilagret enbart ska användas för att konsumera el och därmed inte mata in el till elnätet, behöver anläggningen inte anmälas till Ellevio." |
| [Ellevio, terms ELNÄT 2025 K][ellevio-terms] | 2.4: "Konsumenten får inte ansluta en produktions- eller energilagringsanläggning till elnätet utan elnätsföretagets godkännande." 5.9 names "batteri (energilager)" among the changes that must be notified in writing before the work starts; 5.10 requires a completion notice before it is taken into use. |
| [Elsäkerhetsverket][elsak] (2026-12-03) | "En skriftlig föranmälan ska göras till elnätsbolaget innan installationsarbetet påbörjas." "Innan ditt nya energilager tas i drift ska det … färdiganmälas till elnätsbolaget." No exemption for storage that doesn't export. |
| [RfG][rfg] Art. 3(2)(d); [Ei][ei-rfg] | The regulation doesn't apply to "storage devices"; "For connecting units that are only storage (excluding pump-storage), RfG and EIFS 2018:2 is not applicable." The requirements then come from the operator's own conditions. |
| [Ellevio, guide for power-generating modules][ellevio-guide] and the Typ A form | The operator applies the rules for generation to storage that can exchange active power at the connection point. |
| [Ellevio, before the installation][ellevio-innan] | "1-fasig anslutning ska inte överstiga 3kW installerad effekt." A limitation "innebär att du kan producera el och använda den direkt men inte mata in producerad el till elnätet". |

Ellevio's route for a notification: an authorised installer files it in the
installers' web; "Om anmälan gäller enbart batterilager behöver installatören även
bifoga en ALP-blankett." ([ellevio-batt]).

## 7. The questions for the grid operator, and the answers

1. Must a battery inverter that runs in parallel with the grid on one phase
   (MultiPlus-II 24/3000/70-32, 2,4 kW, on Rikta Rätt), set never to feed in, be
   notified (*föranmälan* / *färdiganmälan*)? The battery page says no, the terms
   ELNÄT 2025 K 2.4 and 5.9 say yes.
2. Is Victron's setting *Europe: EN50549-1:2019* with loss-of-mains detection
   accepted, and must the protection values be changed to the ALP values (§5)?
3. Is the unit's loss-of-mains detection accepted as protection against islanding
   (the form asks for 2,5 Hz/s for 0,5 s, which the unit has no setting for), or is an
   external device required?
4. Does zero export need to be documented as a "limitation", and how?

**The answers (2026-12-05):** 1 no; 2 yes (the entry is accepted and the values are to
be changed); 3 yes (the unit's own detection is accepted); 4 no.

The owner states that these are the grid operator's answers and that the operator has
already approved: the owner holds the operator's documentation from the installation
of the house's main system. Those documents are not in this repository, so the answers
are recorded here on the owner's word. They are what applies to this installation, and
what the settings in §8 rest on.

## 8. The settings that follow

For the *Grid* tab and the *European grid code settings* tab in VE Configure. The
levels are entered in % of Un (230 V). The names in the second column are the ones in
the certificate's parameter table ([Kiwa 24-105-01][cert-24], column "Parameter name in
the generating unit") and in a user's export of the tab ([zebban]); VE Configure's own
labels may differ slightly. Victron's manual doesn't describe these fields
([VEConfigure manual, grid settings][vec-grid]). Changing them needs the grid code
password (§2).

| Setting | Value | From |
|---|---|---|
| Country / grid code standard | **Europe: EN50549-1:2019** | Answer 2; the entry certified for this model (§4) |
| AC input | **Above selected gridcode plus LOM B (compliant)** | Answer 3; "all grid codes use Type B" ([lom]) |
| Use AUX1 as disable FeedIn signal | **off** (the default is on) | Nothing is wired to AUX1 ([ESS without a GX device](ess-without-gx.md) §8) |

**A. Protection (the ALP values of §5).**

| Setting | Value | Default | Swedish value it stands for |
|---|---|---|---|
| Over voltage stage 1 (U>) | **110 % Un, 60 s** | 115 % Un, 0,5 s | 253,0 V for 60 s |
| Over voltage stage 2 (U>>) | **115 % Un, 0,2 s** | 120 % Un, 0,2 s | 264,5 V for 0,2 s |
| Under voltage stage 1 (U<) | **85 % Un, 0,2 s** | 85 % Un, 0,5 s | 195,5 V for 0,2 s |
| Over frequency stage 1 (f>) | **51,5 Hz, 0,5 s** | 52,70 Hz, 30 s | > 51,5 Hz for 0,5 s |
| Under frequency stage 1 (f<) | **47,5 Hz, 0,5 s** | 47,50 Hz, 30 s | < 47,5 Hz for 0,5 s |
| Rise-in-voltage protection (10-minute mean) | 110 % Un (leave) | 110 % Un | No Swedish row |
| Under voltage stage 2, under and over frequency stage 2 | leave (80 % Un / 0,2 s; 47,00 Hz / 0,2 s; 53,00 Hz / 0,2 s) | – | No Swedish rows. Each lies beyond its stage 1, which now trips at least as fast |
| Protection against islanding, 2,5 Hz/s | no setting | – | Answer 3 |

All values are inside the configurable ranges of §5. Putting the 60 s stage in stage 1
and the 0,2 s stage in stage 2 follows the ranges (stage 1 allows up to 200 s, stage 2
up to 6,5 s) and is what the user's export shows; it is a reading, not a Victron
instruction.

**B. Frequency response and connection (EIFS 2018:2 chapter 3, page 3 of the form).**
These rows are about power fed into the grid, which this installation doesn't do. The
owner decided on 2026-12-05 to set them to the Swedish values as well.

| Setting | Value | Default | Range | Swedish requirement it stands for |
|---|---|---|---|---|
| Start freq f> (power reduction at overfrequency) | **50,5 Hz** | 50,2 Hz | 50–55 Hz | Threshold 50,5 Hz (3 §) |
| Droop f> | **8 %** | 5 % | 1–12,5 % | Droop 8 % (4 §) |
| Connect and re-connect: low frequency | **47,5 Hz** | 49,5 Hz | 45–50 Hz | Connection only within 47,5–50,1 Hz (8 §) |
| Connect and re-connect: high frequency | **50,1 Hz** | 50,1 Hz (connect), 50,2 Hz (re-connect) | 50–55 Hz | As above |
| Connect and re-connect: waiting time | **180 s** | 60 s | 15–1200 s | "minst tre sammanhängande minuter" (8 §) |
| Connect and re-connect: power ramp | **600 s** (10 % per minute) | re-connect 600 s; connect disabled | 0–1200 s | At most 10 % of nominal power per minute at 49,9–50,1 Hz (9 §) |
| Stop freq f>, stop delay f>, start delay f>, the f< rows, the connect voltages | leave | – | – | No Swedish rows found |

The Multi has one ramp per case, not one per frequency band as 9 § has; 600 s is the
slower of the two that 9 § allows (a reading).

After *Send settings*: read the settings back, export them to a file, and note the
values in the [baseline](ess-controller.md#1111-for-ess-later-not-sent). The rest of
the steps before and after the ESS assistant are in
[ESS without a GX device](ess-without-gx.md) §8.

## 9. Not found

- A Swedish entry in VE Configure, or any Victron statement about which entry to use
  in Sweden or how the Swedish values deviate from the European defaults.
- A complete list of the entries published by Victron.
- A certificate that lists firmware 556 for this model, and Victron's full change
  notes for the VE.Bus firmware after v510.
- What *Antal faser* 3 means on Rikta Rätt's rows for the single-phase 24 V model, and
  a row for that model with one phase (§4).
- A post where a Swedish user says an operator accepted a specific Victron entry.
- The text of ALP (behind a login) and of SS-EN 50549-1 with any Swedish annex
  (behind a paywall). The Swedish values above are from the forms that cite them.

## 10. Sources

Victron Energy: [ESS manual, configuration][ess-conf], [system design][ess-design],
[safety instructions][ess-safety]; [VE.Bus grid codes and loss of mains
detection][lom]; [MultiPlus-II manual][mp2-pdf]; [VEConfigure manual, demo
mode][vec-demo] and [grid settings][vec-grid]; [VictronConnect configuration guide for VE.Bus products][vc-guide];
[change log][vc-beta]; certificates [24-105-01][cert-24], [19-183-02][cert-19],
[20-128-02][cert-62116], [20-065-02][cert-dk] from the [product page][mp2-page].

Sweden: [EIFS 2018:2][eifs-2018], [EIFS 2025:1][eifs-2025], [Ei on the network
codes][ei-rfg], [RfG, Regulation (EU) 2016/631][rfg], [Elsäkerhetsverket][elsak],
Energiföretagen's [Rikta Rätt][rikta] (the list as [PDF][rikta-pdf] and
[CSV][rikta-csv], [form][rikta-form]),
Ellevio's [Typ A form][ellevio-typa], [battery page][ellevio-batt],
[terms][ellevio-terms], [guide][ellevio-guide] and [installation page][ellevio-innan],
[Mälarenergi][malarenergi].

User posts on Victron's forums, as evidence only: [2019][sw-2019], [2023][sw-2023],
[2025][zebban].

[ess-conf]: https://www.victronenergy.com/media/pg/Energy_Storage_System/en/configuration.html
[ess-design]: https://www.victronenergy.com/media/pg/Energy_Storage_System/en/system-design.html
[ess-safety]: https://www.victronenergy.com/media/pg/Energy_Storage_System/en/safety-instructions.html
[lom]: https://www.victronenergy.com/live/ve.bus:grid-codes-and-loss-of-mains-detection
[mp2-pdf]: https://www.victronenergy.com/upload/documents/MultiPlus-II_230V/32424-MultiPlus-II___Quattro-II-pdf-en.pdf
[mp2-page]: https://www.victronenergy.com/inverters-chargers/multiplus-ii
[vec-demo]: https://www.victronenergy.com/media/pg/VEConfigure_Manual/en/demo-mode-menu-option---fake-target-with-full-options-.html
[vec-grid]: https://www.victronenergy.com/media/pg/VEConfigure_Manual/en/grid-settings.html
[vc-guide]: https://www.victronenergy.com/media/pg/VictronConnect_configuration_guide_for_VE.Bus_products/en/description-of-settings.html
[vc-beta]: https://www.victronenergy.com/live/victronconnect:beta
[cert-24]: https://www.victronenergy.com/upload/documents/Certificate-ESS-EN-50549-1-EN-50549-10-MultiPlus-II-(GX)-24V-3kV-48V-3kV-4,5kV-5kV-6.5kV.pdf
[cert-19]: https://www.victronenergy.com/upload/documents/Certificate-ESS-EN-50549-1-all-MultiPlus-II-(GX)-3k-&-5k.pdf
[cert-62116]: https://www.victronenergy.com/upload/documents/Certificate-ESS-IEC-62116-all-MultiPlus-II-and-MultiPlus-II-GX.pdf
[cert-dk]: https://www.victronenergy.com/upload/documents/Certificate-ESS-Denmark-all-MultiPlus-II-and-MultiPlus-II-GX.pdf
[eifs-2018]: https://lagen.nu/eifs/2018:2
[eifs-2025]: https://ei.se/download/18.5094606019684fe27e01895/1746156902909/EIFS-2025-1-om-m%C3%A4tning-och-rapportering-av-%C3%B6verf%C3%B6rd-el.pdf
[ei-rfg]: https://ei.se/ei-in-english/electricity/information-regarding-network-codes-for-grid-connection
[rfg]: https://www.legislation.gov.uk/eur/2016/631/article/3
[elsak]: https://www.elsakerhetsverket.se/privatpersoner/din-elanlaggning/bygga-och-renovera/installation-av-batterilager/planera-ditt-batterilager/
[rikta]: https://www.energiforetagen.se/energifakta/elsystemet/produktion/solceller/rikta-ratt--vaxelriktare-for-solceller
[rikta-pdf]: https://www.energiforetagen.se/4ad19f/globalassets/medlemsportalen-oppet/rikta-ratt/rikta-ratt-26-11-23.pdf
[rikta-csv]: https://www.energiforetagen.se/4ad4ec/globalassets/medlemsportalen-oppet/rikta-ratt/rikta-ratt-26-11-23.csv
[rikta-form]: https://www.energiforetagen.se/492bc8/globalassets/energiforetagen/energifakta/el/riktaratt_sv.pdf
[ellevio-typa]: https://www.ellevio.se/globalassets/content/ovrigt/ellevio-anmalan-av-produktionsanlaggning-typ-a.pdf
[ellevio-batt]: https://www.ellevio.se/elnatsanslutning/batterilager/
[ellevio-terms]: https://www.ellevio.se/abonnemang/villkor/privat/
[ellevio-guide]: https://www.ellevio.se/globalassets/block/accordions/guide-till-anslutning-av-kraftproduktionsmoduler.pdf
[ellevio-innan]: https://www.ellevio.se/elnatsanslutning/solceller-steg-for-steg/innan-installation/
[malarenergi]: https://www.malarenergi.se/globalassets/dokument/elnat/tekniska-anvisningar-for-anslutning-till-malarenergi-elnat-250922.pdf
[sw-2019]: https://communityarchive.victronenergy.com/questions/17387/multiplus-och-multiplus-ii-in-sweden.html
[sw-2023]: https://communityarchive.victronenergy.com/questions/118617/where-to-find-a-list-of-grid-codes-for-mutliplus-i.html
[zebban]: https://community.victronenergy.com/t/rcd-tripping-on-my-atlas-copco-p8000t-on-connect/44848
