# Verify connections

Start from the exact part suffix, package, board revision, connector orientation and populated support circuit. Retrieve the full component record and the maker’s pin diagram. A similar name, enclosure or model port cannot identify a physical pin. Distinguish IC, module and carrier board. Record the verified netlist in the project and use it for the guide’s named `connect` endpoints.

| Check | What to record |
|---|---|
| Supplies | Recommended range for each rail, supply versus logic voltage, idle and peak current, return path, startup and backfeed. Reserve absolute maximum ratings for stress limits. |
| Digital interface | Pin functions, input thresholds, output levels, direction, logic tolerance, common reference, pull-ups, bus addresses and shared lines. |
| Physical mapping | Source signal and physical pin, destination signal and physical pin, connector view, key or pin-one landmark, every intervening support-part terminal. |
| Boot and firmware | Reset defaults, strapping, programming, console, USB/debug, flash/PSRAM, pinmux and settings for the actual firmware. |

Use `list_board_profiles`, `get_board_profile`, then `plan_gpio` on the exact board. Keep I²C/UART/SPI signals in their `bus_group`. Check the actual peripheral instance, ADC channel, PWM slice/channel/frequency, onboard devices and reset states. Reserve pins already used. If resources run short, compare an expander, ADC, PWM controller or shift register with a different MCU or interface. Account for latency, interrupt capability, analog support, timing and power. Extra I/O supplies logic signals, not actuator current.

Use `find_connection_patterns` for logical templates. Apply `check_logic_connection` with documented worst-case levels and common-ground evidence, `check_i2c_pullups` with sink current, rise time and bus capacitance, and `calculate_design` with sourced inputs as needed. These static checks cover only their inputs. Caller-supplied evidence is not independently verified by a calculator. Trace each consequential value and physical pin to its applicable source.

For each net, retain both endpoints, domain, support parts, defaults and evidence. Follow it with a bring-up order, measurement conditions, expected readings and remaining unknowns. Use the same net names and pin assignments for firmware, WebGL wiring and bench inspection. A logical template, static check, ERC or DRC alone cannot establish physical operation. Use the relevant measurements and tests. Leave an unresolved pin visibly open and continue independent work. See `connection-design` for interface details and `design-dossier` for the surrounding project record.
