# Model detail review

Reviewed the real three.js r160 viewer at 728 × 560 in light and dark Chrome with SwiftShader. The baseline is `f0ec039`. The captures cover 47 catalogue entries, 37 family defaults, guide overrides and every legacy shape in `smart-glasses-xiao`, `smart-glasses-xiao-screwless`, `mini-fpv-3in`, `smart-glasses-hud` and `concept-minimal`. The concept reuses the glasses, OLED, lens and splitter below.

## Ranked by difficulty of recognition at baseline

Counts are mesh triangles per instance, including repeated contacts and decal planes. A single number means unchanged. Within a row, counts follow the listed models. LOD 3 requires a particular manufacturer's drawing or design file. A more realistic finish alone earns no promotion.

| Rank | Models and family defaults | LOD before → after | Triangles before → after | What a builder sees |
|---|---|---|---|---|
| 1 | Screw guide override of `retention-cord` | 2 | 0 | Invisible. The two ends retrace the same segment and cancel the sweep tangent. A trial mesh exposed a step 34 conflict with the rail, arm and screen holder. The eyelet and routing need a separate retention review. No change to the route or collision checks. Fixed on 2026-12-15: the rail's cord hole moved to the end the link leaves free, and the cord now has a routed loop that passes the checks. |
| 2 | HUD breadboard, glasses, lens-l/r, temple-l/r, bracket, ties, combiner and combiner-m | 0 | 12 each | Boxes omit the hole grid, joints, temple curves and optical faces. No hardware ports. |
| 3 | FPV xt30, strap, top, otg | 0 | 12 each | Missing polarized contacts, buckle, machined edges, cutouts and plug. |
| 4 | FPV arm-a and `frame` | 2 | 2708 → 3452 | Broken caps bridged open air. Full motor pads now surround all 16 bores. The four stack holes, seats, thickness and pitches stay put. Weave and cut edges are illustrative. Seats 1–4 coincide with guide motors M2, M4, M3, M1 respectively. |
| 5 | FPV motor-M1…4 and prop-M1…4 | 1 | 432, 152 | Plain cans and flat blades lack bell vents, winding, leads, hub bore and blade twist. The guide uses legacy shapes in place of the family models. |
| 6 | FPV fc, vtx, camera, phone, battery | 1 | 153, 12, 268, 24, 12 | No useful pad names, components, lens thread, USB opening, battery seams, leads or connector. |
| 7 | FPV four so-* standoffs, cap, ant, otg-ant, ant-tip | 1 | 128 each, tip 720 | Plain shafts and ball lack bores, polarity stripe and coax ends. No named mating ports on the legacy FPV pieces. |
| 8 | HUD esp32, oled, esp32-p, oled-m, powerbank, usb, lens and lens-m, eye and eye-m | 1 | 60, 60, 12, 12, 12, 128, 128 each, 720 each | Unlabelled boards, slab pack, bare lead and flat discs lack headers, socket shells and curved glass. The eye is an annotation. |
| 9 | `jumper_wire` / Schmartboard 920-0112-50, `usb_cable`, Tensility 10-03675 | 2 | 3674, 8154, 8542 | Four leads used to disappear after wiring. They now follow visible endpoints in both glasses guides. At a shared exit, the viewer spreads them by one insulated diameter per lead. This illustrates routing only. Kit models show socket liners or plug shells. Finished jumper housing dimensions are unknown. No strand or crimp detail. |
| 10 | `washer`, Würth 960020010, Accu HPW-M3-A2-BL | 2, 2 → 3, 2 → 3 | 288 each | Both stock parts looked like bare steel. Separate black polyamide and black A2 finishes now distinguish the drawing-sized sleeve and thin washer. Bore ports unchanged. |
| 11 | `pin_header`, Würth 61300711121 | 2, 2 → 3 | 7200, 6300 → 4372 | The stock strip had gaps between mouldings. One notched insulator now spans seven square posts with distinct solder tails. Pin and tail directions stay opposed. |
| 12 | `motor_bldc`, `propeller`, `battery_lipo`, `power_bank` | 2 | 14248, 396, 4166, 4556 | Better silhouettes and named phase, bore, polarity and socket ports. Stator, shaft, blade section, wrap, connector and case details remain generic. No matching maker envelope for the legacy builds. |
| 13 | `ic`, `shield_can`, `passive`, `button`, `led`, `u_fl`, `oled_panel` | 2 | 7566, 600, 900, 800, 1212, 2012, 900 | Moved the generic IC dot to the pin_1 corner. Can folds, button cap, LED polarity marking, coax latch and flex are simplified. Tin end caps now take depth priority over coplanar ceramic. |
| 14 | `usb_c_receptacle`, `jst_sh`, `stemma_qt` | 2 | 2796, 3888, 3888 | Shells and contacts present. USB has a mouth port only. SH pins are numbered. Latches, stakes and contact sections need connector-specific drawings. |
| 15 | `dev_board` / XIAO ESP32S3, Adafruit 326 | 3 | 75918, 48524 | Reversed drill walls and overlapping legends obscured connections. Both now have visible barrels and fitted canvas type. Corrected the XIAO shell and drills. OLED separates bus instructions from assembly text and adds GND, VCC, SDA and SCL ports at both SH mouths. Contact depth and can printing remain approximate. |
| 16 | `biconvex_lens` / lens-biconvex-25-f36, `plate_beamsplitter` / beamsplitter-25x15x3 | 2 / 2 → 3, 2 | 6912, 24 | OptoSigma's drawn radii, vertices, rim and optical ports are preserved. A separately shaded ground edge makes the glass visible. Bevel and splitter tint remain illustrative. |
| 17 | `glasses` / glasses-generic and both variants, `retention_cord` / retention-cord, `optics_edge_tape`, `sight_marker` and screw-guide marker | 2, marker override 0 | 13060, 6988, 648, 3440, 1520 | Recognizable frames and curved temples. No detailed hinge barrel, temple padding, braid or adhesive texture. Markers are viewing aids. |
| 18 | `screw`, Unbrako 104159 / 120870 / 400509, `nut` / Accu HPN-M2-A2 / HPN-M3-A2, `standoff` | 2 | 8603, 10523 / 10139 / 11675, 120 each, 120 | Drive recess and thread are visible. Runout, thread profile, drive depth and finish remain approximate. Nuts and standoffs have plain bores. |

