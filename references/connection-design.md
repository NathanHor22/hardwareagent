# Evidence-based connection design

Reviewed 2026-10-21 against the current local tools.
This workflow turns a request into a reviewable circuit and bench plan.
Catalog entries and connection patterns are retrieval aids; physical pins remain to be resolved.

## 1. Turn the request into constraints

Record intended function, inputs/outputs, supply sources and operating environment.
Identify voltage, current, timing, memory, radio-band and mechanical constraints.
Mark missing information as unknown and explain which design decision depends on it.
Select a known build recipe only when its assumptions match those constraints.
Save requirements, alternatives and unresolved questions with the project.

## 2. Resolve the exact purchased item

Separate the IC, module, carrier board and cable assembly.
Record manufacturer part number, regional suffix, package and board revision.
Read recommended operating conditions, pin functions and reference circuit.
For a carrier, obtain its own schematic and connector view.
Match the footprint pad numbering to the datasheet package drawing.
Record power-input voltage separately from signal-domain voltage.
The EG915U guide, for example, documents the bare module's 1.8 V UART domain. [Quectel guide](https://quectel.com/content/uploads/2024/02/Quectel_EG915U_Series_Hardware_Design_V1.1.pdf)

## 3. Produce explicit nets

For each connection record source component/pin, destination component/pin, net name and purpose.
Add voltage domain, direction, default state, pull-up/down, and supporting evidence.
A useful row looks like:
`host TX -> level translator -> modem MAIN_RXD; translated into the documented receiver domain`.
Resolve logical labels into physical pins only after the exact variant is known.
Include reset, boot, enable, programming and unused-pin requirements.
A complete diagram also includes grounds, bypass capacitors, bulk capacitors and load paths.
Check connector numbering from the drawing's stated viewing direction.

## 4. Check static logic compatibility

Call `check_logic_connection(driver, receiver, common_ground_confirmed=None)`.
It accepts the following fields:

| Driver object | Receiver object |
|---|---|
| `output_max_v` | `input_max_v` |
| `output_min_v` | `input_min_v` |
| `voh_min_v` | `vih_min_v` |
| `vol_max_v` | `vil_max_v` |
| `evidence_urls` | `evidence_urls` |

Enter worst-case values at the relevant supply, load and temperature.
Use recommended input limits; absolute maximum ratings are stress limits.
The tool checks output range and the inequalities:
`VOH(min) >= VIH(min)` and `VOL(max) <= VIL(max)`.
Calculate high margin as `VOH(min) - VIH(min)`.
Calculate low margin as `VIL(max) - VOL(max)`.
Omitted values produce unknown checks; a plausible nominal voltage does not fill them.
Supply references in both objects, and confirm a common signal reference when directly coupled.
The tool checks URL syntax, not source contents.
It does not check timing, current, power-off tolerance, pin mux or complete circuit behavior.
Its strongest result is `passes_supplied_static_checks`, not a completed design.

## 5. Calculate I2C pull-ups

Call `check_i2c_pullups(pullup_voltage_v, vol_max_v, sink_current_ma,`
`bus_capacitance_pf, rise_time_ns, resistor_ohms=None)`.
The implementation uses these first-order relations:

`Rmin = (Vpullup - VOLmax) / IOL`
`Rmax = tr(max) / (0.8473 * Cbus)`

Use amperes, farads and seconds in the equations; the tool converts mA, pF and ns.
Use the weakest device's guaranteed sink capability and total active-segment capacitance.
These are the approach documented by TI and NXP. [TI calculation](https://www.ti.com/lit/an/slva689/slva689.pdf), [NXP specification](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)
For assumed inputs 3.3 V, 0.4 V, 3 mA, 100 pF and 300 ns:
`Rmin = 966.7 ohms; Rmax = 3540.7 ohms`.
A 2.2 kohm equivalent pull-up lies in that interval.
These are illustrative assumptions, not specifications of a selected device.

Combine populated board resistors using `1/Req = sum(1/Ri)`.
Two 4.7 kohm pull-ups give an equivalent 2.35 kohm.
If the interval is empty, revise capacitance, speed or buffering; do not choose an arbitrary resistor.
Then check pull-up voltage compatibility, bus timing and address conflicts separately.
An I2C switch can separate same-address devices only when conflicting segments are not enabled together.

## 6. Budget power and loads

Tabulate each rail's normal, startup and peak current with the conditions that produce them.
Check regulator input/output range, dropout, efficiency, transient response and thermal performance.
Estimate resistive loss with `P = I^2 * R` and voltage drop with `Vdrop = I * R`.
For a current shunt, verify both sensed differential voltage and resistor dissipation.
The INA219 reference design explains shunt selection and calibration. [INA219 datasheet](https://www.ti.com/lit/ds/symlink/ina219.pdf)
Include connectors, cables and PCB copper in the load path.
Specify local ceramic bypass and bulk capacitance from the component reference design.
Radio transmit peaks and motor stall current need their actual conditions, not average consumption.
Do not transfer an IC peak-current rating to a generic carrier's continuous-current rating.
DRV8833 continuous capability depends on package and thermal design. [DRV8833 product](https://www.ti.com/product/DRV8833)

## 7. Check the chosen interface

For UART, cross TX/RX and verify baud, polarity, levels and any flow control.
For SPI, verify chip select, clock mode, read-data direction and maximum usable timing.
For I2S, distinguish amplifier input from microphone output and set channel/word format.
MAX98357A uses standard I2S; its B variant uses left-justified audio. [Amplifier datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX98357A-MAX98357B.pdf)
For analog inputs, check full-scale setting, common-mode range, reference and input protection.
An ADS1115 PGA range does not permit analog voltage beyond its supply rails. [ADS1115 datasheet](https://www.ti.com/lit/ds/symlink/ads1115.pdf)
For displays, obtain panel-specific initialization, FPC mapping and backlight requirements.
For radios, confirm region, antenna, frequency settings and firmware compatibility.

## 8. Make the result reviewable

Deliver a BOM of exact variants and conditional substitutes with their differences.
Provide the netlist, support-component values and evidence for each electrical limit.
Provide firmware/interface settings and a compact bring-up sequence.
State every unresolved item beside the connection it blocks.
Run schematic/ERC/DRC checks when an editor is connected, then review reference-circuit requirements.
Those checks do not establish that the assembled circuit functions.

## 9. Bring up and learn

Inspect actual part orientation, labels, rails and continuity before applying power.
Begin with the supply path, then reset/programming, then one interface and load at a time.
Measure rails under relevant load and read identity/status registers where available.
Compare actual measurements with the predicted values and record discrepancies.
Store test conditions, instrument, firmware revision and observed result.
A webcam can add visible evidence later; it cannot measure voltage or continuity.
Promote a circuit block to a reusable tested recipe only after its stated tests were performed.
Preserve exact board/part revisions so later substitutions trigger a fresh check.

