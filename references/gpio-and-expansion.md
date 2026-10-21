# GPIO allocation and expansion engineering
Reviewed 21 October 2026. Use data/board-profiles.json for sourced physical maps. A pin assignment is one part of a build plan: power, support circuitry, firmware, connectors and mechanical installation still need design.

## Exact board identity comes first
The profiles cover original Raspberry Pi Pico/R3 with RP2040, the official ESP32-C3-DevKitM-1 with ESP32-C3-MINI-1 and the official ESP32-S3-DevKitC-1 **v1.1 with ESP32-S3-WROOM-1-N8R8**. Confirm the PCB revision and complete module marking before selecting one.

Pico maps all 26 exposed user GPIOs to the 40-pin header. GP23/24/25/29 and ADC_VREF are not offered as user header GPIO. The readable original Pico symbol in **Figure 30, PDF page 30** of [Hardware design with RP2040](https://datasheets.raspberrypi.com/rp2040/hardware-design-with-rp2040.pdf) independently confirms every physical mapping. The [official Pico R3 diagram](https://datasheets.raspberrypi.com/pico/Pico-R3-A4-Pinout.pdf) is a visual cross-check. The large Pico datasheet exceeded the web reader's size limit; its full contents were not read for this task.

The internal Pico functions and the example UART/I2C/SPI defaults also match the official SDK [boards/pico.h](https://github.com/raspberrypi/pico-sdk/blob/master/src/boards/include/boards/pico.h).

The C3 profile follows the official **Header Block J1/J3** tables and V1 schematic. GPIO2/8/9 are straps, GPIO8 drives the RGB LED, GPIO20/21 belong to UART0's USB bridge, GPIO18/19 provide native USB Serial/JTAG, and GPIO4–7 have external JTAG roles. The board's Micro-USB connection is through a UART bridge. [Board guide and schematic links](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c3/esp32-c3-devkitm-1/user_guide.html), [GPIO restrictions](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-reference/peripherals/gpio.html).

The S3 profile follows **v1.1 Header Block J1/J3, Ordering Information N8R8 row, Octal-memory note and Hardware Revision Details**. GPIO35/36/37 are physically on the header but unavailable on N8R8 because of PSRAM; they have empty capabilities. v1.1's RGB LED uses GPIO38, while initial boards use GPIO48. GPIO0/3/45/46 are straps; USB uses GPIO19/20, console uses GPIO43/44, and external JTAG uses GPIO39–42. [Exact board guide](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html), [S3 GPIO restrictions](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/peripherals/gpio.html).

GPIO46 direction was explicitly audited: **S3 chip datasheet v2.2 Table 2-4, printed page 22** lists chip pad 52 as GPIO46 I/O/T, with O defined as output. **WROOM-1 module datasheet v1.8 Table 3-1, printed page 11** lists IO46 at module pad 16 as I/O/T. The exact board guide places it at J1.14 with the same direction. Current Espressif SDK source defines its valid-output mask equal to its valid-GPIO mask and states that no GPIO is input-only. The profile therefore retains output/PWM routing capability while excluding GPIO46 by default because it is a boot strap. [Chip datasheet](https://documentation.espressif.com/esp32-s3_datasheet_en.pdf), [module datasheet](https://documentation.espressif.com/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf), [official SDK capability definitions](https://github.com/espressif/esp-idf/blob/master/components/soc/esp32s3/include/soc/soc_caps.h).

## Allocation procedure
1. List signals, direction, logic voltage, analog range, update/sample rate, startup state and whether the device can share a bus. Record interrupts, reset, enable, chip-select and fault signals alongside its main interface.
2. Reserve memory, boot, debug, console, USB and board-wired functions. Never allocate pins with empty capabilities. A pad physically present on a header can still be wired to memory internally.
3. Allocate scarce fixed functions first: suitable ADC channels, fixed-bus pins, hardware capture, timing-sensitive PWM and high-rate interfaces. Then choose shared buses and finally ordinary input/output.
4. Allocate the actual peripheral instance as well as the pins. Moving one UART through a GPIO matrix does not create another UART. A shared I2C bus requires distinct addresses or deliberate bus switching; SPI devices normally share clock/data but need independent chip-select.
5. Check timer/slice sharing and driver availability, then generate the wiring table and firmware pin configuration from the same assignment.
6. Add support parts, count installed and required items, define power-up states and test the subsystem before adding the next one.

Default resources to preserve are native_usb, console_uart and jtag. Strap pins are excluded by default. Releasing a resource is a project decision that must include the new boot/programming/debug procedure. GPIO-matrix routing is not universal electrical interchangeability or a guarantee of the maximum peripheral clock.

### Example verified Pico routes
These are signal choices, not complete circuits.

| Function | GPIO | Physical header |
|---|---|---|
| I2C0 SDA / SCL | GP4 / GP5 | 6 / 7 |
| UART0 TX / RX | GP0 / GP1 | 1 / 2 |
| SPI0 SCK / MOSI / MISO | GP18 / GP19 / GP16 | 24 / 25 / 21 |
| ADC input channels 0 / 1 / 2 | GP26 / GP27 / GP28 | 31 / 32 / 34 |

These fixed pinmux routes follow [RP2040 datasheet Table 2, pages 12–13](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf). A GPIO selects one function at a time. SPI chip-select can be an ordinary software-controlled output if the selected driver supports it. PIO can implement additional protocols, but consumes state machines, memory, DMA/CPU time and software effort.

### ADC and PWM are resources
- C3 GPIO5 is physically ADC2_CH0, but generic adc capability is deliberately omitted: Espressif says C3 ADC2 oneshot is disabled by default because results are unstable. Use GPIO0–4/ADC1 when allocating an ordinary analog input. [C3 ADC Hardware Limitations](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32c3/api-reference/peripherals/adc_oneshot.html).
- S3 ADC2 shares hardware with Wi-Fi; its driver includes arbitration. Those pins use adc2_conditional rather than the allocator's ordinary adc capability. A project can deliberately enable them after validating mode, driver, timing and Wi-Fi behavior. [S3 ADC Hardware Limitations](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32s3/api-reference/peripherals/adc_oneshot.html).
- Pico PWM A/B outputs share their slice counter/divider/wrap. Pins separated by 16 may be the same slice AND channel, which also ties their duty control. The JSON records pwm_slice/pwm_channel; do not count each exposed pad as an independent frequency/duty generator. [Official PWM SDK API](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html#hardware_pwm).
- ADC capability does not establish a calibrated full-scale range, source impedance, bandwidth or overvoltage protection. PWM is a digital waveform; an analog output may need filtering/buffering or a true DAC.

## Choosing expansion hardware
Choose the expansion mechanism by the missing resource, not just a desired pin count.

| Part or mechanism | Adds | Constraints that change the design |
|---|---|---|
| MCP23017 | I2C-controlled digital outputs and interrupt-capable inputs | Current DS20001952E explicitly makes GPA7/GPB7 output-only: use at most 14 input positions under this conservative current specification. No ADC or hardware PWM. Interrupt-on-change/capture still requires I2C service and has finite latency. |
| PCF8574 / PCF8574A | Eight quasi-bidirectional I/O positions with interrupt | Write a 1 to release a pin for input. High drive is weak compared with low sinking; this is not an ordinary push-pull port. Standard-mode bus; unsuitable for fast edge capture or precise PWM generation. |
| 74HC595 | Eight latched output bits, chainable | Output-only expansion, with shift and storage clocks plus output-enable/reset planning. Cascading costs update time; supplies/VIH/drive limits matter. It supplies neither inputs, ADC, interrupts nor autonomous PWM. |
| 74HCT595 | Eight latched output bits with TTL input thresholds | Operates at 4.5–5.5 V with VIH minimum 2 V and VIL maximum 0.8 V. Check the controller's guaranteed output levels. Its output bank remains in the higher supply domain; it is not a bidirectional level shifter. |
| PCA9685 | Sixteen autonomous 12-bit PWM outputs | One common PWM frequency across channels, with individual duty/phase. Useful for LED timing or compatible servo pulse control. It is not a motor power stage, input expander or ADC. |
| ADS1115 | Four single-ended or two differential analog input selections | One multiplexed ADC, up to 860 conversions/s aggregate, not four simultaneous high-speed channels. Input range and supply rails still constrain inputs. ALERT/RDY is comparator/conversion signaling, not general input capture. |
| MCP3008 | Eight multiplexed single-ended analog selections through SPI | 10-bit ADC; up to 200 ksps aggregate at 5 V and 75 ksps at 2.7 V. Needs a defined reference, acquisition-time/source-impedance review and suitable analog layout. It does not sample all eight channels simultaneously. |
| TCA9548A | Eight selectable I2C branches | Helps isolate duplicate I2C addresses or bus capacitance. It creates neither GPIO nor independent parallel I2C controllers. Keep same-address branches isolated; select and settle before transfer. Pull-ups and voltage translation need calculation. |
| USB hub | More USB downstream ports for a USB host | Requires a host controller, matching USB speed/class drivers, bandwidth and a protected downstream VBUS power budget. A hub does not convert an MCU USB device-only port into a host. |
| USB–UART bridge | A PC/USB host connection to a UART | Creates a USB device/serial interface, not USB host ports and not a replacement for arbitrary real-time MCU GPIO. UART framing, buffering and host latency still apply. |

Primary references: [current MCP23017/MCP23S17 datasheet DS20001952E](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf), [NXP PCF8574](https://www.nxp.com/docs/en/data-sheet/PCF8574_PCF8574A.pdf), [TI SN74HC595](https://www.ti.com/lit/ds/symlink/sn74hc595.pdf), [NXP PCA9685](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf), [TI ADS1115](https://www.ti.com/lit/ds/symlink/ads1115.pdf), [TI TCA9548A](https://www.ti.com/lit/ds/symlink/tca9548a.pdf), [TI TUSB2046B hub example](https://www.ti.com/lit/ds/symlink/tusb2046b.pdf), [Silicon Labs CP2102N bridge example](https://www.silabs.com/documents/public/data-sheets/cp2102n-datasheet.pdf). These documents were opened and the relevant descriptions/tables read.

Additional primary references for the exact support-part catalogue: [TI SN74HCT595](https://www.ti.com/lit/ds/symlink/sn74hct595.pdf), [Microchip MCP3004/MCP3008](https://ww1.microchip.com/downloads/en/DeviceDoc/21295d.pdf). data/expansion-parts.json contains exact package variants for MCP23017, HC595, HCT595 and MCP3008; other common expanders are already catalogued in sensors-modules.json. These are IC records, so a ready-made breakout board still needs its own supply, wiring and mechanical review.

### Interrupts and timing
An expander interrupt is an alert to read a register over the bus. It does not provide unlimited event history or the timestamp fidelity of a native capture peripheral. For encoders, pulse counting, ultrasonic timing or high-rate acquisition, allocate native hardware/PIO or a dedicated counter first. Check interrupt polarity, open-drain configuration, pull-up voltage, acknowledgement and the worst-case service time. Clock stretching, bus contention and task scheduling affect I2C expansion latency.

A PCA9685 can continue generating PWM after a register update without a software toggle loop. A 74HC595 simply holds the written state; repeated shifting to synthesize PWM consumes bus/CPU time and has different jitter/failure behavior. A second MCU can provide more time-critical local control, but needs a protocol, synchronization, watchdog, versioned firmware and defined fail-safe states.

### Support circuits, quantities and electrical integration
Count support parts from the implemented topology:
- Each bare IC needs its specified local decoupling network. A module may already contain it; verify the module schematic before duplicating or deleting parts.
- An I2C electrical segment needs a suitable effective pull-up on SDA and SCL. Breakout boards often add their own; resistors in parallel change sink current. Calculate each selected segment rather than blindly installing a pair per peripheral.
- Count reset/enable/address straps and interrupt pull-ups from the actual configuration. Document the power-on state of every output that controls an actuator.
- A logic signal must meet the receiving VIH/VIL across supply and temperature; a 3.3 V source is not automatically compatible with a 5 V HC-family input. Level shifters must suit direction, speed, open-drain/push-pull behavior and power-off conditions.
- GPIO drive-strength settings and absolute maximum current are not permission to power a load. Check guaranteed VOH/VOL under load, summed package/bank current and heat. Use resistors for LEDs and suitable transistor/driver stages for relays, solenoids, motors or high-current LEDs.
- Specify the supply peak/stall current, transient handling, connector contact rating and ground return. Keep actuator currents out of sensitive analog return paths. Protect inductive loads using the driver manufacturer's specified recirculation/clamp arrangement.
- A servo carrier's logic VCC, servo V+ and controller USB power can be separate nets. Confirm the actual carrier schematic and backfeed paths before joining supplies.

The expander, shift-register, PWM and bus-switch references above provide their respective electrical and application guidance. Every final BOM value still needs a traceable device-specific reference or calculation.

## Allocator contract and limits
Capabilities used for default matching: digital_input, digital_output, pwm, adc and interrupt. Additional descriptive capabilities are pio, touch and adc2_conditional; they must not silently satisfy a generic adc request. Espressif bus_functions use uart_tx/rx/cts/rts, i2c_sda/scl and spi_sck/mosi/miso/cs. RP2040 uses numbered fixed functions such as i2c0_sda and uart1_rx.

peripheral_limits is a total count of usable hardware controllers; it is not the free count after reservation. peripheral_instances lists their actual names. With console_uart preserved, reserved_peripherals consumes UART0 on both Espressif boards. Memory-only SPI controllers are already excluded. PWM channel/slice counts require additional resource checks; passing pin allocation does not prove timer compatibility.

Every profile source_urls list is accompanied by source-note strings identifying the exact header table, figure or section. Preserve these annotations in a generated connection plan. A profile does not verify a user's board identity, continuity, breadboard rail splits, cable orientation, solder joints or fitted component revision.
