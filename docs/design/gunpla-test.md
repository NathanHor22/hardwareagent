# Test case: guided Gunpla build (no arms)

Status: draft for review · 2026-12-03 · companion to [system-design.md](system-design.md) and [tech-stack.md](tech-stack.md)

**Goal.** Using only the ESP-Mosaico (camera, mic, speaker, screen) plus the PC hub, Sunday guides a person through building a Gundam plastic model kit hands-free. It tells them what to do next and catches mistakes.

**Why this test.**
- A model kit has a fixed ground truth: the instruction manual.
- Mistakes are well defined: wrong part, mirrored part, wrong orientation, skipped step.
- It has no electrical checks, so it stresses the hardest part of the system: **seeing and judging with a limited camera**.
- Everything it proves (understanding instructions, tracking steps, identifying parts, checking work, recovering from errors) carries straight over to electronics builds and, later, to the arms.

Suggested kit: an **Entry Grade (EG)** or **HG 1/144** kit. EG kits snap off the runners without nippers and have fewer parts. That's ideal for the first run.

---

## 1. Top-down breakdown

```
L0  Mission ─ guide a build hands-free and catch mistakes
L1  User journey ─ set up → load manual → check parts → step loop → finish
L2  Capabilities ─ C1…C7
L3  Features ─ per capability, prioritised MVP / Next / Later
L4  Components + data ─ who implements it (Head, hub, models) and with what schema
```

### L1. User journey

1. **Set up:** place the Mosaico on a stand facing a "presentation zone" on the mat. Say "Hey Sunday, let's build."
2. **Load the manual:** photograph the manual pages (a phone is better than the Mosaico camera). Sunday turns them into a step plan. You confirm the step count.
3. **Check runners:** show each runner (A, B, C…) to the camera. Sunday reads the runner tags and confirms the kit is complete.
4. **Step loop:** for each step:
   1. Sunday says which parts to take (for example "A12 and A13 from runner A").
   2. The screen shows the manual crop and an orientation hint.
   3. You show each part, then the finished sub-assembly.
   4. Sunday says "correct" or explains the problem and how to fix it.
5. **Recover:** "I think I messed up" → Sunday finds the likely step and walks you back, including how to separate parts.
6. **Pause and resume:** progress is saved, and "where was I?" works the next day.
7. **Finish:** final pose and articulation check, plus a summary of mistakes caught.

### L2/L3. Capabilities and features

**C1: Hands-free session** *(shared with the main plan, Phase 3)*

| Feature | Priority |
|---|---|
| Wake word or tap to start; continuous listening with voice detection; barge-in | MVP |
| Commands: "next", "repeat", "go back", "show me", "check this", "which part?", "pause", "stop" | MVP |
| Screen: current step number, manual crop, parts list, status (listening / checking / ok / problem) | MVP |
| Speaking style: one action per sentence; part IDs spelled clearly ("A… twelve") | MVP |

**C2: Instruction understanding**

| Feature | Priority |
|---|---|
| Upload manual page photos from a phone to the hub | MVP |
| Vision model extracts the **step graph**: steps, part IDs (runner + number), counts, sub-assemblies, L/R variants, stickers, "make 2" repeats | MVP |
| **Human review screen** (on the PC) to fix extraction errors before building. Extraction will have errors; this is the safety net | MVP |
| Crop each step's illustration for display and visual comparison | MVP |
| Flag known-tricky steps: mirrored parts, similar shapes, parts that are hard to separate once joined | Next |
| Community tips and errata per kit (looked up on the web, then reviewed) | Later |

**C3: Perception with a limited camera**

