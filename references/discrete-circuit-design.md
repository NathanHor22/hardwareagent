# Circuit building blocks and explicit part counts

The companion `data/circuit-blocks.json` contains 14 reusable circuit blocks. Each block gives component roles, explicit package quantities, conditional support parts, logical nets, selection equations, an assumed example, and primary sources. The examples are calculations to adapt to a selected part and load; they are not electrically tested boards. Package pin numbers must come from the exact ordered part's current datasheet.

| Block | Explicit transistor packages per instance | Main supporting parts |
| --- | ---: | --- |
| LED current limit | 0 | One LED and one series resistor |
| BJT low-side switch | 1 NPN | Base resistor; base bleed and coil diode when their conditions apply |
| NMOS low-side switch | 1 NMOS | Gate resistor and pull-down; inductive clamp, bulk and bypass capacitors when needed |
| PMOS high-side switch driven by NPN | 1 PMOS + 1 NPN | Four bias/drive resistors; gate-source Zener when required by supply and transient range |
| Integrated load switch | 0 external | One switch IC, input/output capacitors, enable bias; optional slew capacitor and discharge resistor |
| Four-NMOS H-bridge | 4 NMOS | One gate-driver IC, shunt, six capacitors and fault pull-up; optional IDRIVE resistor and four gate resistors |
| Two-channel I2C level shifter | 2 NMOS | Four pull-up functions, counting pull-ups already on connected boards |
| RC button debounce | 0 external | Two resistors and one capacitor; Schmitt buffer and its bypass capacitor when needed |
| Relay coil with diode and Zener | 1 NMOS | Two gate resistors, rectifier, Zener, and relay |
| Sensor divider to ADC | 0 | Two resistors; optional isolation resistor and filter capacitor |
| LDO and local decoupling | 0 external | Regulator IC, input/output capacitors and enable bias; load-local and bulk capacitors when required |
| Single-cell charger with power path | 0 external | Charger IC, three capacitors, three programming resistors, NTC and protected cell; optional termination resistor |
| Open-drain pull-up | 0 external | One pull-up resistor; optional filter capacitor |
| Op-amp ADC buffer | 0 external | One op-amp IC and bypass capacitor; isolation resistor and reservoir capacitor when required |

Counts are per instance, except the I2C block explicitly covers SDA and SCL together. A dual transistor package is not automatically interchangeable with two individually specified packages. Transistors inside a driver, charger, regulator, op-amp or load-switch IC do not appear as discrete transistor packages. Conditional parts must be resolved from the block's conditions before ordering a complete BOM. A load, connector, battery, external reference source or protection assembly may add physical parts beyond the control stage.

## Selection decisions

