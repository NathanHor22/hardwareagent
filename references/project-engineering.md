# Whole-project engineering workflow

Reviewed 2026-10-21. Use with connection-design.md and mechanical-integration.md.
The agent should produce a coherent electrical, mechanical and firmware design package.
Examples below are calculated design dossiers, not assembled or measured hardware.
Numerical assumptions are chosen examples; they do not become universal component rules.

## The working sequence

| Stage | Concrete output | Question that moves the design forward |
|---|---|---|
| Requirements | Functions, loads, environment, interfaces, dimensions, cost, quantity, acceptance tests | What must happen, how often, and what constitutes success? |
| Functional blocks | Power, compute, sensing, actuation, communications, protection, mechanics | What block supplies each required function? |
| Architecture | Chosen topology, rails, energy paths, interfaces and alternative comparison | Why is this arrangement preferable for this project's constraints? |
| Detailed design | Counted BOM, nets, pin allocation, support parts, drawings, calculations | Is every functional and physical connection accounted for? |
| Prototype | Assembly order, instrument plan, expected readings and fault tests | What observation could disprove each important assumption? |
| Iterate | Revision, failure evidence and corrected design | What changed, why, and what must be retested? |
| Production | Released files, assembly/test instructions, purchasing alternatives | Can another person build the same revision and check it? |

Maintain a requirement-to-block-to-part-to-net-to-test trace.
Unknowns belong beside the dependent decision, with the next useful evidence to obtain.
Use normal questions about the project; do not make the user fill a long questionnaire.

## Architecture and part count

A complete BOM has reference designators, exact part/order code or a specification awaiting sourcing, quantity, role, package, rated conditions and evidence.
Count the support network: resistors, capacitors, clamps, level shifters, connectors, contacts, headers, fasteners, spacers, cables, adapters and fixtures.
Separate purchased board assemblies from their already-populated components.
Record supplied kit hardware as included items; do not count them twice in the purchasing total.
Track wire cut lengths, number of conductors, both-end terminations, contact count and spare allowance.
Do not report an unfinished schematic as a complete shopping list.

