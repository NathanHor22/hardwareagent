# WebGL assembly guide spec

Use `show_steps` with `action: concept`, `spec` and `project` as the first action. Attach the user's description for the safety screen. Pass a title and a list of parts with unique IDs and recognizable labels. Steps may be omitted. A draft badge covers the whole concept. The renderer can use approximate models offline and return mate problems alongside the diagram. Use its three `next` briefs to prepare the checked build.

## Document and parts

A final spec is one JSON object with `title`, `parts` and a nonempty `steps` array. Use a stable `project` for concept, measurements, printer profile, ledger, review and final render. Pass a large UTF-8 JSON spec by `spec_file`. Put the counted `bom` in the spec or pass it separately. Each line can include `id` for the occurrence, `sheet` for the exact sheet ID, `part`, `category`, `purpose` and `qty`.

| Field | Use |
|---|---|
| `note`, `features` | Record revision or pad-layout uncertainty and confirmed project features. Give the exact board revision and diagram when pad placement matters. |
| `camera`, `target`, `floor` | Initial view position, look-at point and floor height. The right-handed scene uses mm, Y up and front at −Z. Euler rotations are degrees in XYZ order. |
| `kit`, `start`, `text`, `lang` | The viewer adds the parts page first and the finished build last. Keep both for builds. Neither counts as a step. `start` selects the starting step in an embed. `text` sets the initial visibility of the how-to lines. `lang` selects the voice-command language. |
| `forceScale` | Display scale for force arrows. Supply the actual force separately in newtons for each arrow. |
| `models`, `draft` | Renderer-supplied model recipes and concept badge. Use the render stage to set the draft state. |
| `clearance_min`, `insert_travel` | Unrelated-part gap and default rigid insertion travel in mm. Zero turns off the gap warning. |
| `access`, `sight` | Named approach and visibility zones. Give `start` and `end` as world points or `partId:port` and a `radius` or rectangular `size` for a tool or plug. Sight also takes XYZ polylines in `rays`. Use `ignore` for intended contact and `steps` for intermediate one-based checks. |
| `fits`, `screw_engagement`, `display_path`, `measurement_needs` | Fit inputs, screw stacks, optical configuration and specimen measurements. |

Call `find_part/models` for the current family list, parameter names, units, ranges and registered exact models. Standard family dimensions and citations live in `data/part-families.json`. Use `find_part/describe_model(ref)` on a model ID or `{"family":"oled_holder","params":{}}` to inspect the ports, bounding box, printable flag, LOD and provenance. `find_part/model(model_id=...)` describes and caches a registered model where applicable. A recipe’s `provenance.approximate` identifies assumptions.

Each part needs a unique `id`. Give it a human `label`, `qty` and either `{"shape":"model","model":"adafruit-326"}` or `{"shape":"model","family":"oled_holder","params":{}}`. Keep one instance per independently moving part. Use `group` to refer to several instances together, `badges` for sourced values, and `qty: 0` for visual markers such as an eye. `role` and `material` help infer checks. An unmated base or a part waiting to be fitted can have a staging `position` and `rotation`.

LOD 3 uses a manufacturer file. LOD 2 has real proportions, features and named ports. LOD 1 describes a silhouette and LOD 0 a block. Use at least LOD 2 for boards, displays, optics, motors and batteries. Seek the maker’s footprint, drawing or board file for a missing model and say exactly what remains approximate. Legacy `shape` primitives can have `size`, `color`, `text`, board `arrow` and `pads` with `name`, local 2D `at` and optional `size`; pads are drawn, not ports. The [installed guide sample](guide-sample.json) shows the minimum format.

## Place a part and wire a port

Use the names returned by `find_part/describe_model`. A port has a point, outward direction and kind (such as a pad, socket, hole, seat or face). Recipes also expose `top`, `bottom`, `left`, `right`, `front` and `back`.

