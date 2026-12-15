# Printed parts from generators (`sunday.printed-part/v1`)

A printed part is declared, not drawn. Pick a generator, give its parameters and the parts it holds, and Sunday builds a printable recipe (`printable: true`, `orientation.print_up`, named ports, fit rows) with `scripts/printed.py` and the pure-Python CSG kernel in `scripts/csg.py` (after csg.js by Evan Wallace, MIT). Every opening, bore, slot, pocket and gap is sized by `calculate/fit` from its mating source and the project printer profile; nothing is a hard-coded clearance. The recipe then goes through the same review as any printed model: `fits` (re-solved), `print_clearance`, `min_wall` with one watertight body and bed contact, `retention`, `screw_engagement`, `assembly` and `models_lod`.

`find_part/describe_model`, `find_part/models` (`generators`) and `find_part/model("template")` (`printed_part`) list the generators, their parameters, interfaces and ports.

## Declaring one

In a guide spec, a printed part is a model part with `family` set to the generator name:

```json
{"id": "box", "label": "Printed thermometer box", "shape": "model", "family": "enclosure",
 "params": {"part": "box", "inner_size": [90, 30, 44], "wall": 2, "floor": 3,
            "lid_style": "screws", "lid_screw": {"screw": "unbrako-120870", "nut": "accu-hpn-m3-a2"},
            "holds": [{"part": "pico", "face": "floor", "at": [17.7, 0], "mount": "screws", "holes": [3, 4],
                       "standoff": 4, "screw": {"screw": "unbrako-104159", "nut": "accu-hpn-m2-a2"},
                       "cutouts": [{"port": "usb",
                                    "plug_width": {"measurement": "usb-cable:plug_width", "nominal": 10.6,
                                                   "what": "Micro-USB plug moulding width"},
                                    "plug_height": {"measurement": "usb-cable:plug_height", "nominal": 7.0,
                                                    "what": "Micro-USB plug moulding height"}}]}]}}
```

`holds[].part` names a spec part; its `model` (here `raspberrypi-pico`) is filled from that part, so seats come from its mounting holes and cut-outs from its connector ports. The same parameters with `"part": "lid"` draw the matching lid. Outside a guide, the same declaration is a document:

```json
{"schema": "sunday.printed-part/v1", "id": "pico-case", "label": "Pico case", "generator": "enclosure",
 "params": {"part": "box", "inner_size": [60, 20, 40]}}
```

`parts3d.build` accepts the document wherever a model reference is accepted.

### Sources for mating sizes

Every mating size is a source the fit solver can bound:

| Form | Meaning | Label |
|---|---|---|
| `{"sheet": id, "path": "mechanical.x"}` | Sheet min and max | From the sheet |
| `{"measurement": "part:dim", "nominal": mm, "what": "..."}` | A caliper reading under that key. Until it is recorded the nominal is a placeholder (±0.1 mm), listed in `measure_before_printing` and gated by `parts_gated` | ESTIMATED until measured |
| `{"printed": mm, "feature": "pin"}` | A printed partner of that drawn size, bounded by the printer profile | ESTIMATED with the default profile |
| bare number | An assumed design envelope (flagged by the parts gate) | ESTIMATED |

### Common parameters