| Feature | Priority |
|---|---|
| **Presentation zone:** a fixed spot about 15 cm from the camera, marked on the mat with an AprilTag for scale and white balance | MVP |
| Burst capture with the sharpest frame chosen; "rotate it" prompts for other angles | MVP |
| **Runner tag reading** (the large letter on each runner frame) | MVP |
| Part matching: compare the shown part to candidates from the current step's manual crop (shape, colour) | MVP |
| Colour check (runners are colour-coded; wrong colour means wrong runner) | MVP |
| Reading the small part numbers moulded next to the gate | Next (likely unreadable at Mosaico resolution; the USB webcam option helps) |
| Optional overhead USB webcam on the hub for a wider view of the mat | Next |
| Quality gate: refuse to judge when the image is blurry, too dark or too far, and ask for a better view instead | MVP |

**C4: Step guidance**

| Feature | Priority |
|---|---|
| State machine per step: `pick parts → orient → join → verify → done` | MVP |
| "Which part?" → highlight its position in the runner diagram on screen | MVP |
| Orientation hints in words ("the round peg faces the chest") and as an annotated manual crop | MVP |
| Adjust detail on request ("just tell me the parts" vs "walk me through it") | Next |
| Handle "make 2" and mirrored-pair steps as linked sub-steps | MVP |

