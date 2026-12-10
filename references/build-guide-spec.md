# WebGL assembly guide spec

Use `render_assembly_guide(stage="concept", spec=..., project=...)` as the first action. Pass a title and a list of parts with unique IDs and recognizable labels. Steps may be omitted. A draft badge covers the whole concept. The renderer can use approximate models offline and return mate problems alongside the diagram. Use its three `next` briefs to prepare the checked build.

## Document and parts

A final spec is one JSON object with `title`, `parts` and a nonempty `steps` array. Use a stable `project` for concept, ledger, review and final render. Keep a large spec in a UTF-8 JSON file accessible to the server and pass its path as `spec_file` to review or render. Supply either `spec` or `spec_file`. Pass the counted `bom` separately as objects with `part`, `category` and `purpose`. Include the quantities in your project record.

| Field | Use |
|---|---|
| `note`, `features` | Record revision or pad-layout uncertainty and confirmed project features. Give the exact board revision and diagram when pad placement matters. |
| `camera`, `target`, `floor` | Initial view position, look-at point and floor height. The right-handed scene uses mm, Y up and front at −Z. Euler rotations are degrees in XYZ order. |
| `kit`, `start`, `text`, `lang` | The viewer adds the parts page automatically. Keep it for builds. `start` selects the starting step in an embed. `text` sets the initial visibility of the how-to lines. `lang` selects the voice-command language. |
| `forceScale` | Display scale for force arrows. Supply the actual force separately in newtons for each arrow. |
| `models`, `draft` | Renderer-supplied model recipes and concept badge. Use the render stage to set the draft state. |

Call `list_part_models` for the current family list, parameter names, units, ranges and registered exact models. Standard family dimensions and citations live in `data/part-families.json`. Use `describe_part(ref)` on a model ID or `{"family":"oled_holder","params":{}}` to inspect the ports, bounding box, printable flag, LOD and provenance. `fetch_part_model(model_id=...)` describes and caches a registered model where applicable. A recipe’s `provenance.approximate` identifies assumptions.

Each part needs a unique `id`. Give it a human `label`, `qty` and either `{"shape":"model","model":"adafruit-326"}` or `{"shape":"model","family":"oled_holder","params":{}}`. Keep one instance per independently moving part. Use `group` to refer to several instances together, `badges` for sourced values, and `qty: 0` for visual markers such as an eye. `role` and `material` help infer checks. An unmated base or a part waiting to be fitted can have a staging `position` and `rotation`.

LOD 3 uses a manufacturer file. LOD 2 has real proportions, features and named ports. LOD 1 describes a silhouette and LOD 0 a block. Use at least LOD 2 for boards, displays, optics, motors and batteries. Seek the maker’s footprint, drawing or board file for a missing model and say exactly what remains approximate. Legacy `shape` primitives can have `size`, `color`, `text`, board `arrow` and `pads` with `name`, local 2D `at` and optional `size`. `get_assembly_guide_example` lists supported shapes and check icons.

## Place a part and wire a port

Use the names returned by `describe_part`. A port has a point, outward direction and kind (such as a pad, socket, hole, seat or face). Recipes also expose `top`, `bottom`, `left`, `right`, `front` and `back`. Confirm a board’s printed label, revision and electrical function against the sheet before wiring it. A face port can locate a housing, but cannot identify a pin.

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

The solver writes `poses` as a map from part ID to `{"position":[x,y,z],"quaternion":[x,y,z,w]}`. Poses persist from that step onward and animate from the prior pose. Author the joint with `mates` and let the solver produce these coordinates.

## Step fields

