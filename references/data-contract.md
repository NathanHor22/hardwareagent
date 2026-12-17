# Data contract

## Component catalogue files

`data/*.json` files containing `components` are loaded as catalogue documents. Metadata, taxonomy, source directory and build architectures live in separate files without a `components` key. The CLI `validate` checks all component documents and cross-file IDs before retrieval.

Each catalogue has `schema_version: 1`, `domain`, `reviewed_on` (ISO date), nonempty `components`, and optional `connection_patterns`. Each component stores:

- `id`: stable lowercase hyphenated identifier. Unique across the package.
- `name`, `manufacturer`, `entity_type`: one of `exact_part`, `family`, `module`, `development_board`. A root chip identifier can still require a package/flash/temperature ordering suffix; describe that in `package_notes`.
- `category`, `description`, `aliases`, `ecosystem_tags`, `interfaces`.
- `specs`: source-supported selection facts. Store unknowns as omitted fields, not guessed values. Current values are human-readable strings; calculations must extract and verify the necessary numerical contract.
- `package_notes`: package, suffix and board identity caveats.
- `sourcing`: `channels`, `search_terms`, `availability`, `checked_on`. Seed availability is `not_checked` with a null check date.
- `connections`: `summary`, `required_external_parts`, `pitfalls`, `pinout_status: datasheet_required`. This schema intentionally contains no physical pin-to-pad mapping.
- `sources`: nonempty source objects with `url`, `title`, `kind`, `accessed_on`, and `supports` (which claims the source supports). Optional `retrieval_status`, revision/page and notes can preserve access limitations.
- `evidence_level`: `manufacturer_documented` or `supplier_documented`, describing origin rather than complete design verification.
- `identification`: `visible_clues`, `ambiguities`, `requires_confirmation: true`. These are candidate-match aids, not unique visual signatures.

All shipped records include `source.retrieval_status`: `page_read`, `supplier_listing_read`, `document_text_read`, `document_excerpt_read`, `search_index_only`, or `blocked`. The last two must not be presented as inspected full datasheets. A read/excerpt state establishes access to relevant source material, not validation of every sentence, all pin mappings or an assembled circuit. Preserve this field in future imports even though the validator also accepts older schema-1 records without it.

In v0.6, a supplied retrieval state must be one of those values. Missing legacy states are surfaced as not recorded. `evidence_summary` distinguishes source origin, access status and the specific claims independently rechecked in `catalog-audit.json`; it never certifies the whole record. The audit covers all original records structurally and a finite primary-source sample factually. Search results include these qualifications.

## Finished devices in v0.6

Optional `finished_device` records add `identity` (model, SKU where known, revision scope), documented capabilities, variant checks, firmware compatibility/preservation, non-destructive `first_use`, Windows `programming`, interface limitations, synthesized project recipes and unresolved facts. Store `verification_status: documentation_reviewed_not_hardware_tested` and a real `reviewed_on` date.

`claim_checks` link each checked claim to registered component source URLs, an ISO `checked_on` date and `supported`, `unresolved` or `inferred` status. Supported means the recorded source supports that claim; it is not independent physical testing. Guides expose the access status for each claim's sources, including indexed-only evidence. Recipe steps are labelled `engineering_synthesis_not_physically_tested`. Unknown SKU, pin mapping or installed firmware remains unknown; a similar enclosure or controller is insufficient.

Use the CLI completed-device search for candidates and the CLI completed-device guide for overview, identify, first_use, programming, firmware, interfaces or projects sections. A finished-device guide is distinct from an exact GPIO allocation profile. Product-name words appearing in exclusion notes can affect lexical ranking; read variant restrictions before selecting any result.

Patterns store `id`, `title`, `applies_to` (existing component IDs), `prerequisites`, `connections` (`from`, `to`, `note`), `checks`, `pitfalls`, and source objects. These are conditional logical templates. Exact physical endpoints and all support requirements must be resolved before use.

Add a reviewed JSON document with:

