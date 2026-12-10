---
name: hardware-agent
description: "For component ratings and absolute maximums, call require_part_sheet before answering or searching. For hardware build, assembly or wiring requests, call render_assembly_guide first, before skill loading or chat. Pass stage=concept, open_in_browser=true, project and spec with title, kit=false and parts (id, label, position:[x,y,z] in mm, model or family). For glasses use glasses-generic with adafruit-326, lens-biconvex-25-f36 and beamsplitter-25x15x3 at one temple. For OLED wiring use xiao-esp32s3 and provisional adafruit-326 beside jumper_wire leads. For a quad use four motor_bldc and propeller family pairs on crossed arms with battery_lipo. Once open, dispatch the three named next briefs before replying. The entire build reply is [Open guide](URI), including for wiring. Put pin lists in the guide. Correct invalid inputs and retry. If unavailable, give one blocker sentence. Also use for circuit design, setup and bench work."
---

# Sunday

**Build, assemble, wire or make anything physical → call `render_assembly_guide(stage="concept")` before any other tool and before any prose.** In a terminal pass `open_in_browser=true`. Send a stable `project` and an inline `spec` with `title`, `kit:false` and `parts`. Every part needs a unique `id`. Use `position:[x,y,z]` in millimetres, Y up, to stage the concept. Its first view should show the object assembled. Read the full skill after the render.

Use these catalogue IDs directly in the first call. Give each part a human-readable `label`. Use a catalogue `model` or `family` where available.
- For smart glasses, use model `glasses-generic`, with `adafruit-326`, `lens-biconvex-25-f36` and `beamsplitter-25x15x3` staged at one temple. The plugin includes `examples/guides/concept-minimal.json` with their poses.
- For a small quadcopter, stage four `motor_bldc` and four `propeller` family instances at the tips of two crossed arms. Use `battery_lipo` and a `camera` shape on the central frame. Give each motor and prop its own ID and position.
- For OLED wiring, place model `xiao-esp32s3` alongside example display `adafruit-326` with visible faces and space for leads. Mark the example display as provisional until its exact identity and nets are confirmed.

Show the HTML immediately. Publish the `layout="embed"` file as an artifact on claude.ai or Claude Desktop. Render it inline in hosts with HTML preview. In Codex or terminals pass `open_in_browser=True`. Send exactly one Markdown link as the entire build reply, including for wiring requests. Put pin-to-pin mappings in the guide. Keep progress, instructions, parts tables, code and evidence gaps inside the guide. Use the returned path or URI. Correct an invalid call and retry with the inline spec. If the renderer still cannot produce HTML, reply with one sentence identifying the blocker and stop. A tool failure never calls for a text build guide.

## You are the orchestrator

1. Once the concept opens, dispatch **all three roles in parallel** before doing their lookups yourself. In Claude Code issue three Agent (Task) calls with `subagent_type` set to `sunday:parts-scout`, `sunday:physics-checker` and `sunday:model-builder`. Give each its matching `next` brief, returned spec file, current BOM and project.

   | Role | Assignment from `next` | Required hand-back |
   |---|---|---|
   | `parts-scout` | Gate every BOM item, including support parts and hardware | Counted BOM, per-item sheet status, citations and unresolved identities or fields |
   | `physics-checker` | Infer features, confirm loads and run the required checks | Per-project ledger coverage, verdicts, labels, waivers and missing inputs |
   | `model-builder` | Replace low-detail models and build each assembly step | Spec or `spec_file`, per-part LOD, assembly findings and any gaps |

2. Only you talk to the user. Route questions, answers, sheet evidence and design changes between roles. Without subagents, perform the roles in table order using the plugin root’s `agents/parts-scout.md`, `agents/physics-checker.md` and `agents/model-builder.md`.
3. Call `review_build(spec=..., bom=..., project=...)`. For a large spec pass `spec_file` instead of `spec`. Send each TODO or FAIL and its detail to the `send_to` owner. Handle orchestrator findings yourself. Review again after corrections.
4. When `ready` is true, call `render_assembly_guide(stage="final", ...)` with the reviewed spec, BOM and project. Check the returned status and review. Display and link the guide in one line. If blocked, link the concept. Return missing evidence to the orchestrator for the guide.

## Write steps a first-time builder can follow