### 19 · Printable solids

All stay at LOD 2. Slots, retaining lips and holes follow the print solid. Layer lines, fillets and chamfers absent from the solid stay absent. The print axis comes from `print_up`. All 37 named and default binary STL exports matched the baseline byte for byte.

| Family or catalogue prefix | Models in count order | Triangles before and after |
|---|---|---|
| `mount-` | rail, oled-holder, lens-ring, lens-cap, splitter-holder, temple-clamp, arm, link | 496, 880, 1682, 960, 964, 994, 436, 428 |
| Family defaults | mount_rail, oled_holder, lens_ring, lens_cap, splitter_holder, temple_clamp, mount_arm, screwless_mount | 496, 880, 1682, 960, 964, 994, 436, 128 |
| `screwless-` | rail, cross-key, saddle, temple-gate, lens, bezel, bezel-catch, splitter, plate-gate, screen | 128, 58, 208, 58, 1060, 1004, 62, 434, 86, 494 |
| `screwless-` | focus-key, focus-keeper, oled-left/right, xiao, xiao-left/right, coupon | 60, 62, 120/120, 250, 78/80, 856 |
| `mount-xiao-` | pocket, left, right | 312, 78, 80 |

## Drawing checks and rendering cost

- [Seeed 26.11.3](../../data/sheets/components/dev-board/seeed-xiao-esp32s3.json), tables 7-3 and 7-5, pp. 76 and 78. The USB lip projected about 1.48 mm from the OPL datum, 1.501 mm from the rendered board edge. It now projects 1.8 mm within 1.7–1.9 mm. STEP v2 front shell height replaces 3.16 with 3.21 mm. The +X socket moves from (12.051, 1.58, 0) to (12.35, 1.605, 0) mm. The bounding-box bottom centre moves +0.1495 mm in local X, so the board shifts −0.1495 mm along that axis at its fixed seat. The 14 holes use 0.95 mm nominal instead of the 0.889 mm carrier drill. Finished limits and installed height remain open. Retained KiCad PCB thickness 1.60 mm despite the 1.25 mm STEP solid.
- [Family drawings](../../data/part-families.json) supply the USB opening and tongue (GCT p. 1, USB-IF pp. 42, 44) and side-entry SH housing (JST p. 2, width 6.10 → 6.00 mm). Adafruit Eagle pads and nets supply contact order. The socket centres and board seats stay fixed. Checked all 65 drilled circles in WebGL for inward-facing bore surfaces.
- [Würth WR-PHD p. 1](../../data/sheets/components/connector/wuerth-61300711121.json) replaces the nominal 17.742 × 2.502 mm segmented envelope with 17.78 × 2.54 mm. [Würth sleeve p. 1](../../data/sheets/components/spacer/wuerth-960020010.json), [Accu washer p. 1](../../data/sheets/components/washer/accu-hpw-m3-a2-bl.json) and [OptoSigma B125 p. 3](../../data/sheets/components/biconvex-lens/optosigma-slb-25b-35p.json) supply stock geometry. No changed optical prescription or printable mating features.
- Comparing all ports, the USB socket is the only existing functional port that moves. Automatic box faces follow the XIAO and header envelopes. Resampling the frame arcs moves four box faces outward by 0.000444 mm each. The motor and stack ports are unchanged.
- Per-model triangle limits are 80000 XIAO, 52000 OLED, 2000 per printable and 16000 otherwise. Repeated packages share GPU buffers. Board draw calls fell from 361 to 69 and 156 to 52. Wrapped captions now paginate with no clipping.
- At 728 × 560, renderer counters include the scene and transparent passes. Screw step 34 went from 297315 triangles / 674 calls to 296915 / 245. FPV step 23 went from 7235 / 91 to 7979 / 92. Screwless step 26 went from 80584 / 202 to 164366 / 176 because the camera now includes the previously cropped XIAO and USB plug. Step 25 frames that plug and the boards instead of the entire USB lead. Frame rate varies by device.