Use a BJT's saturation test conditions to select a forced collector/base-current ratio, then check the GPIO's guaranteed output-high voltage and allowed source current. The 2N3904 example uses the manufacturer's 50 mA collector/5 mA base test point. Small-signal current gain is not a saturation design guarantee. Check the selected package's emitter/base/collector assignment. [onsemi 2N3903/2N3904 datasheet](https://www.onsemi.com/pdf/datasheet/2n3903-d.pdf).

Select a MOSFET from guaranteed on-resistance at the available gate voltage, with temperature, current, safe operating area and switching losses considered. Gate threshold only establishes the start of conduction under its test condition. Gate resistor values depend on allowed driver peak current and switching speed; a pull-down depends on leakage, noise and turn-off behavior. [AO3400A datasheet](https://www.aosmd.com/res/data_sheets/AO3400A.pdf), [Nexperia high-side switching application note](https://assets.nexperia.com/documents/application-note/AN90059.pdf).

The PMOS/NPN block adds an NPN to pull the PMOS gate below its source. A source-to-gate pull-up turns it off. The gate path resistor limits current if a Zener clamps gate-source voltage; verify that the clamp has adequate current and pulse rating throughout the supply range. Its deliberately simple resistive turn-off suits enables and modest switching rates. The integrated load-switch block provides an alternative with device-specific slew and discharge behavior. [Nexperia AN90059](https://assets.nexperia.com/documents/application-note/AN90059.pdf), [TI TPS22918 datasheet](https://www.ti.com/lit/ds/symlink/tps22918.pdf).

A four-NMOS H-bridge needs four external power transistors and suitable high-side/low-side gate drive, current sensing, local supply support, and prevention of cross-conduction. The example uses DRV8701's charge pump and outputs. Its VREF input is assumed to come from a suitable host analog reference; add and count a reference or divider if the host does not supply it. Choose current limiting from motor stall conditions and thermal limits. Do not place the low-side switch's single flyback diode across a motor whose polarity reverses. [TI DRV8701 datasheet](https://www.ti.com/lit/ds/symlink/drv8701.pdf).

For a unidirectional low-side coil, the ordinary flyback diode has its anode at the switched coil terminal and cathode at positive coil supply. The diode/Zener relay block instead puts a reverse-biased Zener in series with that diode so the coil can develop a higher reverse voltage after turn-off. Check switch voltage, clamp energy and relay contact behavior; an electrical decay calculation is not a guaranteed mechanical release time. [TE relay coil suppression](https://www.te.com/en/products/relays-and-contactors/electromechanical-relays/intersection/relay-coil-suppression-dc-relays.html), [TI inductive load discharge note](https://www.ti.com/lit/pdf/slvaf04).

The two-FET I2C topology uses one FET per bidirectional open-drain line. Pull-up selection must satisfy low-level sink current on both connected sides and the allowed rise time. Onboard pull-ups combine in parallel. This topology does not establish suitability for push-pull clocks, SPI, UART or arbitrary speed/voltage combinations. [Nexperia AN10441](https://assets.nexperia.com/documents/application-note/AN10441.pdf), [TI I2C pull-up calculation](https://www.ti.com/lit/an/slva689/slva689.pdf).

For a divider feeding an ADC, check the maximum source voltage including tolerance, resistor ratio extremes, the ADC's powered and unpowered input limits, and acquisition settling through the divider's Thevenin resistance. A buffer can improve source drive but introduces its own settling, stability, input/output swing and supply constraints. The output isolation resistor belongs outside the op-amp feedback in the included buffer topology; verify the chosen amplifier's capacitive-load behavior. [TI ADC source-impedance application report](https://www.ti.com/lit/an/spna061/spna061.pdf), [TI OPA320 datasheet](https://www.ti.com/lit/ds/symlink/opa320.pdf).

RC debounce uses actual input thresholds and leakage. A plain logic input cannot be assumed to tolerate a slowly changing RC voltage. Check a Schmitt input or use a suitable buffer, and preserve a defined path that limits switch discharge current. Regulator and decoupling capacitor choices must meet the exact regulator's effective capacitance, ESR and layout requirements before adding load-transient bulk capacitance. [TI debounce note](https://www.ti.com/lit/pdf/scea094), [TI SN74LVC1G17 datasheet](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf), [Diodes AP2112 datasheet](https://www.diodes.com/datasheet/download/AP2112.pdf).

The BQ24074 block connects the system to OUT and the cell to BAT. Available input current is shared with the system, so a programmed charge current is not always delivered. Charge control does not replace cell protection or a chemistry-specific charge limit. The worked thermal estimate uses its stated system and charge currents; input limits, thermal regulation, termination and fault states still require checking. [TI BQ24072/BQ24074 family datasheet](https://www.ti.com/lit/ds/symlink/bq24072.pdf), [TI charger evaluation guide](https://www.ti.com/lit/ug/sluu332/sluu332.pdf).

## Evidence and practical limits

Every block's `sources` records which equations or topology claims the source supports and whether actual document text or a page was read. Values derived for a worked example remain conditional on its stated assumptions. Availability, stock, price, vendor authenticity, board-level electromagnetic compatibility, assembled wiring and thermal performance are not established by these documents.

The searchable support catalogue in `data/discretes.json` adds eight exact parts used in this layer. Generic marketplace names such as AO3400, BSS138 board, 3904 and relay driver do not confirm the exact maker, die, package assignment or support parts. Read markings, obtain a trustworthy part-specific datasheet and confirm the board's actual circuit before transferring these connections.