Choose the simplest topology that meets the requirements.
One low-side MOSFET can switch one grounded-reference DC coil when its gate drive, losses, clamp and failure behavior are adequate.
An integrated driver becomes useful for multiple channels, diagnostics, current regulation, high-side switching, tighter fault response or repeated inductive discharge.
An H-bridge is needed for controlled current reversal; a relay is useful when its actual contact function is needed.
A GPIO expander supplies extra logic; a PWM controller supplies timed outputs; neither substitutes for a motor power stage.
TI describes alternative inductive energy paths and their impact on turn-off behavior. [Inductive-load design](https://www.ti.com/document-viewer/lit/html/SNVAA45)

## Integrating extension boards

Read the extension board's own schematic, not only its main chip's datasheet.
List its regulator, level shifters, pull-ups, pull-downs, series resistors, LEDs, address straps and power links.
Check whether its output can backfeed a host or USB rail and whether two regulators would be connected together.
A VIN label may feed a regulator, while signal pull-ups connect to another rail.
Several board pull-ups combine in parallel; address conflicts and pin mux conflicts are separate problems.
Identify startup states before firmware runs and behavior when only one board is powered.
A PCA9685 board's VCC and V+ have different functions; the Adafruit carrier also includes signal resistors and pulls OE low. [Carrier documentation](https://learn.adafruit.com/16-channel-pwm-servo-driver/pinouts)

## Nets, pin allocation and firmware

Use one source of truth for signal name, device function, GPIO, connector contact, voltage, direction, idle state and firmware symbol.
Reserve debug/programming and boot straps before assigning application I/O.
Record peripheral instance and compatible mux choices for each UART, I2C, SPI, PWM, ADC or interrupt.
Check ADC input limits, timer sharing, interrupt latency and connector access.
Keep physical pin mappings in a verified board profile tied to board model and revision.
An unresolved profile may carry logical nets, but it must not emit guessed header numbers.

The minimum diagram shows energy flow and signal flow separately.
Each actual harness has matching connector IDs and contact numbers on the diagram and cable drawing.
A 3D layout should expose connector insertion paths, screw-tool access and full actuator travel.
Provide test pads for each rail, reference ground, reset/enable and critical control/feedback signals.
For each test, state expected range, instrument, load condition and acceptable response.

## Power and fault planning

For every rail calculate normal, simultaneous startup, stall/hold and transient demand.
Include regulator loss, cable/contact drop, reverse current, inrush, thermal limits and supply current limiting.
Use P=I²R, Vdrop=IR and first-order C >= ΔI·Δt/ΔV as estimates with stated assumptions.
Actual rail droop also contains capacitor ESR/ESL, wiring inductance and regulator dynamics.
A large capacitor does not replace a supply capable of carrying sustained load.
Separate high-current load return paths from sensitive signal references while retaining the required common reference.
Record boot, reset, firmware crash, sensor disconnect, communication loss and supply loss outcomes.
Select whether stopping pulses, cutting power, braking, releasing or holding is appropriate to the mechanism.

## Dossier A: pushbutton-controlled 12 V relay coil

**Purpose:** a desktop demonstration that energizes a small signal relay while a button is held and shows the commanded state on an LED.
Assumptions: USB powers a genuine non-wireless Raspberry Pi Pico H; separate regulated 12 V ±5% supply powers the coil; indoor room-temperature operation; switching at most once per second.
The relay contacts are deliberately unused in this demonstration; adding a switched load requires a new contact/load and connector design.
The allocation below uses the verified original RP2040 Pico main-header profile, shared by Pico H. Relay footprint and MOSFET package-pad mapping still require their exact drawings before construction.
The official Pico documentation identifies its regulated 3.3 V output and USB/system power distinction. [Pico documentation](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html)

### Counted assembly and support BOM

| Ref / item | Qty | Example specification and role |
|---|---:|---|
| U1 | 1 | Raspberry Pi Pico H assembly; MCU, 3.3 V regulation and programming |
| K1 | 1 | Omron G5V-1 DC12 standard relay; 12 V coil |
| Q1 | 1 | AOS AO3400A; low-side N-channel MOSFET |
| D1 | 1 | Diodes Inc. 1N4007; coil flyback diode |
| D2 | 1 | Red indicator LED; sourced part must tolerate 3.3 mA and provide adequate brightness |
| R1 | 1 | 1 kΩ, 1%, at least 0.125 W; gate series resistor |
| R2 | 1 | 100 kΩ, 1%, at least 0.125 W; gate-to-source default-off resistor |
| R3 | 1 | 10 kΩ, 1%, at least 0.125 W; button input pull-up |
| R4 | 1 | 1 kΩ, 1%, at least 0.125 W; D2 current limit |
| C1 | 1 | 10 μF, 25 V electrolytic, selected ESR/ripple rating; local 12 V reservoir |
| C2 | 1 | 100 nF, 50 V ceramic; local high-frequency bypass |
| SW1 | 1 | Normally-open momentary pushbutton; short local input |
| J1 | 1 | Two-contact keyed/polarized input connector, rated above 12.6 V and supply current limit |
| H1/H2 | 2 | Matching 1×20 female sockets for Pico H, subject to exact board footprint |
| PCB1 | 1 | Custom interposer with relay footprint, support network and four mounting holes |
| P1 | 1 | Regulated 12 V supply, current limit set to 50 mA for this prototype |
| P2 / USB cable | 1 / 1 | USB source and compatible data/power cable for Pico |
| Cable A | 1 | 0.5 m two-conductor 24 AWG supply harness; two mating contacts and housing |
| Mounting set | 4 each | M2 screw, nut and 6 mm spacer; screw length chosen from actual stack |
| Printed housing | 2 | Base and lid, cable clamp included in base geometry |
| Cable ties | 2 | Harness retention and strain relief |

Quantities above are fitted items, not order-pack quantities.
Purchased Pico regulators, crystal and bypass parts are already included in U1.
Test points are copper features: TP_12V, TP_3V3, TP_GND, TP_GATE and TP_DRAIN, five total.

### Named nets and allocation

| Net | Every endpoint / function |
|---|---|
| USB_5V | USB source to U1 USB connector only |
| +3V3 | U1 regulated output to R3 input-pull-up top |
| +12V | J1 positive, K1 coil high, D1 cathode, C1 positive, C2 terminal |
| GND | J1 negative, Q1 source, R2 low, C1/C2 return, SW1 return, D2 cathode and U1 reference |
| COIL_LOW | K1 coil low, Q1 drain and D1 anode |
| COIL_CMD | U1 selected digital output through R1 to Q1 gate |
| GATE | R1 output, Q1 gate and R2 high |
| BUTTON_N | R3 low, SW1 other contact and U1 selected digital input |
| LED_CMD | U1 second digital output through R4 to D2 anode |

Allocate three GPIO functions: COIL_CMD output low at boot, BUTTON_N input, LED_CMD output low at boot.

| Signal | Pico GPIO / physical main-header contact | Electrical behavior |
|---|---|---|
| COIL_CMD | GP14 / 19 | Output low initially; R1 then Q1 gate |
| BUTTON_N | GP15 / 20 | Input with external R3 pull-up; pressed reads low |
| LED_CMD | GP16 / 21 | Output low initially; R4 then D2 |
| +3V3 | 3V3(OUT) / 36 | Supplies R3; do not connect the 12 V source |
| GND | GND / 38 | Common signal reference; route coil current directly to supply return |

These are main-header positions, not RP2040 package pads. Official Figure 30 gives the header mapping; Pico H adds headers to the same layout. [Pico pinout, PDF page 30](https://datasheets.raspberrypi.com/rp2040/hardware-design-with-rp2040.pdf), [Pico/Pico H identity](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html#non-wireless-raspberry-pi-pico-boards)

Firmware samples/debounces the button for an assumed 20 ms stable period; reset and watchdog return the output off.
D2 indicates the command, not proof that contacts moved or the coil current is correct.
On unplugging the 12 V supply, the MCU may remain alive on USB; no coil voltage may enter a GPIO.

### Calculation and verification

Omron specifies 12.5 mA nominal coil current and 960 Ω nominal resistance with ±10% tolerance at 23°C. [Relay datasheet](https://omronfs.omron.com/en_US/ecb/products/pdf/en-g5v_1.pdf)
At the chosen supply high limit and lowest stated room-temperature resistance: I=12.6/(960×0.9)=14.58 mA.
This bound must be revisited for cold operation and the actual supply tolerance.
AO3400A specifies RDS(on) up to 48 mΩ at VGS=2.5 V under its stated conditions; that gives approximately 10.2 μW conduction loss at 14.58 mA. [MOSFET datasheet](https://www.aosmd.com/res/data_sheets/AO3400A.pdf)
Verify MCU output and gate voltage; use the MOSFET's driven RDS(on), not threshold voltage, as the selection criterion.
R1 limits initial idealized gate current to 3.3 mA; R2 loads a high gate by approximately 33 μA.
For R4, even a shorted LED limits current to 3.3 mA and dissipates at most 10.9 mW at 3.3 V.
D1 is reverse-biased when the coil is on and carries coil current immediately after turn-off; assess its pulse and temperature conditions. [Diode datasheet](https://www.diodes.com/datasheet/download/1N4007.pdf)
For an assumed 14.6 mA supply step lasting 100 μs with 0.2 V permitted droop, C>=7.3 μF; C1=10 μF is an initial nominal choice to test, not an inductive-clamp calculation.
The unknown coil inductance prevents a claimed release-time prediction; a simple flyback diode slows decay, so measure release behavior if timing matters.
Bring-up: verify footprint/polarity, measure coil resistance, test GPIO defaults without K1 powered, inspect gate and drain waveforms, then cycle K1 and verify temperature and reset-off behavior.
Use a low-current continuity test to observe relay contact movement; this demonstration does not qualify a switched payload.

## Dossier B: four lightweight servo indicators

**Purpose:** four independently positioned pointer arms driven through one I2C controller.
Assumptions: Pico H on USB; Adafruit product 815 carrier matching the reviewed revision; four FEETECH FS90 units corresponding to the FS90-C document; separate regulated 5.0 V ±2% / 5 A supply.
Each arm carries at most 50 g with its mass center 20 mm from the axis; movement is slow, with no impacts or external support load.
Start with a restricted 1100–1900 μs command interval and calibrate it within each mechanism's measured travel; do not assume a universal servo pulse range.
Pololu says this FS90 accepts 3.3 V control signals; its published measured-current figure differs from the linked manufacturer's data. Preserve that discrepancy. [Servo product](https://www.pololu.com/product/2818), [FEETECH document](https://www.pololu.com/file/0J1435/FS90-specs.pdf)

### Counted BOM and carrier contents

| Ref / item | Qty | Example specification and role |
|---|---:|---|
| U1 | 1 | Pico H assembly, powered over USB |
| U2 | 1 | Adafruit PCA9685 servo carrier, product 815, exact revision recorded |
| M1–M4 | 4 | FEETECH FS90 servos with supplied leads; verified matching revision |
| Arms | 4 | Included compatible horns; retained with four included horn screws after checking package contents |
| R1 | 1 | 10 kΩ pull-up from OE to 3.3 V after removing the carrier OE pull-down |
| R2/R3 | 2 | 10 kΩ start/stop input pull-ups |
| R4 | 1 | 1 kΩ status-LED resistor |
| D1 | 1 | Indicator LED qualified for at most 3.3 mA |
| C1 | 1 | 2200 μF, at least 10 V, selected ESR/ripple; local servo-rail reservoir |
| C2 | 1 | 100 nF ceramic at least 10 V across local servo rail |
| SW1/SW2 | 2 | Normally-open start and stop buttons |
| SW3 | 1 | Maintained servo-power disconnect rated to break this DC load |
| J1 plus mate | 1 pair | Keyed two-contact supply connector rated for 5 A continuous in actual wire/temperature conditions |
| U1 sockets | 2 | 1×20 female sockets, counted once |
| U2 control socket | 1 | 1×6 matching carrier control header; includes OE |
| Carrier headers | 4 blocks | Included 3×4 servo header blocks, fit once; only channels 0–3 used |
| PCB1 | 1 | Interposer with star return, button/LED parts, mounting and exposed test pads |
| P1 / USB source / cable | 1 each | Separate 5 V 5 A servo source, USB source and MCU USB cable |
| Supply harness | 1 | 0.5 m paired 18 AWG conductors with two contacts and one mating housing |
| Control harness | 1 | Five identified conductors: logic, ground, SDA, SCL and OE; leave the control header's V+ position unwired |
| Mechanical kit | 1 set | Two enclosure parts, four servo brackets, four pointer arms; material/process recorded |
| Servo fasteners | 8 / 8 / 16 | Two bolts and nuts per servo, two washers per bolt; size/length resolved from verified lug drawing |
| Board mounting | 4 each | Screws, nuts and spacers; lengths resolved from stack |
| Harness clamps / ties | 2 / 4 | Separate power-cable restraint and servo-lead retention |

Carrier-included circuit parts are not additional purchases: PCA9685, logic bypass, address network, two 10 kΩ I2C pull-ups and sixteen 220 Ω PWM series resistances.
The reviewed rev-C source shows a 10 kΩ OE pull-down at R7.
For the chosen reset-disabled architecture, remove that verified pull-down and fit external R1 to 3.3 V; annotate the board modification and retest it.
Adding an equal pull-up without removal creates a midpoint, not a valid default high. [Carrier source schematic](https://raw.githubusercontent.com/adafruit/Adafruit-16-Channel-PWM-Servo-Driver-PCB/master/Adafruit%20PCA9685%20rev%20C.sch)
Do not copy this modification to a visually similar board with another resistor designation.

### Named nets, allocation and behavior

| Net | Every endpoint / function |
|---|---|
| LOGIC_3V3 | U1 3.3 V output, U2 VCC, R1/R2/R3 pull-up tops |
| SERVO_5V | P1 positive through SW3 and J1 to U2 servo V+ and C1/C2 |
| GND | Servo supply return, carrier ground, capacitor returns and MCU reference at the designated return junction |
| SDA / SCL | U1 chosen I2C instance to matching U2 signals |
| SERVO_OE | U1 digital output, U2 OE and R1 low; high disables output pulses |
| START_N / STOP_N | Corresponding U1 input, pull-up low and button to ground |
| PWM_0–PWM_3 | U2 channels 0–3 signal contacts to M1–M4 signal wires |
| Four servo power/returns | U2 corresponding V+/GND contacts to each servo; verify orientation |
| LED_CMD | U1 output through R4 and D1 to GND |

Allocate one I2C instance, OE output, two button inputs and LED output; reserve USB/debug access.

| Signal | Pico GPIO / physical main-header contact | Electrical behavior |
|---|---|---|
| SDA | GP4 / 6, I2C0 SDA | U2 SDA; carrier pull-up goes to 3.3 V |
| SCL | GP5 / 7, I2C0 SCL | U2 SCL; begin at 100 kHz |
| SERVO_OE | GP14 / 19 | High disables pulses; modified carrier plus R1 defaults high |
| START_N | GP15 / 20 | Input; external pull-up and button to ground |
| STOP_N | GP16 / 21 | Input; external pull-up and button to ground |
| LED_CMD | GP17 / 22 | Output through R4 and D1 |
| LOGIC_3V3 | 3V3(OUT) / 36 | U2 VCC and input/OE pull-ups |
| GND | GND / 38 | Carrier/MCU reference; servo return takes a separate high-current route |

Header mapping follows the same original Pico profile used above. The official SDK also assigns I2C0 SDA/SCL to GP4/GP5 by default. [Pico SDK board definition](https://github.com/raspberrypi/pico-sdk/blob/master/src/boards/include/boards/pico.h)

Hold SERVO_OE high while initializing all four outputs to measured neutral positions and checking communication; drive it low only when ready to enable pulses.
Use a local stop to disable pulses and SW3 to disconnect servo power; loss of pulses does not guarantee a particular servo's release or holding behavior.
A firmware crash can leave PCA9685 generating its last pulses; a timeout strategy needs host health supervision if that failure is consequential.
No watchdog-driven hardware power cutoff is claimed in this example.

### Electrical and mechanical budget

The linked manufacturer document gives 0.8 A stall current per servo at 6 V: four give 3.2 A before tolerance and other loads. Use this higher-voltage figure as an initial conservative budget for the chosen 5 V rail; verify the actual batch. The supply tolerance gives 4.9–5.1 V, within the documented 4.8–6 V interval.
A chosen 5 A supply provides 1.8 A nominal headroom; verify voltage tolerance and actual simultaneous demand rather than assuming headroom proves adequacy.
Separately reserve an initial 25 mA allocation for external 3.3 V logic, then total the carrier IC/indicator, pull-ups, buttons and signal loads against the verified Pico regulator budget; the allocation is not a verified maximum.
For an assumed 1 A unmatched transient lasting 0.5 ms and 0.25 V allowed capacitive droop, C>=2000 μF; choose 2200 μF nominal and check its minimum capacitance and ESR against measurement.
It cannot carry a 3.2 A stall indefinitely.
With 100 pF estimated I2C capacitance and existing 10 kΩ pull-ups, estimated rise time is 0.8473×R×C=847 ns; begin at 100 kHz and run the pull-up checker with sourced limits.
For each arm, static gravity torque is 0.05×9.81×0.02=0.00981 N·m; doubling for an assumed acceleration/friction allowance gives 0.0196 N·m.
The stated 1.5 kgf·cm stall torque is approximately 0.147 N·m, but it is not a continuous-duty torque rating.
Test actual holding temperature, travel, brackets, horn retention and startup current; reduce load or select a documented actuator if the margin is not demonstrated.
Prototype one servo first, then four together; inspect rail droop and connector temperature, exercise stops, reset the MCU and disconnect I2C.
Release requires verified board profiles, connector current rating, actual fastener dimensions, measured pulse/travel limits and a completed power/temperature test.

## Handoff and production

Deliver the released schematic/netlist, pin map, counted electrical/mechanical BOM, harness drawings, enclosure drawing and firmware revision together.
Include purchased-board modifications and quantities of supplied versus additional hardware.
For a replacement board, redo the power-path, pull-up, pinout and mounting comparison.
Define the production test fixture, accessible pads, test limits, expected current and revision/serial tracking.
Use a short project-specific failure review: cause, effect, detection, mitigation, verification and unresolved owner.
A manufacturing handoff is complete when someone can assemble and test the specified revision without guessing omitted parts or connections.