```text
python scripts/hardware_agent.py import <reviewed-file.json> --name <unique-slug>
python scripts/hardware_agent.py validate
```

Import rejects malformed documents, duplicate IDs, unknown pattern references and overwrite attempts. It does not verify that a URL contains the asserted claim. Updates to existing records require editing/reviewing that source file, followed by validation; the tool never silently overwrites a known device.

## Bench and project state

State lives at `HARDWARE_AGENT_STATE` if set, otherwise `<current-working-directory>/work/hardware-agent-state`. Set an absolute directory shared by your desired chats when persistent cross-project bench inventory is useful. No state directory is created by read-only searches.

`my_parts/observe` accepts:

```json
{
  "description": "Small board with shielded radio and two rows of headers",
  "text_markings": ["partial marking only"],
  "candidate_component_ids": [],
  "evidence_refs": ["local-photo-reference-or-purchase-link"],
  "notes": "Rear pins and revision not visible"
}
```

It returns an observation ID with `status: unconfirmed`. Caller-supplied confidence or status cannot promote it to inventory. Actual confirmation uses that ID, a valid component ID, quantity and `confirmation_note`. The model must obtain real user confirmation/evidence before invoking it; the storage layer cannot authenticate whether a model's statement accurately represents a user. Confirmed identity is still `electrically_untested`. Retrying the same confirmation does not double-count stock.

`my_parts/save_note` requires a lowercase `project_id` and a `project` object containing `requirements`. Useful fields include `component_ids`, `decisions`, `connection_plan`, `source_refs`, `firmware`, `measurements`, `unresolved`, and `next_step`. New revisions are appended, preserving previous decisions. Project files are JSON; attached binaries stay in ordinary local files referenced by path. Do not put credentials in project notes.

Bench updates use an OS-released cross-process lock around the full read/modify/write transaction and atomic file replacement. Writers wait for a bounded interval and report a busy state rather than overwriting a concurrent update. Project revisions use separate unique files. Share an absolute state directory across local chats when desired; this is not a network or multi-user database.

## Project stages

`my_parts/stage` keeps one `sunday.project/v2` record per project at `<state>/projects/<name>-<hash>.stage.json`. It is separate from the notes saved by `my_parts/save_note`. The stages run in order: `prove`, `inside`, `casing`, `pcb`. A project without a record is at `prove`.

| Field | Holds |
|---|---|
| `stage`, `path` | The open stage, and `breadboard`, `perfboard` or empty |
| `guides.<stage>` | Status and tests of the last final guide shown in that stage, and the result of each test |
| `history` | Each stage or path change with its time and the user's words |

Pass `project` with one change at a time: `path`; `test`, `result` (`pass` or `fail`) and `observed`; or `stage` and `user_said`. With only `project` it reads the record. Every call returns the stage gate.

The gate passes when the stage's final guide has no open checks and every test in it has passed. A result is kept with the test's wording, so changing the wording asks for the test again. Changing `path` clears the `prove` tests. Moving forward needs a passed gate and the user's words. Moving back is always allowed. The storage layer cannot tell whether the model reported the user truthfully.