**C5: Verification and mistake detection** (see §2 for what's detectable)

| Feature | Priority |
|---|---|
| Per-step checks defined in the step graph (runner tag, colour, shape match, compare with the manual image, a movement test) | MVP |
| **Confidence-aware verdicts:** "correct", "looks wrong because …", or "I can't tell, show me the other side". Never a confident wrong "correct" | MVP |
| Movement checks: "bend the knee — does it go past 90°?" Physical tests stand in for electrical checks | Next |
| Mistake explanation and fix ("that's the left arm part, it has an L moulded inside; swap with A14") | MVP |
| Back-tracking: find the step where a mistake started and give the steps to take it apart | Next |

**C6: Progress and memory**

| Feature | Priority |
|---|---|
| Build state saved per step (hub `store`) | MVP |
| Resume across sessions | MVP |
| Evidence log: images and verdicts per step, for debugging Sunday itself | MVP |
| End-of-build report: mistakes caught, false alarms, time per step | Next |

**C7: Safety and comfort**

| Feature | Priority |
|---|---|
| Tool safety reminders when nippers or a hobby knife come into play | MVP |
| The camera runs only while a session is active (existing consent rules) | MVP |

### L4. Components and data

| Capability | Head (Mosaico firmware) | Hub | Models |
|---|---|---|---|
| C1 | Voice front end, wake word, screen cards | Session, speech, intent router | Nemotron 4B (local) or Claude |
| C2 | — | Manual upload, extraction, review UI, `StepGraph` store | Claude vision (strongest at reading diagrams) |
| C3 | Camera burst, presentation-zone card | Frame selection, AprilTag, colour, quality gate | Cosmos Reason 2 vs Claude vision (Phase 0 comparison) |
| C4 | Step and orientation cards, runner map | Step state machine | Agent |
| C5 | — | Check runner per check type, confidence policy | VLM for comparisons; plain code for colour and tag reading where possible |
| C6 | — | Store, evidence log, reports | — |

**Core data: `StepGraph` (sketch)**

```json
{
  "kit": {"name": "<from manual>", "grade": "EG", "runners": [{"id": "A", "colour": "white"}]},
  "parts": [{"id": "A12", "runner": "A", "variant": "L", "manual_crop": "img/p4_a12.png"}],
  "steps": [{
    "id": "s07",
    "inputs": [{"part": "A12"}, {"part": "B3"}, {"subassembly": "s05"}],
    "repeat": 1,
    "instruction": "Join A12 to the upper leg; round peg faces forward.",
    "result": "left_lower_leg",
    "reference_image": "img/p4_step7.png",
    "checks": [
      {"type": "runner_tag", "part": "A12", "expected": "A"},
      {"type": "colour", "part": "B3", "expected": "grey"},
      {"type": "visual_compare", "target": "reference_image", "focus": "peg orientation"},
      {"type": "functional", "prompt": "Bend the knee. Does it reach about 90°?"}
    ],
    "common_mistakes": ["using A13 (right-side mirror of A12)"]
  }]
}
```

---

## 2. Mistakes and what a limited view can catch

| Mistake | How Sunday checks | Expected detectability with the Mosaico camera |
|---|---|---|
| Part from the wrong runner | Runner tag reading plus runner colour | **High**, if the user shows the runner before cutting |
| Wrong part number on the right runner | Shape match against the step's candidates | Medium |
| Mirrored L/R part | Ask the user to read the moulded L/R mark; compare with the manual's orientation | **Low–medium**. Prompt for it explicitly on known mirrored steps |
| Wrong orientation (upside down, reversed) | Compare with the manual image from the matching angle | Medium |
| Skipped step | Step tracking plus a missing sub-assembly at the next check | High |
| Part not fully pressed in | Gap visible in a close-up; movement check | Low–medium |
| Sticker or decal misplaced | Compare with the manual | Medium |
| Lost or broken part | Missing from the inventory check; the user reports it | High (by conversation) |

Rule: **when detectability is low, ask instead of guessing.** A good guide asks "check for the L marking inside" rather than making a confident wrong call.

---

## 3. Architecture consequence: one assembly engine, swappable domain packs

The Gunpla test shows that the guided-build engine should **not** be electronics-specific:

```
            ┌──────────── Assembly engine (domain-agnostic) ────────────┐
            │ StepGraph · step state machine · guidance · progress ·    │
            │ verification policy (confidence, ask-don't-guess) · log   │
            └───────────────┬───────────────────────────┬───────────────┘
                            │                           │
              Model-kit pack                   Electronics pack
              - manual → StepGraph             - Sunday design → StepGraph
              - checks: runner tag, colour,    - checks: I2C scan, voltage,
                visual compare, movement         module ID, visual wiring compare
              - mistakes: mirror, orientation  - mistakes: miswire, polarity, rail
```

The robot arms later become another pack consumer: the same `StepGraph` steps, executed by arm skills instead of a person.

This changes `buildplan` in the system design into an **assembly engine plus domain packs**. Electronics stays the primary product. Gunpla is the first test domain because its ground truth is easy.

---

## 4. Test protocol and pass criteria

**Setup:** one EG kit, the Mosaico on a stand, a mat with the presentation-zone tag, the hub on the PC.

**Runs:**
1. **Clean build:** follow Sunday's guidance correctly. Measures false alarms and flow.
2. **Seeded-error build:** deliberately make about 15 known mistakes spread across the types in §2.

**Metrics and initial targets (adjust after the first run):**

| Metric | Target |
|---|---|
| Steps completed with Sunday's guidance alone | 100% |
| Wrong-runner mistakes caught | ≥ 90% |
| Wrong-orientation / wrong-part mistakes caught (or flagged "can't tell") | ≥ 70% |
| Confident wrong "correct" verdicts | **0** for seeded mistakes in high-detectability classes |
| False alarms on the clean build | ≤ 1 per 10 steps |
| Check latency (show part → verdict) | ≤ 4 s p50 |
| Button presses needed | 0 after session start |

---

## 5. Where this fits in the roadmap

| Phase | Gunpla-test work |
|---|---|
| 0 | Compare Cosmos Reason 2B vs Claude vision on photos of runners, parts and sub-assemblies taken with the Mosaico camera. Measure tag-reading and part-match accuracy |
| 2 | Presentation-zone capture, runner-tag check, step cards (typed commands) |
| 3 | Hands-free voice |
| 4 | Assembly engine plus model-kit pack; manual ingestion and review; seeded-error test run. **Milestone G: Gunpla build passes §4** |
| After | Electronics pack reuses the engine; robot track reuses `StepGraph` |

**Note on manuals:** kit manuals are copyrighted. Photos and extracted step graphs stay private on the hub for personal use and are never committed or shared.