**What can be an endpoint.** A `mates` part/port, a `mates` `to`, a `connect` `from`/`to` and a `via` must each name `partId:port` where the port is one of: a named port of the part's recipe (`find_part/describe_model`), a recipe alias, or one of the six face ports. A legacy shape (`box`, `board`…) without a model has only the six face ports, and only when it has a `size`. Its `pads` are drawn labels, not ports: `pico:GP4` on a legacy board or `base:pico_seat` on a legacy slab cannot be mated or wired. Use a registered board model for pins and a printable family for seats. `check_build/lint` reports a wrong endpoint as P112 with the same sentence `check_build/review` gives. Confirm a board’s printed label, revision and electrical function against the sheet before wiring it. A face port can locate a housing, but cannot identify a pin.

For example, this step fragment uses the screen holder’s mounting foot and the rail’s first slot. Add the rail in an earlier step.

```json
{
  "title": "Seat the screen holder on the rail",
  "add": ["holder"],
  "mates": [{"part": "holder", "port": "rail_seat", "to": "rail:slot_1"}],
  "arrows": [{"at": "holder:rail_seat", "dir": [0, -1, 0], "text": "Mounting foot"}],
  "do": ["Turn the holder so its flat foot faces the rail.", "Set the hole in the foot over the first slot."]
}
```

In `mates`, `part` names the moving instance, `port` is its local port and `to` names the target as `partId:port`. The solver meets the two points with their outward directions opposed. Optional `offset` is distance in mm along the target direction. `twist` turns about that direction in degrees. Both default to zero. With `each: true`, a target such as `base:hole_1` expands across its matching numbered ports. When a parent moves later, its attached parts move with it.

For a wire on a confirmed net, use e.g. `"connect": [{"from":"xiao:GND","to":"oled:GND","color":"#242424","label":"Ground"}]`. The wire leaves and enters along the port directions. Use the confirmed physical connector or pad name at each end. Use red for positive, black for ground and yellow for signal/video where applicable. Name the function as well as the colour.

Connected wires stay in later steps. `check_build/review` follows each drawn wire through every step and fails with `wire_blocked` when it passes through a solid part, including one added later. Route round it with `via`. Each point is `partId:port`, `{port, offset_mm}`, `{part, at:[x,y,z]}` on that part, or a scene point `[x,y,z]`. Through a real hole is fine.

The solver writes `poses` as a map from part ID to `{"position":[x,y,z],"quaternion":[x,y,z,w]}`. Poses persist from that step onward and animate from the prior pose. Author the joint with `mates` and let the solver produce these coordinates.

## Step fields

