# L001 · NPN transistor as a switch · Level 1

Part: **PN2222A** · sheet: [onsemi-pn2222a.json](../../../data/sheets/components/bjt/onsemi-pn2222a.json)

## 1 · What it does

![Valve metaphor](figures/01-valve-metaphor.svg)

| Valve | Transistor | Where the metaphor breaks |
|---|---|---|
| Small control pipe | **B** base | Base current also flows out through E |
| Inlet from the tank | **C** collector | Only "opens" once B–E has about 0.6 V or more across it |
| Drain | **E** emitter → ground | A valve can half-open freely; a switch should be fully **saturated** |
| 10 mA opens 100 mA | Current gain (hFE) | hFE varies by 3× between parts (100–300 at 150 mA), so never design on it |

## 2 · The part

![PN2222A part card](figures/02-part-card-pn2222a.svg)

## 3 · Why it's wired like this

![Low-side switch](figures/03-why-wired-like-this.svg)

| Piece | Why |
|---|---|
| **200 Ω** on B | B–E is a diode. Without the resistor, the GPIO drives a diode directly. |
| E → ground (low side) | The 3.3 V GPIO can switch a 5 V load because E sits at 0 V |
| Diode across the motor | A motor is a coil: when switched off it kicks back a spike that can exceed 40 V |
| Shared ground | Base current needs a return path to the GPIO's ground |

## Numbers (from the `design_bjt_switch` tool; no hand math)

```
design_bjt_switch(sheet_id="onsemi-pn2222a", drive_v_min=3.3, drive_v_max=3.3,
                  load_v=5, load_current_ma=100, inductive_load=True, flyback_diode=True)
```

| Value | Result | Label |
|---|---|---|
| Base current needed (I_C / 10, the datasheet's saturation ratio) | 10.0 mA | CALCULATED |
| Max base resistor ((3.3 − 1.2) V / 10 mA) | 210 Ω → **200 Ω** E24 ±5 % | CALCULATED |
| Actual base current (worst case incl. tolerance) | 10.0–14.2 mA | ESTIMATED |
| Transistor heat | ≤ 47 mW of 625 mW, Tj ≤ 34 °C at 25 °C ambient | ESTIMATED |
| Rule checks | VCE 12 % of VCEO · IC within limits · saturated · flyback present | pass |
| GPIO 3.3 V and its current limit | needs the board's sheet | ESTIMATED |

<details><summary>Read more</summary>

- **Saturation (fully on):** the datasheet specifies V_CE(sat) ≤ 0.3 V at I_C = 150 mA with I_B = 15 mA, a ratio of 10:1 (p.3). Design with I_B = I_C / 10 so the switch is fully on, regardless of the part's actual hFE.
- **Conservative assumption:** V_BE(sat) and V_CE(sat) are taken at 150 mA and applied at 100 mA. The real values at 100 mA are lower, so this is a safe-side estimate.
- **Motors:** size for **stall current**, not running current. A stalled motor draws far more. If the stall current exceeds about 500 mA, use a logic-level MOSFET or a motor driver.
- **Colour:** transistors have no colour code. Identify them by the printed top mark (`PN2222A`) and check the pin order in that part's own datasheet, because other "2222" parts differ.
- Source: PN2222A datasheet, Fairchild/onsemi Rev 1.1.0 (July 2014): pages 1–4.

</details>

## Checkpoint
*Predict:* swap the 200 Ω for 2 kΩ. Does the motor still get a full 5 V?
→ Answer in [sessions/2026-12-09.md](sessions/2026-12-09.md) after you try it.
