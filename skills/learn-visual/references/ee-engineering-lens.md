# E&E engineering lens

Apply this whenever the topic is electrical or electronic: components, circuits, power, signals, interfaces, PCBs, measurement. The goal is that the learner thinks the way a practising engineer does, not just that they know definitions.

## The engineer's questions (answer them, with figures)

1. **What are the numbers?** Every explanation carries real quantities with units: supply voltage, current, power, time constant, frequency, impedance. Use a concrete example circuit with stated values.
2. **What's the physical model?** Give the governing equation(s) and plot them. Example: `i = C·dv/dt`, `τ = R·C`, `P = I²·R`, `f_c = 1/(2πRC)`.
3. **Typical vs worst case.** Show how the result moves with tolerance, temperature and supply range. Use a small-multiples plot or a shaded band between min and max. Explain why designers use the worst case.
4. **Limits and margin.** Show the operating point against the limit, for example power dissipation vs rating, or V_DS vs breakdown. Stress the difference between **absolute maximum ratings** and **recommended operating conditions**.
5. **What would you measure?** Show the **oscilloscope or meter view**: where to probe, which ground, what the trace should look like, and what a fault looks like.
6. **How does it fail?** Show the failure: an overheated resistor, ringing, a brown-out, a floating input, a ground bounce. Give the mechanism and the symptom.
7. **What are the alternatives?** When relevant, compare 2–3 approaches (linear vs switching regulator, BJT vs MOSFET switch, pull-up values) in one side-by-side figure with the trade-offs.

## Standard figure set for a circuit lesson

1. **Schematic** with labelled parts and values, and the current path highlighted.
2. **Waveform or behaviour plot** computed from the equation or a SPICE run, with the key point called out.
3. **Limits plot** showing the operating point vs the rating, with margin shaded.
4. **Measurement view**: probe placement on the schematic, plus the expected scope trace.
5. Optional: an **interactive explainer** for the parameter the learner is most likely to change.

## Engineering habits to teach explicitly (and correct when you see them)

- Using "typical" datasheet values as guarantees.
- Treating absolute maximum ratings as operating limits.
- Numbers without units, or unit slips (mA vs A, µF vs nF).
- Choosing a value "because it's common" (10 kΩ, 100 nF) without deriving it.
- Ignoring the return path and ground (current flows in loops).
- Forgetting startup, shutdown, inrush and fault conditions.
- Assuming a breadboard or photo proves a connection works; only a measurement does.

## Confidence labels (every number carries one)

| Label | Meaning |
|---|---|
| VERIFIED | Sourced inputs, calculation run in code, SPICE agrees, rule checks pass |
| CALCULATED | Sourced inputs, calculation run in code |
| ESTIMATED | At least one assumed input (state which) |
| UNKNOWN | Required data missing; ask for it |
| MEASURED | Confirmed on the bench |

## Power-on order (teach it for every circuit you build)

1. With no power connected: check rail-to-ground resistance against the expected range.
2. Set the bench supply's voltage, then a current limit of about 1.2–1.5 × the expected idle current.
3. Bring up the rails in power-tree order, following any datasheet sequencing. Measure each rail before enabling the next.
4. Connect or enable signal sources only after their receivers are powered (avoid backfeed through protection diodes).
5. Bring up loads (motors, heaters) last, on their own supply.
6. Power off in reverse order.

Show this as a power-tree figure with the live and not-yet-live parts marked at each step.

## Verification sources for E&E claims

Manufacturer datasheets and errata, manufacturer application notes and reference designs, standards (for example IEC and IPC), and well-known textbooks. Cite the document and revision. Distributor and marketplace pages are only evidence of what's listed for sale, not of electrical behaviour.