| Key | Shape and meaning |
|---|---|
| `title`, `do` | Make the heading an instruction such as “Fit the screen into its holder”. Write 2–5 short actions as strings or `{"text":"Find the **GND** pad.","color":"#242424"}`. Name the landmark, printed pad and the action (screw, slide, solder, plug). The viewer numbers the lines. |
| `add`, `remove`, `highlight` | Lists of part IDs or groups. Add at most four distinct parts per assembly action. Add/remove persist. Highlight draws attention for this step. |
| `bench` | Part IDs or groups lying loose beside the work in this step, such as a part being measured, printed or soldered. The viewer also adds any undrawn part the step refers to. Bench positions are temporary and never reach the mates, checks or final poses. |
| `leads` | Part IDs whose wires are soldered in this step and still free at the other end. The viewer draws them as short coloured leads. In `connect`, `soldered: "from"` or `"to"` marks the end with no plug. |
| `mates`, `connect`, `poses` | Port mates, port-to-port wires and solver output as above. Each endpoint refers to an existing part and port. |
| `routes`, `disconnect` | Change a wire after the step that joined it. A route is `{from,to,via:[...]}` and stays until the next one. `disconnect` lists the `partId:port` ends that come off. |
| `stage` | Hold a loose part in line with its joint, for this picture only: `{part, port, to, gap?, twist?, seated?, instead_of?}`. `seated` marks a prop that is already in place. `instead_of` names the finished part this one stands in for. |
| `insets` | Close-ups: `{at, from?, span?, text?, callouts?, only?, hide?, arrows?, wires?}`. `at` is a port or a point and `from` is the direction to look from. |
| `spans` | Dimension lines: `{part, axis, text}` with axis `x`, `y` or `z`. |
| `view` | `[x,y,z]` direction to look from, when the automatic view hides the point of the step. |
| `insert_dir`, `insert_travel` | Per-part maps for insertion direction toward the seat and distance in mm. They override the corresponding part fields. |
| `explode`, `fade` | Approach vector for the entry animation and opacity for earlier, unhighlighted parts. These are presentation settings. |
| `arrows` | List of `{at, dir, text, len?, color?}`. Point at a named port or landmark and identify its distinguishing end, notch or face. |
| `flip`, `wrong` | A flip is `{part, from:[x,y,z]}` in Euler degrees. A wrong-way ghost is `{part, rotation, offset?, text, right}`. `text` names the mistake (“Thick end first”) and appears beside a red ✗. `right` names the correct way (“Thin end first”) and appears beside a green ✓. The viewer stands the red copy next to the work so it never covers the real part. Show an orientation cue wherever a part could go in backwards. The corner gizmo shows FRONT and UP. |
| `wires` | Legacy drawn paths `{points:[...],color}` with at least two points. Points can be `partId:port` or scene coordinates. Use `connect` for new electrical nets so they can be checked. Add `cord: true` to a real cord or lacing so it is checked against solid parts. Light rays are not checked. |
| `spins`, `forces` | A spin is `{at:[x,y,z],dir:"cw"}` or `"ccw"`. A force is `{at:[x,y,z],dir:[x,y,z],newtons,label?,color?,labelColor?}`. Use a positive magnitude from the logged calculation, with its units and label visible. Set `forceScale` on the spec. |
| `callouts` | `{at,text,color?,lift?}`. Anchor to a part ID, a `partId:port` or a scene point. Match hardware markings. |
| `checks`, `physics` | `checks` is a list of `{icon,expect,bad?,ask?,test?}`. Give an observable result or a sourced reading with conditions. Use `bad` for a failed check and `ask` for a confirmation. `test` is a lowercase hyphenated ID, unique in the guide, for something the user tries at the end of a step. `check_build/stage_gate` waits for every test in the last final guide. Use `physics: true` for a calculation-only step. |
| `bring`, `hideParts`, `kit` | Use `bring:[{label,qty?,color?,badges?}]` for things needed now, such as a tool. `hideParts` hides the box on a check-only view. `kit: true` identifies a parts-page step. |
| `camera`, `target` | Scene vectors for the step view. Show the side on which the user will work. |
| `stop`, `warning` | Plain step warnings. The viewer always shows these above the written instructions, including in concept and embed layouts. |
| `say`, `more` | `say` overrides the spoken title and actions. `more` holds details, code, formulas and caveats. Aa hides the action lines while keeping the heading. The voice controls support next, back and repeat. |
| `why_topic`, `why` | Choose a topic from `teach/lessons`. The renderer fills `why` with the plain reason, metaphor, mapping and works/fails explanations. |

## Review and display

Use `check_build/review` on the full spec, counted BOM and current project. The review includes `diagram_first`, `spec_valid`, `plain_language`, `assembly`, `models_lod`, `print_clearance`, `parts_gated`, `fits`, `screw_engagement`, `optics`, `physics`, `beginner_guide` and `build_order`. `beginner_guide` runs the beginner checks below with the beginner rules blocking whatever `beginner_ready` says, because every guide shown to a user must meet the standard; `build_order` runs the build simulation. Their FAIL detail quotes each problem (step or part, offending text, plain fix) grouped by owner, and `guide_checks.beginner_guide` and `guide_checks.build_order` hold every finding with its `send_to`. `check_build/lint` and `check_build/simulate` return the same rows for a draft; pass them the same `project`. The final render is blocked until both pass. Read each check's `detail` and `send_to`. A printed part drawn as a placeholder (a legacy shape, no printable recipe) turns `fits`, `print_clearance`, `min_wall` and `retention` into TODO: nothing printable was checked. `parts_gated` requires a sheet's measure-only datums only when a fit, screw stack, optics path, retention, inspection or `measurement_needs` entry in this spec uses them, and lists the rest as optional. Exact review checks the physical recipes for interferences, small gaps, blocked insertion, tool approaches and sight lines. The review's `guide_checks` matches the viewer payload. See [Checks payload](../docs/design/build-engine.md#checks-payload).