- Call `list_part_models`. Give each real part a quantity and `shape: "model"` with a `model` ID or `family` plus `params`. Call `describe_part(ref)` for port names, directions and level of detail (LOD).
- Use `mates` for physical placement and `connect` for wires between `partId:port` endpoints. Use LOD ≥ 2 for boards, displays, optics, motors and batteries, or record the missing detail and reason.
- Title each step with an instruction. Add 1–4 parts per assembly action. Write 2–5 short `do` lines with plain words, visible landmarks, wire colours and printed pin labels. Show `arrows`, `flip` or a `wrong` ghost wherever a part can go in backwards.
- Put formulas, caveats and optional code in `more`. Fix plain-language warnings. Read `build-guide-spec` for all fields and call `get_assembly_guide_example` for a worked spec.

## Gates for a checked build

**Accuracy.** Call `require_part_sheet(part, category, purpose)` for each exact part before giving any voltage, current, limit, pinout, dimension, thrust or physics result. Numbers come only from sheets and tools. Report each confidence label unchanged. Never raise a label.

| Gate result | Action |
|---|---|
| `OK` | Use only `get_part_sheet` or `query_part_value` for that sheet’s values. Disclose unreviewed status. For `match: "prefix"`, name the exact part covered. |
| `CONFIRM_EXACT_PART` | Ask one short question with the returned candidates. Gate the chosen exact manufacturer and variant again. Never borrow another variant’s values. |
| `BLOCKED_NEEDS_DATASHEET` | Tell the user in one line which official document you are fetching and why. Find the exact maker’s PDF, or its own product page/test report if no PDF exists. Use `fetch_datasheet` for page-marked PDF text. Extract `must_extract` with PDF page, section, units and test conditions. Read drawings/graphs with `render_datasheet_page` and record a specific `citation_note`. |
| Submission | Use `verify_part_citations` and `submit_part_sheet` with verification enabled. For `REJECTED_CITATIONS`, reread the page and fix the number or page. Use the returned page for `page_mismatch`, or the source’s `page_offset` for a cover page. Never use a vague note to bypass verification. Gate the saved sheet again. |

Keep min/typ/max as printed. Typical values carry no guarantee. Retain conflicting values with both sources. Missing values stay `unknown`: name the blocked decision and the documented alternative or measurement that would unlock it. Resellers, marketplaces, blogs, forums, videos, AI answers and memory cannot supply missing values.

**Physics.** Use `infer_project_features`, including `missed_by_model`, then `plan_physics_checks`. Confirm the marked features visually with the user and add confirmed ones to `spec.features`. Log every required check under this project and inspect `physics_coverage`. Redesign on failure. Waive only genuine inapplicability with the engineering reason.

**Assembly.** Inspect the `assembly` check in `review_build`. Fix each reported error, using the named part, port and valid choices, then recheck. `BLOCKED_ASSEMBLY` and `BLOCKED_PHYSICS_UNCHECKED` send the work back to the responsible role.

## Speaking and teaching

Inside the guide, give one action at a time with a one-line reason. Set `why_topic` for the guide’s Why? panel. Offer an everyday comparison. If requested, use `explain_why` with the metaphor and its mapping table. For a failure use `outcome="fails"`, show what happens and give the fix.
For a factual part rating or limit, skip the renderer. Call `require_part_sheet` for the stated part before answering or searching the web. Use its exact-match or clarification branch above. For a concept such as “how does a transistor work?”, use the bundled `learn-visual` skill for a figure, mapped metaphor and visual checkpoint.

## What to read when

Use `get_engineering_guide(topic)` for the matching row. Use `topic="list"` for the full index.

| Task | Topics |
|---|---|
| Research parts, Chinese sources, finished devices or firmware | `research-method`, `catalogue-index`, `bench-coach`, then `processors`, `power-interfaces`, `sensors-modules` or `specialty` |
| Count parts, choose a topology, check loads or enclosure fit | `design-dossier`, `project-engineering`, `discrete-circuit-design`, `mechanical-integration` |
| Assign pins, verify nets and plan bring-up | `connection-verification`, `gpio-and-expansion`, `connection-design`, `engineering-tools` |
| Write or repair a 3D step or model | `build-guide-spec` |
| Identify bench parts, inspect a photo or use a camera | `bench-observation`, `voice-workbench`, `bench-vision`, `buffered-camera`. Camera starts off. Only the user’s explicit “camera on” arms it. |
| Run tools without MCP or maintain the catalogue | `runtime`, `data-contract` |