`label`, `material` (`pla_red`, `pla_grey`, `pla_white`, `pla_black`), `fit_close` (≥ 0.1 mm), `fit_loose` (≥ 1.0 mm), `play_limits` (maximum play in mm per fit, keyed by the fit's feature name or its interface key; the design owner sets them; a missing limit stays TODO) and `draw_override` (force a drawn size; review checks the actual clearance against the fit floor and specified play limit).

## Generators

| Generator | What it draws | Fit rows | Ports |
|---|---|---|---|
| `enclosure` | Box or lid (`part`). `inner_size` cavity, `wall`, `floor`, `lid_thickness`, `corner_radius`, `lid_style` `screws` or `slide` (side-wall grooves), `feet`. `screws`: each corner post is a tube; the screw goes up from under the box, its head stops at `head_seat` below the rim, and a nut on the lid top holds the lid (a nut, not a screw head, bears on the printed lid, so retention can certify it). `post` defaults to the solved head pocket plus 3 perimeters a side; `head_seat` defaults to the deepest seat at which the shortest screw still reaches through the thickest nut over the tallest print. `lip` locates the lid across `lip_axes` (`xz`, `x` or `z`); leave a long axis to the screws when its lip play fails. `holds[]`: `face` floor or lid, `at`, `rot`, `mount` `screws` (bosses from the model's holes, bore plus 3 perimeters a side by default, counterbored from below on the floor), `pocket` (frame around a solved outline) or `rest`; `cutouts[]` from connector ports; `window` from a display port (cite `width`/`height` sheet bounds, else the model's active area is used and flagged). `vents[]`, `cable_exits[]`, `mount_holes[]` | lid screw bore, lid screw head pocket, lid lip opening x and/or z, `<part> bore`, `<part> counterbore` and depth, `<part> pocket x/z`, `<part> <port> cut-out width/height`, `<part> window width/height`, cable exit n, mount hole n, slide groove height and span | `rim`/`rim_seat`, `desk`, `floor_top`, `lid_top`, `post_n_top`, `post_n_seat`, `post_n_bottom`, `screw_n_top` (the nut sits here), `<part>_boss_k`, `<part>_bore_k_bottom`/`_top`, `<part>_seat`, `<part>_<port>_cutout`, `window`, `cable_n`, `mount_n`, `mount_n_inner`, `vent_n` |
| `bracket` | `style` `l` (two legs at `angle`, `holes_a`, `holes_b`; put the nut on the bracket side so it bears on the print), `rod_clamp` (ring, `split`, clamp screw, drilled feet) or `strap` (arch over a rod with slotted feet). The rod clamp's default `split` closes by π × the rod bore's largest play, and review checks take-up independently of the owner's play limit. A one-piece clamp requires end access and a separate `clamp_fastener` | leg holes, rod bore, clamp screw bore, foot holes, foot slot width | `a_hole_n`, `a_hole_n_back`, `b_hole_n`, `b_hole_n_back`, `base`, `rod_axis`, `rod_axis_end`, `clamp_screw`, `foot_n`, `foot_n_back` |
| `clip` | `style` `cylinder` (snap ring; the default mouth is the widest whose largest print still captures the smallest cylinder by the 0.1 mm overlap floor; `mouth` × bore overrides it) or `edge` (U clip on a panel); optional drilled `tab` | clip bore (positive retention), edge slot, tab hole | `centre`, `axis`, `axis_end`, `mouth`, `tab_hole`, `tab_hole_back`, `edge_slot`, `base` |
| `printed_standoff` | Round or `hex` spacer with a solved `screw` bore, or a solid pin. `pin_in` sizes a solid pin from the drawn bore it enters (that part's fit row); `lie` prints it lying (a hex on a flat, a round pin on a D flat); `head` adds a head that overlaps the bore edge by the printer's worst-case change plus 3 perimeters; `snap` adds a one-sided snap barb over the far face of `grip` (the stack between head and barb), with the deflection that passes the smallest printed bore, `snap_insertion` poses and an ESTIMATED `snap_strain` | standoff bore, pin outside, pin grip | `axis_top`, `axis_bottom`, `barb` |
| `hinge` | One leaf (`leaf` a or b) of a two-leaf pin hinge: interleaved `knuckles`, solved knuckle length and side gaps, leaf screw `holes`. The pin is a `printed_standoff` with `head` and `snap` (so it cannot slide out) or a bought pin | pin bore, knuckle gap, knuckle radial gap, leaf holes | `axis`, `pin_start`, `pin_end`, `hole_n`, `hole_n_back`, `bed` |
| `plate` | Flat plate with `holes[]`, `slots[]` (travel and angle) and `pockets[]` | hole n, slot n width, pocket n x and z | `hole_n_top`/`_bottom`, `slot_n_top`/`_bottom`, `pocket_n` |
| `rib` | Thin profile from a NACA 4-digit code (or `profile` points), tail cut where thinner than `trailing_edge`, `spars[]` on the camber line, `lightening[]` holes | spar hole n | `spar_n`, `spar_n_back`, `leading_edge`, `trailing_edge`, `bed` |

Each recipe also carries the generator name and parameters, `dims` (calculated sizes such as the counterbore roof and the post wall around each head pocket), `volume_mm3` and provenance (`type: generated`, sources and every approximation, including any wall a parameter makes thinner than 3 perimeters).

## Rules

- **Clearances come from `calculate/fit`.** Each row records the mating source, kind, floor and play limit; `check_build/review` solves it again and checks the specified floor and play at the drawn size.
- **Bad parameters fail.** An unknown or out-of-range parameter raises `GeneratorError` naming the field; a geometry that cannot exist (posts wider than the cavity or narrower than the head pocket, screws too short for the lid and nut, a lid lip with no room, a snap prong that cannot pass the bore) raises too. A legal but poor choice is drawn as asked and the review fails it: a 0.3 mm wall fails `min_wall`, a snap mouth that no longer captures fails `fits`, a lid drawn for another box fails `assembly`. Nothing is clamped silently.
- **Defaults come from the maths, limits from the function.** Generated walls around holes, pockets and posts default to 3 perimeters of the profile's nozzle. A default size (clip mouth, clamp split, head seat, barb overlap) is solved from the sheets and the printer profile; a play limit is never raised to make a row pass. Under the default ESTIMATED profile a locating lip carries `0.1 + 2(0.5 + 0.005·W) + 2(0.5 + 0.005·w)` mm of play for a cavity span W and lip span w (3.88 mm at 90 mm), so a long axis is left to the screws rather than loosening the 3.5 mm lip limit.
- **Printed parts are held by what bears on them.** A screw head on a clearance hole in a print cannot be certified by `retention` under the default profile; put the nut (or a head, barb or shoulder of the printed part itself) against the print.
- **Measurements stay open.** A measurement source draws from its placeholder and lists the key in `measure_before_printing`; `parts_gated` stays TODO until `my_parts/measure` stores the reading.
- **Print orientation is part of the recipe.** STL export (`printed.stl_triangles`, `printed.write_stl`) turns `print_up` to +Z and rests the part on Z = 0.
- **One body per print.** A print-in-place hinge (two interlocked bodies in one print) would fail `printable_body`, so the hinge prints as two leaves and a headed snap pin.
- **Custom shapes stay placeholders.** A printed part no generator covers keeps its sized placeholder, and `fits`, `print_clearance`, `min_wall` and `retention` report it as TODO until a printable model exists.

### Interfaces between parts

- A generated partner can use `{"part": "root-rib", "fit": "spar hole 1"}` for its
  `pin_in`. A source with `part`, `dimension` and `feature` derives a pinned stack from
  that part's current dimension and print bounds. A mate can read the snap pin's
  `mate_grip_offset` through `offset_dimension`.
- A rectangular spar uses `keyed: true` and independent sources for `rod` (short
  side) and `key_width` (long side). Attach the ribs at their named spar ports and
  provide axial stops or bond the seats to the spar.
- A sliding lid needs room at its groove bottoms and enough overlap with each
  inner rail at the two lateral extremes. Check the real mated box and lid.
  Slide the lid in through the lowered front wall until the rear wall stops it.
- Use `bracket.style: "saddle"` when the rod is closed at both ends. Mate two
  split faces around the rod and use the `foot_n` ports for the closing hardware.
  Use the independent ear contributors in `screw_engagement.stack_from`.
  `liner` and `liner_compression` take bounded size inputs. The optional
  `sensor_pitch` locates two pilot holes on the outside mounting face.
  Clamp retention stays open pending clamping-load and slip checks.
- An enclosure can add `connector_datums` to an unrotated floor-mounted board
  whose plug faces +X. These locate the board near its connector. Pocket seats,
  windows and cut-outs accept quarter turns. `window.view_angle` is a half-angle
  in degrees. Review counts the resulting view envelope, screw-hole play and
  rotation when sizing the opening.
- A screw engagement row can reference a generated stack with
  `stack_from: "box:post_1_seat"` or a list of ports when it crosses separate
  prints. Add any remaining stock measurements in `stack`. First and last full
  thread distances still come from the screw specification or the actual screw.
- Use the USB-IF Cables and Connectors Class Document, Micro-B plug drawing
  p. 41, for the plug section, and Molex 105133-0031, p. 1, for the representative
  Micro-B receptacle opening. Measure the actual cable's shoulder and moulding
  before relying on the nominal insertion sweep.