Fix jargon in headings and check chips. Use the exact pad text on the model and explain any unfamiliar term inside a `do` line. Only put numbers from sheets or tools on a callout. Report estimates with the tool’s label and state their assumptions in `more`. Resolve missing physics with a check, an engineering waiver for inapplicability or a declaration for physics Sunday cannot model. Add custom needs to `physics_needs` as `custom:snake_case` IDs. Call `calculate/run(..., uncovered=True)` to record each such declaration. The final guide displays **Unchecked by Sunday** and the physics row stays `UNCHECKED`. Reserve `allow_unchecked=True` for an explicitly requested draft with unresolved gates. Failed checks carry FAIL chips.

Call `show_steps` with `action: final` after review, or `action: measurement_stop` to collect readings. Show the interactive viewer inside the chat. In T3, pass the path to `html_preview`, then to `html_render`. If the host cannot show 3D inline, say so in one sentence. The guide shows actions, parts and checks. Put only review limits and questions underneath in short chat text.

## BOM evidence

Use `gate:"sheet"` for exact sourced parts. It is the default for existing entries. Use `gate:"measure"` for a specimen whose relevant dimensions come from inspection. Give the reason and list every datum the user must measure. A review TODO names the exact `my_parts/measure` key, and the BOM line passes as `MEASURED` when all its observations have been recorded for the project.

```json
{"id":"frame","part":"Your frame","qty":1,"gate":"measure","gate_reason":"The clamp fits the user's own frame.","measurements":[{"key":"frame:temple_width","what":"Temple width over the clamp footprint","tool":"padded calipers"}]}
```

For consumables used qualitatively, use `gate:"none"` and give `gate_reason`. Omit `sheet` for `measure` and `none`. A `none` line contributes no measurements. An installed consumable dimension that feeds a fit still requires bounded evidence at that fit, such as `{"measurement":"tether:finished_diameter"}`.

Keep a counted line for each printed occurrence. Set `supply:"printed"` and link its exact material sheet with `sheet` or link a counted material row with `from`. Review checks the printable recipe, walls, print orientation and any declared fit or retention. The sheet's material properties require the stated print directions and test conditions. Record the coupon readings for the actual process before depending on controlled dimensions.

Count each original printed occurrence with `supply:"printed"` and use the same part `id` in the BOM and the spec. Give the stock `sheet` or set `from` to a counted BOM line with `category:"material"` and its exact sheet. The BOM gate checks for a printable recipe and stock evidence. The fit, wall, retention and build-order gates cover the finished recipe and process.

## Print clearances

Use `calculate/fit` to find a CAD size that meets the clearance floor for the largest part and smallest printed opening. Then compare the largest opening and smallest part with the maximum play. The full-dimension floors are 0.1 mm for close fits and 1.0 mm for loose fits. A recipe exposes its required `fit_features`, fit results and `dims` from the drawn geometry.

Declare a plate slot in `fits` with the printed `part`, exact `feature` name, `kind:"slot-for-plate"`, `mating:{"sheet":"knight-optical-bae2507","path":"mechanical.thickness"}` and functional `play_limit`. Use published min/max or `{"measurement":"part-id:dimension"}`. Define a bench action in `measurement_needs` with `key`, `what` and `tool`, or put `what` and `tool` in the measurement reference. Record a dated reading and repeats in mm with the instrument resolution. The default profile gives an ESTIMATED warning and coupon action. Save the coupon readings for the same project.