| Key | Shape and meaning |
|---|---|
| `title`, `do` | Make the heading an instruction such as “Fit the screen into its holder”. Write 2–5 short actions as strings or `{"text":"Find the **GND** pad.","color":"#242424"}`. Name the landmark, printed pad and the action (screw, slide, solder, plug). The viewer numbers the lines. |
| `add`, `remove`, `highlight` | Lists of part IDs or groups. Add at most four distinct parts per assembly action. Add/remove persist. Highlight draws attention for this step. |
| `mates`, `connect`, `poses` | Port mates, port-to-port wires and solver output as above. Each endpoint refers to an existing part and port. |
| `explode`, `fade` | Approach vector for the entry animation and opacity for earlier, unhighlighted parts. These are presentation settings. |
| `arrows` | List of `{at, dir, text, len?, color?}`. Point at a named port or landmark and identify its distinguishing end, notch or face. |
| `flip`, `wrong` | A flip is `{part, from:[x,y,z]}` in Euler degrees. A wrong-way ghost is `{part, rotation, offset?, text?, right?}` with ✓/✗ captions. Show an orientation cue wherever a part could go in backwards. The corner gizmo shows FRONT and UP. |
| `wires` | Legacy drawn paths `{points:[...],color}` with at least two points. Points can be `partId:port` or scene coordinates. Use `connect` for new electrical nets so they can be checked. |
| `spins`, `forces` | A spin is `{at:[x,y,z],dir:"cw"}` or `"ccw"`. A force is `{at:[x,y,z],dir:[x,y,z],newtons,label?,color?,labelColor?}`. Use a positive magnitude from the logged calculation, with its units and label visible. Set `forceScale` on the spec. |
| `callouts` | `{at,text,color?,lift?}`. Anchor to a part ID, a `partId:port` or a scene point. Match hardware markings. |
| `checks`, `physics` | `checks` is a list of `{icon,expect,bad?,ask?}`. Give an observable result or a sourced reading with conditions. Use `bad` for a failed check and `ask` for a confirmation. Use `physics: true` for a calculation-only step. |
| `bring`, `hideParts`, `kit` | Use `bring:[{label,qty?,color?,badges?}]` for things needed now, such as a tool. `hideParts` hides the box on a check-only view. `kit: true` identifies a parts-page step. |
| `camera`, `target` | Scene vectors for the step view. Show the side on which the user will work. |
| `say`, `more` | `say` overrides the spoken title, actions and warnings. `more` holds details, code, formulas and caveats. Aa hides the action lines while keeping the heading. The voice controls support next, back and repeat. |
| `why_topic`, `why` | Choose a topic from `list_explanations`. The renderer fills `why` with the plain reason, metaphor, mapping and works/fails explanations. |

## Review and display

Use `review_build` on the full spec, counted BOM and current project. Its checks cover `diagram_first`, `spec_valid`, `plain_language`, `assembly`, `models_lod`, `parts_gated` and `physics`. Read each check’s `detail` and `send_to`. For assembly, correct unknown ports/parts, conflicting mates, collisions, floating or unused parts and reused pins. Review warnings for unconnected boards, low detail and empty or overloaded steps. Repeat after each correction.

Fix jargon in headings and check chips. Use the exact pad text on the model and explain any unfamiliar term inside a `do` line. Only put numbers from sheets or tools on a callout. Report estimates with the tool’s label and state their assumptions in `more`. If physics is missing, run it. Reserve `allow_unchecked=True` for an explicitly requested unchecked draft with visible unchecked chips. Failed checks carry FAIL chips. Neither an unchecked render nor a waiver certifies a design.

Render the checked final guide with `stage="final"` when review is ready. `layout="embed"` supplies an HTML block (optional `height`) for an artifact or preview. `layout="page"` fills a browser window. Use `open_in_browser=True` in Codex and terminals. The output is one HTML file loading three.js in the browser. The viewer’s Print files button exports each printable model as one watertight STL in millimetres. Check fit-critical measurements against the exact part sheet and record any unknowns before printing or machining.

## Print clearances

Every receiving feature in a printed part uses `print_fit`. For locating seats and pockets use `close`, which adds 0.1 mm to the full dimension. For adjustment travel and ribbon, wire or cable relief use `loose`, which adds 1.0 mm. Screw through-holes add the close allowance to the standard clearance-hole diameter. The part's `fit_close` and `fit_loose` parameters can increase either allowance. The Parts list shows nominal and drawn dimensions for each printed part.

The printable recipe records entries such as `{"feature":"lens seat diameter","mates_with":"lens rim","nominal_mm":25,"fit":"close","drawn_mm":25.1,"ports":["lens_seat"]}`. The optional `ports` field associates entries with named inside mates. `review_build` routes missing or undersized fits to the model builder under `print_clearance`. `describe_part` exposes the fit list and a `dims` block of quantities with `value`, `unit`, `label` and `why`. For example, the rail exposes `net_width`, `net_height`, `free_span`, `slot_length` and `hole_diameter`. The link exposes `net_width`, `net_height`, `span` and `hole_diameter`.

## Replay physics

Use `replay_physics(checks_file, project="")` to recompute a list of checks and log each run in the project's ledger. The tool argument takes precedence over the file's `project`, with `default` used when both are empty. Give each run the same `args` as its normal tool and omit the per-run project. Supported tools are `physics_check`, `beam_bending`, `analyze_multirotor`, `gyroscopic_bearing_check` and `waive_physics_check`. The response has the project and a `rows` table of check, verdicts, label and error. A failed run returns its error and replay continues with the next run.

```json
{
  "schema": "sunday.physics-replay/v1",
  "project": "example-mount",
  "runs": [
    {
      "tool": "beam_bending",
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

`sheet` references resolve through `query_part_value` with its original confidence label and evidence. Include `condition` when the sheet offers multiple values at the same path. `part` references use a registered model ID and resolve through `describe_part`. On the CLI, use `python scripts/hardware_agent.py call replay_physics --args-file replay-args.json` with `{"checks_file":"my-project.checks.json"}` in the arguments file.