One limit: the gate does not notice a wiring change that leaves the test wording alone. The `casing` gate also needs a passing, current casing readback, and the `pcb` gate needs the board's checks, KiCad's ERC and DRC, the board readback and the refitted casing (see [Custom circuit boards](#custom-circuit-boards)).

## Buying parts

Buy specs ship in `data/buy-specs/<id>.json` as `sunday.buy-spec/v1`. Each has search terms per shop, `must_match` facts, things to `avoid`, `photo_clues` and `spares`. A fact is `sourced`, with a `source_url`, or a `project` choice. Nobody has bought from these specs yet. Confirmed inventory may use a buy-spec ID for plain parts such as a breadboard.

Two records sit beside the project's stage record. `<name>-<hash>.buy-list.json` (`sunday.buy-list/v1`) holds each line with `needed`, `owned`, `to_buy` and its spec. `<name>-<hash>.cart-plan.json` (`sunday.cart-plan/v1`) holds the prices seen, chosen listings, the user's cap if they set one, and the last cart check. Any change to the list or plan clears the cart check.

The estimate adds the middle price seen for each line. The cap is that estimate plus 20% unless the user names one. `check_build/cart_check` adds 10% import tax to rows marked `imported` without `tax_included`. It does not include shipping. It judges what the agent reports and cannot open the shop itself.

## Perfboard plans

`plan_wiring/perfboard` returns `sunday.perfboard-plan/v1`. It saves nothing. The board is double sided with a pad round every hole and a 2.54 mm pitch, which is a project choice. Columns are letters from the left and rows are numbers from the front, so A1 is the front left hole.

| Input | Holds |
|---|---|
| `board` | `5x7` (18 × 24 holes, from Adafruit 4786) or `7x9` (26 × 31 holes, from ElectroPeak). Each count is from one listing. |
| `holes` | `[columns, rows]` the user counted. Replaces the listing's count. |
| `parts` | `id`, `label` and either `footprint: esp32-s3-devkitc-1` (from Espressif's v1.1 drawing) or `rows` of pin names with `row_spacing`, `pin_spacing`, `body` `[left, right, front, back]` in holes, `edge`, `height_mm` and `source`. `null` in a row is a gap. |
| `nets` | `{name, pins: ["part:pin", ...]}` or a plain list of pins. A pin may be in one net only. |
| `fixed`, `keep_out` | `{part: {at: "B3", turn: 0/90/180/270}}` for the first pin, and hole ranges such as `A1:C4` that stay empty. |

`status` is `PLANNED` or `DOES_NOT_FIT`. A plan that does not fit lists `unplaced` and names the bigger board in `try_board`. Bad input, such as an unknown pin or a fixed part off the board, is an error.

| Output | Holds |
|---|---|
| `board` | Size, hole count, pitch, and the source and confidence of each |
| `placements` | Each part's first pin, turn, covered holes (past the edge when a part hangs over it), pin holes and footprint source |
| `connections` | Each link of each net. A `bridge` joins two next-door pins. A `wire` names its two holes. Each wire end sits beside its pin and is bridged to it, unless no pad is free. Wire `length_mm` is `ESTIMATED`. |
| `order`, `order_rule` | Parts with a known height go first, shortest first. Then the rest, fewest pins first. Then bridges, wires and meter checks before power. |
| `unknowns` | Each number the caller still has to confirm |
| `guide` | `title`, `parts` in mm with the board as `schematic_perfboard`, draft `steps`, `tools` and `safety_refs` (`short_step`, `polarity_step`, `power_step`) |

Every soldering step carries a warning. The last steps test every connection with a meter, check for shorts, check polarity and apply power. They carry the tests `perfboard-connections`, `perfboard-no-short` and `perfboard-power`.

## Design briefs

`calculate/brief` saves `sunday.design-brief/v1` at `<state>/projects/<project>-<hash>.design-brief.json` and the box's STL files under `<state>/prints/<project>-<hash>/`. Both stay outside Git. `validate` reports a damaged saved brief, and reading one is refused.

| Input | Holds |
|---|---|
| `parts` | `id`, `label`, `size` `{x, y, z}` and an optional `look` (a guide part drawing). Each size is `{measurement: key}`, `{sheet, path}` or `{caller: mm, why, tolerance?}`. A bare number is refused. `box` and `lid` are reserved ids. |
| `arrange` | `{axis: x or z, order: [part ids]}`. Parts sit side by side along that axis, on the floor. There is no automatic packing. |
| `keep_outs` | `{id, part, side: left, right, front, back or top, depth, why, no_metal}`. The depth is a size reference. |
| `openings` | `{id, kind: port or grille, part, face: left, right, front, back or lid, label}`. A port has `u`, `v` (the centre on the part, in the face's axes), `width` and `height` of the plug. A grille has `diameter`. |
| `box` | Optional `wall`, `floor`, `lid_thickness`, `fit` (`loose`, the default, or `close`), `play_limits` `{x, y, z}` and `material`. |

x runs left to right, y up from the inside floor and z front to back. The datums are the inside faces of the walls, the floor top and the lid underside.

| Output | Holds |
|---|---|
| `status` | `READY`, `NEEDS_MEASUREMENTS` or `BLOCKED`. It is never `READY` while `needs` or `problems` has a row. |
| `items` | `id`, `kind` (`input`, `position`, `drawn`, `choice` or `derived`), `what`, `value`, `min`, `max`, `unit`, `source` and `confidence`. Drawn sizes also give `printed_min`, `printed_max` and `conditions`. Most items say in `measure` where to check them on the print. An unmeasured input has value null and is `UNKNOWN`. |
| `needs` | `key`, `what` to measure, the `tool` and what it is `for`. Save each with `my_parts/measure`. |
| `fits` | One fit-solver result per cavity axis and per port width and height, then the enclosure generator's own fit rows. |
| `clearances`, `printer`, `before_printing` | Why each fit was chosen. Which printer profile was used. With no saved profile, the default is labelled `ESTIMATED` and the calibration coupon is listed first. |
| `placements`, `datums`, `openings`, `keep_outs`, `open` | Where each part sits and how far it can slide. Each opening's drawn size and slots. Notes the user must act on. |
| `enclosure`, `lid` | The generator parameters for the box and lid, and the slide-lid rail check. |
| `print_files`, `mesh_check` | The written STL files, and probe lines through them that confirm the cavity and each opening. `not_measured` lists what the check does not cover. |
| `guide` | Draft `inside` steps: print, set each part in, push each side plug through its opening, slide the lid on. The tests are `box-inside`, `fit-<part>`, `opening-<id>` and `lid-closes`. |

## Readback and change records

`check_build/readback` saves `sunday.readback/v1` at `<state>/projects/<project>-<hash>.readback-<target>.json`. The target is `box` for STL files and `pcb-<part>` for a board file. Change records `sunday.record/v1` go to `<state>/records/<project>-<hash>/<check>.json`, one per check, newest only. All of it stays outside Git. `validate` reports damaged files, and reading one is refused.

| Input | Holds |
|---|---|
| `project` | The project with a `READY` design brief. |
| `file`, `lid_file` | Optional. A binary STL box as printed: floor on the bed, Z up, millimetres, x left to right. The lid STL is printed top face down. With neither, Sunday's own `box.stl` and `lid.stl` are read. |
| `file`, `part` | A `.kicad_pcb` file and the brief part it is. KiCad x runs along the brief's x and KiCad y along z. |

| Report field | Holds |
|---|---|
| `status` | `PASS` or `FAIL`. `FAIL` when any row fails or nothing could be measured. |
| `items` | One row per brief item, in the brief's order, then the `gap.<part>.<side>` rows and `mesh.box` and `mesh.lid`. Each row has `id`, `what`, `value`, `min`, `max`, `unit`, `status` (`PASS`, `FAIL` or `NOT_MEASURED`), `reason`, `how`, `confidence` (`CALCULATED`: read from the drawn file, not a print) and `limit_confidence` (the brief item's label). A `NOT_MEASURED` row has no value. |
| `failures` | Each failing row in words, with how far it is off. |
| `not_measured`, `counts` | What the file cannot show. How many rows passed, failed or were not measured. |
| `frame`, `files`, `stage`, `mesh` | How the file was placed, the inside size found, each file's path and SHA-256, the project's stage when it ran, and the mesh topology. |
| `kicad`, `holes` | For a board file: its format version, `generator_version`, the KiCad major version and whether that version has been tried (9 and 10). Mounting holes from the outline's top-left corner. An opening whose position the brief takes from the board (`{"pcb": "J1.x"}`) is compared with that part's courtyard centre. |

Limits: a cavity size must lie between the brief item's `min` and `max`. A wall, floor, lid or groove may be thicker than the brief, never thinner. A port opening must be at least its drawn size's `min`; its centre may move only as far as it is wider than that. A grille's centre must lie where the part's centre can be, with the brief's slot count. A gap must be at least the keep-out depth on that side, or 0 elsewhere. Readings allow 0.02 mm for the file's 32-bit floats.

| Record field | Holds |
|---|---|
| `check` | `pcb_export`, `pcb_checks`, `kicad_checks`, `fab_files`, `brief`, `box_stl`, `mesh_check`, `casing_export`, `readback-box`, `readback-casing` or `readback-pcb-<part>`. |
| `inputs`, `outputs` | `{name, kind, sha256, from?}`. `kind` is `file` (with `path`), `brief`, `brief_part` (with `key`), `measurement` (with `key`) or `printer_profile`. `from` names the check that wrote it. A missing file or measurement has `sha256` null. |
| `tools` | `sunday` version and `kicad`: the board file's version for a board readback, KiCad's version (or `not run: NOT_RUN`) for `kicad_checks`, else null. A casing export adds `build123d`, `ocp` and `python`. |
| `at` | When it ran. |

`check_build/impact` returns each check as `CURRENT` or `STALE` with `why`, and `next`, the calls to make again. A check is stale when an input or output hash changed. When a check's own inputs changed, every check that used its outputs is stale too.

## Custom casings

`calculate/casing` runs a build123d script in the optional CAD runtime. The runtime is a separate Python environment at `SUNDAY_CAD_RUNTIME`, else `<plugin data>/cad-runtime`, else `~/.sunday/cad-runtime`, never inside a Git checkout. `install.json` there says `PREPARING`, `READY` (with the build123d, OCP and Python versions and the SHA-256 of `requirements-cad.txt`) or `FAILED` (with a plain reason); `install.log` keeps the details.

The script gets one read-only object, `sunday` (`sunday.casing-params/v1`), built from the saved `READY` brief. Every number keeps the brief item's `id`, `value`, `min`, `max` and `confidence`.

| Field | Holds |
|---|---|
| `frame` | Millimetres; x left to right, y up from the inside floor, z front to back; origin at the middle of the inside floor. Draw `box` and `lid` (closed) here. |
| `cavity`, `inside` | `cavity.x`, `cavity.y` and `cavity.z`, and the inside faces as coordinates. |
| `walls` | `casing.wall`, `casing.floor` and `casing.lid`: the thinnest Sunday accepts, three nozzle widths from the printer profile. |
| `openings` | By id: `face`, `kind`, `u_axis`, `v_axis`, `normal_axis`, `centre` on the inside face, `u`, `v`, and `width` and `height` for a port or `slots`, `slot_width` and `slot_pitch` for a grille. |
| `parts`, `keep_outs`, `lid` | Each part's measured size, lowest corner and centre where the brief draws it; each keep-out's depth; the lid's underside height. |

The script sets `box` and may set `lid`. Sunday turns them as it turns its own box (floor down) and lid (top face down), rests each on Z = 0 and writes `casing-box.stl`, `casing-lid.stl`, `casing-box.step` and `casing-lid.step`, with the script as `casing.py`, in `<state>/prints/<project>-<hash>/casing/`. `sunday.casing/v1` at `<state>/projects/<project>-<hash>.casing.json` keeps the run: `status`, `script_sha256`, `files`, `lifts` (how far each print was raised to rest on the bed, used to put the lid back where it was drawn), `versions` and `warnings`.

The readback target is `casing`, saved as `.readback-casing.json`. Sunday's slide-lid rows (`box.wall`, `box.floor`, `box.lid_thickness`, `box.groove_depth`, `lid.rail_bearing`) are `NOT_MEASURED` there. Extra rows: `casing.wall`, `casing.floor`, `casing.lid` and `casing.corners` (45 degree lines out from the inside corners) against the `walls` minimum; `casing.lid_clash` (the closed lid may not run into the box) and `casing.lid_rest` (it must rest on it); and `casing.lid_hold`, `casing.outside`, always `NOT_MEASURED`. `cavity.y` is the drawn lid's underside. The `casing_export` change record lists the script and brief as inputs and the four files as outputs, with `tools.build123d`, `tools.ocp` and `tools.python`. The casing stage gate needs `readback-casing` passed at the `casing` stage and current; a `box` readback never counts.

## Custom circuit boards

`plan_wiring/schematic` saves `sunday.pcb-export/v1` at `<state>/boards/<project>-<hash>/export.json`, beside the files it writes there: `wiring-plan.json`, `sunday-board.kicad_pro`, `.kicad_sch` and `.kicad_pcb`, `own-checks.json`, `kicad-checks.json`, `fab-order.json`, and with KiCad `gerbers/`, `drill/` and `sunday-board-fab.zip`. All of it stays outside Git. The same plan writes the same files: identifiers are UUIDs made from the project name and each item.

| Field | Holds |
|---|---|
| `status` | `EXPORTED`, or `BLOCKED` when a part has no source (then `files` is empty). |
| `blocking`, `not_covered`, `notes` | Parts with no contract, land pattern or sheet, and why. Batteries and mains parts left off the board. Pin notes, such as the exposed pad and pin 17. |
| `routing` | `routed` (net names), `unrouted` (net name to the pads not reached), `passes`, `tracks`, `vias`. |
| `checks` | Sunday's own checks, each `PASS` or `FAIL` with what it found: `nets_present`, `pads_connected`, `no_shorts`, `fab_limits` (with each limit's words, URL and read date), `outline_closed`, `parts_inside` (courtyards inside the outline, none overlapping), `keepouts`. `measured` gives the narrowest track, closest copper, closest copper to the edge and thinnest ring. |
| `kicad` | `status` `PASS`, `FAIL`, `NOT_RUN` or `ERROR`, the KiCad `version`, `erc` and `drc` (errors, warnings, exit code, report path and up to 40 findings) and `reason`. `PASS` means no error-severity item, no unconnected item and no schematic difference. |
| `fab_files` | `status`, the zip and its files, or why not. |
| `outline`, `components` | Board width and depth in mm, and each part's position from the board's left and front edges with its source. KiCad x is the brief's x; KiCad y runs from the front (the module's antenna end) to the back. |
| `rules`, `fab_limits` | Sunday's board rules and the fab page they were checked against. |

A part is `{ref, part}` (a pin contract; the module's outline and antenna keep-out are Sunday's readings, `ESTIMATED`), `{ref, kind, package, value, why}` (0805 land pattern from Würth's data sheet, page 1) or `{ref, sheet, edge}` (a Würth header: pitch and hole from its sheet, pads 0.3 mm ring each side). A net needs two pins on the board. A pin name shared by several pins means all of them, so `U1:GND` joins pins 1, 40 and 41 to 49. On the ESP32-S3-WROOM-1 contract pins 41 to 49 are CERN's nine squares of the datasheet's exposed ground pad and must be on one net. `ADC1_CH2` is refused because CERN names both pin 15 and pin 17 with it; pin 17 is IO9, whose datasheet function is ADC1_CH8.

Sunday's board rules: 0.25 mm signal and 0.4 mm power tracks, 0.2 mm clearance, 0.6/0.3 mm vias, 0.5 mm from the edge, 1.6 mm FR-4. The KiCad project's minimum rules are JLCPCB's stated limits from `data/pcb/jlcpcb-2layer.json` (`sunday.fab-limits/v1`: each limit with the page's words, the URL and the date read).

`sunday.fab-order/v1` (`fab-order.json`) has `status` (`READY` only when Sunday's checks and KiCad's passed and the zip exists), `why_not`, `board`, `quantity`, `files`, `limits_used` with their source, `enter` (what to type on the order page), and `stop`: the agent never orders or pays. `check_build/fab_check` returns `status`, one row per field (`expected`, `read_back`, `PASS`, `FAIL` or `MISSING`), `problems` and `never`. It fails if the page says anything was submitted or paid.

A brief size or position may be `{"pcb": "x"}`, `{"pcb": "z"}`, `{"pcb": "REF.x"}` or `{"pcb": "REF.z"}`: read back from the exported board file, `CALCULATED`, ±0.2 mm (the fab's outline tolerance, with its source). The brief's change record then lists the board file, `from` `pcb_export`. A board readback compares the outline with the brief part and each opening whose position comes from the board with that part's courtyard centre.

Change records: `pcb_export` (the wiring plan in, the three KiCad files out), `pcb_checks`, `kicad_checks` (`tools.kicad` is the KiCad version, or `not run: NOT_RUN`) and `fab_files`. The `pcb` stage gate needs the export at the `pcb` stage, Sunday's checks passed, no unrouted net, KiCad's ERC and DRC passed, those records current, a brief part sized from the board, `readback-pcb-<part>` passed at the `pcb` stage and current, and `readback-casing` passed at the `pcb` stage and current.

## Pin contracts

Contracts ship in `data/pin-contracts/<id>.json` as `sunday.pin-contract/v1`. `scripts/import_pin_contracts.py` makes them offline from a git checkout of the [CERN KiCad Libraries](https://gitlab.com/ohwr/cern-kicad-libs). The plugin only reads the JSON.

```text
git clone https://gitlab.com/ohwr/cern-kicad-libs.git <checkout>
git -C <checkout> checkout <hash>
python scripts/import_pin_contracts.py <checkout> --commit <hash> --part "ESP32-S3-WROOM-1U-N4=espressif-esp32-s3-wroom-1u@espressif-esp32-s3-wroom-1"
python scripts/hardware_agent.py validate
```

`--part` takes a `Part Number Nocolon` from `CERN.sqlite`, the contract id and, after `@`, Sunday's sheet id. The importer refuses a part when the checkout is not at the commit, a file differs from the commit, a symbol pin has no pad, a numbered pad has no pin, or one pin number has two names.

| Field | Holds |
|---|---|
| `part_number`, `manufacturer`, `package` | From the database row. `package` is its `Case` column. |
| `symbol`, `footprint`, `sheet` | Library names, and Sunday's sheet id if there is one |
| `pins` | `number`, `name`, `electrical_type` (KiCad's), `unit`, `hidden`, `pads` (how many pads carry it), `stacked_symbol_pins` |
| `pads` | `number` (empty for a pad with no pin), `type`, `shape`, `at` [x, y], `rotation`, `size` [w, h], `drill`. Millimetres in the footprint's own frame, top view, y down. |
| `library_fields`, `notes` | Database columns kept as written, and shared or unnumbered pads |
| `source` | Library, repository, `commit`, `licence`, `licence_file`, each file's `path`, `name` and `git_blob`, `imported_on`, `importer` and the licence `notice` |
| `review.status` | `imported` for shipped contracts, `submitted_unreviewed` for private ones |

Shipped contracts must carry a licence Sunday can pass on under MIT. Today that is only `CERN-OHL-P-2.0`. CC-BY-SA library data is not shipped. See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

`data/pin-contracts/maker-tables/<id>.json` (`sunday.maker-pin-table/v1`) holds a maker's pin table transcribed from the datasheet, with the PDF's SHA-256 and a page for every row. It says which part numbers it covers, the pin count, the exposed pad drawing and the land pattern dimensions. It is only used to check contracts.

`find_part/pins` returns `status` (`FOUND`, `CHOOSE` or `NOT_FOUND`), `match` (`exact`, `same_pinout` when the maker's table covers both parts, or `sheet`), the contract, `datasheet_check`, `sheet_check` and `warnings`. Each check lists `matched`, `differed` and what was `not_compared`. A contract name agrees with the maker's when it is the maker's name, alone or joined by `/` to functions the maker lists for that pin. Pin types are compared as P = `power_in` or `power_out`, I = `input`, I/O/T = `bidirectional` or `tri_state`. That pairing is Sunday's reading.

`add_part/pin_contract` validates a contract and saves it to `<state>/pin-contracts/<id>.json`. It never writes to `data/`. It cannot reuse a shipped id.

## Engineering layer in v0.2

`circuit-blocks.json` stores complete logical topologies with required/conditional part quantities and roles, net endpoints, equations, worked assumptions, checks, failure modes and source records. `board-profiles.json` stores exact board revisions, physical header positions, capabilities, bus-function routes, resource reservations and PWM sharing. `engineering-checklists.json` stores scoped evidence requirements for project stages.

The pin allocator evaluates those recorded profiles, including named peripheral instances and their reservations. It does not infer a new board layout, driver support or electrical compatibility. `circuit-blocks.json` still uses logical component terminals; board profiles establish only the dev-board header map. A final assembly plan must resolve both ends of each connection and conditional support networks.

Project revisions now include a locked monotonic `revision_sequence`, so equal-resolution or backwards system timestamps do not change which revision is latest. Existing timestamp-only revisions remain readable.

## Exact component wiring contracts still to add

Pin contracts above give pin-to-pad mappings for a few exact parts. Add the rest only as a separate evidence-bearing contract for the exact ordering code, package, module/board revision and drawing view. It should identify supply pins, pin direction/type, voltage domains, pin multiplexing, support networks and the applicable document page/figure. A future EasyEDA adapter can convert that contract into symbols, nets and pad mappings, then read the result back for comparison. The current board profiles provide specific dev-board header mappings; exact component-pad/CAD mappings and EasyEDA control are not implemented.

## Camera evidence in v0.3

Camera JPEGs and JSON metadata live under `<state>/camera`, outside inventory observations. Generated capture IDs select only registered files, with size/dimension/hash checks and original capture time. Metadata records the delivered resolution, requested resolution, backend, advisory quality measurements and provenance. Capture time is the host's UTC time after a successful frame read, not an independently measured sensor exposure timestamp.

Crops reference parent/root capture IDs and retain the original capture time; derivation time does not imply a new observation. `is_live=false` applies to every saved image. Camera snapshots and quality scores do not confirm identity, electrical state or wiring. `my_parts/observe.evidence_refs` can reference image/capture IDs, but observations remain unconfirmed until the existing confirmation workflow is satisfied.

The MCP camera tools return image content as well as metadata. The dependency-free CLI returns metadata; its host must actually open the image before claiming to have inspected it. Native voice and image reasoning belong to the chat host, not the local Python catalogue.

## Bench sessions in v0.4

Generated session IDs select JSON records under `<state>/bench-sessions`. They store phase, selected camera, optional project slug, creation/activity time, idle timeout and monotonic mode version. The OS-released bench lock serializes changes across writers; atomic replacement prevents partial records. Sessions are isolated by ID and are never adopted as a global/current session on startup.

Expiry is computed on reads and does not run a timer. Inactive/stopped/expired phases cannot authorize an inspection. Status reads do not refresh activity; an explicit mode choice or inspection attempt does. The host retains the session ID in its conversation. Locks protect state, not physical camera ownership or already-running capture. The controller does not perform image understanding, keyword detection or background monitoring.

## Camera consent in v0.5

Session records add a monotonic privacy_version and an expiry-revocation marker. The actual grant map is in-memory per running controller; consent is never restored from JSON. Each grant binds session ID to the current privacy version. Explicit off, inactive phase transitions, selected-device changes and expiry revoke earlier versions. On/off also advance the mode version so an in-flight frame cannot be treated as a new authorized result after off/on.

The command interface checks exact normalized camera on/off syntax. It cannot independently verify who spoke or whether the model faithfully represented human intent. The native host must preserve that boundary. Public probe/capture wrappers require authorized session IDs even when the adapter environment flag is set. Stored image/crop retrieval remains possible after off because it opens no camera and does not revoke already-shared pixels.