Derive `play_limit` from the greatest gap the interface can tolerate while still meeting its alignment, motion or retention requirement. Record that requirement and the calculation in `play_limit_basis`. A CAD fit with no play limit has an unknown loose-side result. Missing bounds or a required finished opening reading leave the review verdict provisional.

### Required safety answers

The concept returns the seven question IDs and texts. Put answers in `safety.hazards`. Each answer has `answer` set to `yes`, `no` or `unknown` and a short `because` that says what supports it. A contradiction needs a corrected answer or `confirmed: true` and an explanation. Answer all seven before final rendering. For example, an unopened certified wall adapter feeding a 5 V circuit is a high-voltage `no` if the builder only connects its low-voltage output. The adapter can carry `certified_unopened: true` and the sourced `output_voltage_v`. Builder-wired high voltage always stops.

| Question ID | Structured references for yes |
| --- | --- |
| `high_voltage` | Always STOP. Refer to a qualified person or an unopened certified supply. |
| `heat` | `cutoff_part` and a different `controller_part`. Give the cutoff a category such as `thermal_fuse`. |
| `lithium` | `pack_part` and `charger_part`. Mark the pack `protected: true`. Use a charger rated for the chemistry and cell count, and identify the matched pack with `matches_pack` or matching structured chemistry and cell count on both. |
| `moving` | `blades_off_step` before power, with an explicit `remove` or `action: leave_blades_off`. Fitted blades on a powered step block the guide. |
| `transmitter` | `antenna_part` and `antenna_step` before first power. Use the actual antenna occurrence in that step. |
| `near_eye` | `retention_part` and `blunt_edges: true` for the edges facing the wearer. |
| `own_wiring` | `short_step`, `polarity_step` and `power_step`, separately and in that order. Set the first two step actions to `short_check` and `polarity_check`. |

Step numbers start at one in the spec. Adding or connecting a battery, USB cable or supply counts as applying power. Findings describe the questionnaire and guide references. They do not verify physical hardware. A project STOP persists until that hazard is reassessed with a new reason.

### Stop for measurements

After the concept, call the measurement_stop action with `measurement_stop:{"keys":["face:diameter"],"pending_parts":["case"]}` to show the steps for obtaining a blocking reading. Keep all parts and counted BOM lines. Stage available loose parts with `add` and mark them `end_state: "bench"`. Use `kit`, `inspect` and `measure` actions. Each measurement step lists its keys in `measures`, and the final measurement step covers every stop key. Define each key in `measurement_needs` with the location, tool and what to read. Write the fabrication and assembly steps after the readings arrive.

`RENDERED_MEASUREMENT_STOP` presents those inspection steps and the pending parts, with `review.ready:false`. Record each bounded reading against the same project. Review the full spec before proceeding to fabrication, assembly or power.

A slack equipment tether can use `geometry_inspection:{"reason":"Inspect both knots and cycle the hinge to check clearance."}` on its `retention_cord` occurrence. Include an eye check in the step adding the cord. Review reports this inspection separately from the rigid geometry and still checks the sized eyelet fit and its measured input.

The play limit is the greatest allowable difference between the largest printed opening and smallest mating size, in mm. Supply it in the recipe's `fits[].play_limit` or `fits[].fit_args.play_limit`, or override a solved recipe in the spec with `{"part":"holder","feature":"plate jaw gap","play_limit":null}`. Replace `null` with the design's maximum gap. The allowable gap depends on how much each joint can move before losing function. Multi-axis pockets or seats can use a limit object keyed by dimension. See the meaning of each kind in the [build engine contract](../docs/design/build-engine.md#fit-play-limits).

For each screw occurrence add a `screw_engagement` row with its `part`, under-head `screw_length`, `stack` to the nut near face, `nut_thickness`, `thread_start` and `thread_end` distances from the bearing face to full threads, and `max_tip_mm` beyond the nut.

For a build with lenses, splitters or other projection optics, declare `display_path.config` with optical dimensions and acceptance limits, and `display_path.frame` with nominal V1 `origin_mm` and `quaternion`. Add `part` to follow a solved optic pose. The resulting world-space rays feed the sight check. Use `sight_ignore` for intended emitting-surface contact. See the [fit and optics maths](fit-and-optics-maths.md).

## Replay physics

Use `calculate/replay(checks_file, project="")` to recompute checks and log each run in the project's ledger. Project precedence is tool argument, file project, then `default`. Give each run the same `args` as its normal tool and omit the per-run project. Existing `sunday.physics-replay/v1` files keep their tool and input meanings. For the replay operation IDs, use the previous names in the [tool table](../docs/design/tools.md) for the calculation, printer calibration and measurement actions. Record/save entries update private state in replay order. A failed run reports its error and replay continues. New verdict rows give `check`, `verdict` and `pass` (`true`, `false` or `null` for UNKNOWN).

```json
{
  "schema": "sunday.physics-replay/v1",
  "project": "example-mount",
  "runs": [
    {
      "tool": "the CLI beam bending check",
      "anchors": {"part":"rail","step":3,"support":"rail:left","tip":"rail:right","load":{"at":"rail:right","dir":[0,-1,0]}},
      "args": {
        "force": {"value": 1, "unit": "N", "label": "ESTIMATED"},
        "length": {"part": "mount-rail", "dim": "free_span"},
        "section": {
          "type": "rect",
          "width": {"part": "mount-rail", "dim": "net_width"},
          "height": {"part": "mount-rail", "dim": "net_height"}
        },
        "youngs_modulus": {"sheet": "polymaker-polylite-pla-pro", "path": "mechanical.youngs_modulus", "condition": "across layers"},
        "strength": {"sheet": "polymaker-polylite-pla-pro", "path": "mechanical.strength", "condition": "layer adhesion"}
      }
    }
  ]
}
```

`sheet` references preserve confidence and evidence. Include `condition` when the sheet offers multiple values at the same path. Fit and screw sheet references require finite, explicit min/max. Optics and the legacy checks also accept `{"part":"registered-model-id","dim":"dimension-name"}`. Fit, screw and display tools resolve `{"measurement":"part-id:dimension"}` in the replay project. For CLI replay, use the listed command with `--args-file replay-args.json` and `{"checks_file":"my-project.checks.json"}` in the arguments file.

Optional cantilever `anchors` use the beam occurrence ID and resolved world points or `part:port` references for the support, tip and load. Give the original one-based `step` to show the case there. `load.dir` is a nonzero world direction. Replaying also saves the formulas, source-labelled inputs, results and margins for the guide's Physics tab.

## Beginner standard

The reader has never touched a circuit board: they may know what a Raspberry Pi or Arduino is, nothing more. `check_build/review` enforces this list (`beginner_guide`, `build_order`); a waiver needs a real reason in `lint_waivers` or `sim_waivers`. See [Match this](match-this.md) for examples and the review checklist.

1. Every part and BOM line: plain `label` (or BOM `part`), `qty`, exact `sheet` or `maker` + `part_number`, or `supply` (`own`, `printed`, `cut` + `from`, `supplied` + `from`, `consumable`). Anything taken from a part's bag is its own line.
2. Every part and BOM line: a `what` line and a `recognise` line; look-alikes a `tell_apart` line. Sizes, colours and markings come from sheets, models or catalogue data, never invented.
3. `tools` lists every tool before step 1; a cable that must be a particular kind says so (a USB *data* cable). Consumables (filament, solder wire, tape, glue) are BOM lines with `supply: "consumable"`.
4. Each title is an instruction ("Solder the pin strip to the screen", not "Screen header"). One physical action per `do` line, sentences of 20 words or fewer, the same name for the same object every time.
5. Each technical word is explained at first use, inline as `GND (ground)` or in `glossary`.
6. Every skill the reader lacks (soldering, calipers, multimeter, slicing and printing, uploading code) is taught in the step that first needs it: `teach` plus a "How to…" paragraph in `more`, or `lessons`.
7. Anything that can go in backwards has a wrong-way cue on its step: `wrong`, `flip`, or `arrows`/`callouts` on the part.
8. Every step says what "done right" looks or feels like, in `checks` or a closing `do` line.
9. Each step declares `action`, `prints`, `measures` and `uses` so the simulation follows the real order: print and cut before use, solder before mounting, a power-off meter check for a short before first power after soldering.
10. Parts are recognisable at a glance in 3D (model-builder's detail bar); a bought part drawn as a plain box is flagged in the guide and the review.

## Beginner checks

`python scripts/guide_lint.py [--strict] [--json] [--markdown] guide.json` checks a guide for a reader who has never soldered and owns no calipers or multimeter unless the guide asks them to get one. Structural rules (parts, counts, tools, references) are ERROR and fail CI. Part hints, readability, jargon, orientation cues and skill teaching are WARN while a guide is being rewritten, and ERROR once the guide sets `beginner_ready: true`; `check_build/review` and `check_build/lint` always treat them as ERROR. Each finding gives the rule, step or part, the offending text and a plain fix.

| Field | Where | Use |
|---|---|---|
| `tools` | guide | Up-front list of tools, `[{"id":"soldering-iron","label":"Soldering iron"}]`. Use the ids from the keyword table in `scripts/guide_common.py` (`calipers`, `multimeter`, `hex-key-2.5`, `3d-printer`, `filament`, `computer`…). `covers` lists alternatives one entry satisfies. A part or BOM line can also supply a tool, such as a USB cable, and a `supply: "consumable"` BOM line supplies its consumable (filament, solder wire). |
| `glossary` | guide | Term → plain explanation. A jargon word is explained by the glossary or inline at first use as `GND (ground)`. |
| `what`, `recognise` | part or BOM line | One line saying what it is, and how to spot it in the box. |
| `tell_apart` | part or BOM line | Required on look-alikes: different models of one family (M3 × 12 vs M3 × 14 screws, M2 vs M3 nuts) and printed left/right pairs. |
| `maker`, `part_number` | part or BOM line | Exact source when there is no `sheet`. |
| `bench_parts` | guide | Parts that only ever lie on the bench, such as a strip of wire or a supplied header. Same fields as `parts`. They are left out of mates and assembly checks. |
| `supply`, `from` | part or BOM line | Otherwise classify it: `own` (the reader's glasses), `printed`, `cut` (`from` names the stock), `supplied` (`from` names the part it comes with) or `consumable` (filament, solder wire, tape, glue: no picture needed; a step that names it, or a print step for filament and a soldering step for solder, counts as its use). Registry models with `printable: true` count as printed. |
| `picture` | BOM line | Image URL for a BOM line with no part on the parts page. |
| `uses` | step | BOM lines with no part that this step consumes, as ids or `{"id","qty"}`. Discrete lines must add up to the BOM quantity. |
| `teach`, `lessons` | step | Skills this step teaches in its `more` (`soldering`, `printing`, `firmware`, `calipers`, `multimeter`), or `[{"skill","ref":"L012"}]` lesson links. A skill counts as taught from that step on. |
| `orientation_sensitive` | part | Overrides the default (boards, headers, splitters, CW/CCW props, printed left/right parts). A step that adds one needs `wrong`, `flip`, or an `arrows`/`callouts` cue on it. |
| `beginner_ready` | guide | `true` once the guide has been rewritten for a first-time builder. Its P104–P107, P113, T206 and R301–R310 findings then block (ERROR) instead of warning, so the guide cannot slip back. Waived findings stay WAIVED. |
| `lint_waivers` | guide | `[{"rule","target","reason"}]`. Matching findings become WAIVED: reported with the reason, never blocking. `target` is `*`, a `where` string such as `bom jumpers`, or a list. |

A part with no maker drawing can use a `schematic_*` family (`schematic_board`, `schematic_plate`, `schematic_battery` and others in `scripts/schematics.py`). It shows the step but stays LOD 1, and `models_lod` stays TODO until a real model replaces it.

Rules: P101 plain name, P102 quantity, P103 maker and part number or `supply`, P104 picture, P105 `what`, P106 `recognise`, P107 `tell_apart`, P108 BOM and parts counts, P109 every part and BOM line used, P110 known references, P111 `uses` totals, P112 mate or connect endpoint names a port the part does not have (same sentence as `check_build/review`; `check_build/lint` checks every part against the project's models, the CLI checks legacy shapes), P113 something taken from a bag that is not a part or BOM line, T201 tools list, T202 every needed tool declared up front, T205 tool labels, T206 a USB cable that does not say it carries data, R301 sentence length, R302 reading grade, R303 one action per line, R304 jargon, R305 orientation cue, R306 skill taught, R307 units (numbered pins, holes and steps, including ranges such as "holes 34 to 40", need none), R308 abbreviations in titles, R309 a title that is not an instruction, R310 a step with no "done right" check (`checks` or a `do` line saying how it should look or feel), R311 a `wrong` ghost whose `text` does not name the mistake or that has no `right`, X402 a step with nothing to draw or that handles a part whose model is empty, X401 unknown `why_topic`, `teach`, glossary shape or a non-boolean `beginner_ready`. A spec without steps is a concept and only gets label warnings. Other JSON files, such as physics replays, are skipped.

## Build simulation

`python scripts/build_sim.py [--json] [--verbose] guide.json` walks the steps in order as a builder would. State: each part is in the kit, unprinted, in the build or removed, with what it is mated to; wires record both ends; preparations record printing, measuring, soldering and uploads; power is on or off; tools in hand are the `tools` list. It flags a printed part used before a step prints it (S101), a mate onto a part not yet added (S102) or removed (S103), parts removed and never put back or left loose (S104), soldering after a board sits in a printed part or after wires were plugged on (S105), wiring or soldering while powered (S106), an upload with no power (S107, WARN), a required measurement never taken, an inspection before its part is printed, or a fit input taken after the print (S108), a promised result with no upload or power step (S109, quoting the promise), more BOM items used than bought (S110), double adds (S112, WARN), removing an absent part (S113), an access zone checked only on the finished build (S114, WARN), tools fetched mid-build (S115), power applied after soldering with no meter check for a short since the last soldering or wiring change (S116), a missing power-off short check after wiring (S120), a missing or early polarity check (S121), and a `supply: "cut"` item used before a step with `"action": "cut"` that names it or lists it in `uses` (S117). Geometry stays with `check_build/review`.

| Field | Where | Use |
|---|---|---|
| `action` | step | Use a string or list. Mechanical steps can use `kit`, `inspect`, `measure`, `assemble`, `align`, `pin`, `bond`, `tension`, `balance`, `stroke-test`, `print`, `cut` or `file`. Electrical steps can use `solder`, `wire`, `power`, `flash`, `unpower` or `test`. Without it the simulation infers actions from the title and `do` lines and reports them as INFO `inferred`. Sentences starting with "If" are ignored. Within a step the order is remove, add, mates, wiring, soldering, power, upload, power off. |
| `prints` | step | Printed part ids made in this step. Without it, a print step's text that names a part counts. |
| `measures` | step | Measurement keys taken in this step, with `*` patterns such as `rail:*`. A key written in the step text also counts. Keys come from `measurement_needs`, BOM `measurements`, `{"measurement": key}` references, `finished_measurements` and `measurement_limits`. |
| `targets` | step | Parts a soldering step works on. Default: the parts it adds, highlights or names. |
| `end_state` | part | `installed` (default), `removed` (test piece or spare), `wired` (shown as wires) or `bench` (stays on the bench). A qty-0 copy with the same label shows a moved part. |
| `sim_waivers` | guide | Same form as `lint_waivers`, for simulation findings. |
