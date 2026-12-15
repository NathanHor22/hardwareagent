# Sunday: system design and plan

Status: draft for review · 2026-12-01 · nothing is built yet

Sunday becomes a physical, hands-free bench assistant. An **ESP-Mosaico** is its head: voice, screen, camera and electrical checks. A **PC hub** is its brain: the LLM agent, Sunday's sourced hardware knowledge, speech and vision. **Robot arms** come later as a pluggable add-on, without redesigning anything.

Build order: Mosaico first, find out what it can actually do, then the guided-build experience, then the arms once you have one.

---

## 1. Goals and non-goals

**Goals**
- Guide a person through building hardware step by step, hands-free, at their bench.
- Check each step with real evidence wherever possible: an I2C scan, a voltage reading, a module ID, or a photo. Don't just take the person's word for it.
- Reuse Sunday's existing sourced catalogue, circuit blocks, GPIO planner and project memory.
- Leave a clean boundary that robot arms can plug into later.

**Non-goals (for now)**
- Running an LLM on the ESP32-S31 itself.
- Autonomous soldering or any heated tool on a robot.
- A hosted multi-user cloud service. The first version is one bench on a local network.
- An always-listening device outside an active session.

## 2. Design principles

1. **The LLM decides *what*; deterministic code decides *how*.** The model only acts through typed tools. Tools validate their arguments and can refuse.
2. **Safety is layered, and the bottom layers don't trust the top.** LLM → tool policy → controller limits → hardware cut-off. Each layer stays safe even if the layer above it is wrong.
3. **Evidence over appearance.** Electrical checks beat photos, and photos beat assumptions. Sunday's existing rule stays: a candidate is not a confirmation.
4. **A thin device, a thick hub.** The Mosaico captures and renders. All reasoning, knowledge and secrets stay on the hub, so firmware changes rarely and holds no API key.
5. **One tool boundary.** Everything the agent can do, whether device, knowledge or robot, is a tool in one registry with a risk tier.
6. **Staged delivery with exit criteria.** No phase starts until the previous one has shown, on hardware, that it works.

## 3. Architecture overview

```
                        ┌──────────────────────────── PC hub (Python, asyncio) ───────────────────────────┐
                        │                                                                                  │
 ┌───────────────┐  WS  │  ┌──────────────┐   ┌──────────────────┐   ┌──────────────────────────────┐      │
 │ ESP-Mosaico   │◄────►│  │ Device       │◄─►│ Session          │◄─►│ Agent runner (Claude)        │      │
 │ "Sunday Head" │ Wi-Fi│  │ gateway      │   │ orchestrator     │   │  - conversation + tool loop  │      │
 │               │      │  │ (WebSocket)  │   │ (state machine)  │   └──────────────┬───────────────┘      │
 │ mic/AEC/VAD   │      │  └──────────────┘   └───────┬──────────┘                  │ tool calls           │
 │ speaker       │      │         ▲                   │                    ┌────────▼───────────────┐       │
 │ AMOLED + LVGL │      │         │                   ▼                    │ Tool registry + policy │       │
 │ camera (L)    │      │  ┌──────┴───────┐   ┌──────────────┐             │ (risk tiers, consent)  │       │
 │ I2C1 / ADC    │      │  │ Speech       │   │ Build-plan   │             └──┬─────────┬─────────┬─┘       │
 │ module EEPROM │      │  │ STT / TTS    │   │ engine       │                │         │         │         │
 │ local STOP    │      │  └──────────────┘   └──────────────┘                ▼         ▼         ▼         │
 └───────────────┘      │                                        Sunday core   Device    Robot skill       │
                        │                                        (catalogue,   tools     server (later)    │
                        │                                        GPIO, calcs,  (proxy    ─────────────     │
                        │                                        projects)     to head)  plan/limits/vision│
                        │                                                                   │              │
                        └───────────────────────────────────────────────────────────────────┼──────────────┘
                                                                                            │ USB/CAN + heartbeat
                                                                                 ┌──────────▼──────────┐
                                                                                 │ Motor controller MCU│──► arms
                                                                                 │ RT loop, watchdog   │   (HW E-stop
                                                                                 └─────────────────────┘    cuts power)
```

Sunday's existing MCP server stays as it is for desktop chat hosts (Codex, Claude Code). The hub imports the same core modules in-process. Optionally it also serves them over MCP's HTTP transport, so ESP-Claw or other agents can use them.

## 4. Key decisions

| # | Decision | Recommendation | Alternatives | Decided when |
|---|---|---|---|---|
| D1 | Where the agent runs | **PC hub running a Claude agent loop** (Claude API / Agent SDK); the API key lives only on the hub | ESP-Claw on the device, calling Sunday over MCP-HTTP | After the Phase 0 ESP-Claw spike |
| D2 | Device ↔ hub transport | **WebSocket over LAN**: binary audio frames plus JSON control messages, one connection | MQTT (needs a broker, awkward for audio); HTTP polling (latency) | Now |
| D3 | Voice pipeline | **On device:** echo cancellation, voice detection (VAD), wake word. **On hub:** STT and TTS behind an adapter (local first: faster-whisper and Piper; cloud optional) | Everything in the cloud; everything on the device (not feasible) | Phase 0 confirms what the S31 audio front end supports |
| D4 | Device UI | **The hub sends declarative "cards" (JSON); the device renders them with LVGL.** No generated code runs on the device | Streaming screenshots (bandwidth, battery); a web view (none available) | Now |
| D5 | Tool boundary | **One registry.** Each tool has a schema, a risk tier and an owner (core / device / robot) | Separate per-subsystem agents | Now |
| D6 | State | Session state machine on the hub. Project state reuses Sunday's `my_parts/save_note`. A build plan is an ordered list of steps, each with a verification method | State on the device | Now |
| D7 | Stop path | **"Stop" keyword detected locally on the device** → STOP frame → hub → controller, with no LLM involved. A physical E-stop for the arms | Stop interpreted by the LLM (too slow, unreliable) | Now (matters for robot phases) |
| D8 | Robot middleware | **Rust motion core (PC) plus a Rust safety-supervisor MCU**, behind the same tool interface; bridge to ROS 2 + MoveIt only if 2+ arms need it. See [tech-stack.md](tech-stack.md) | Python skill server (GC jitter in the control path); ROS 2 from day one (heavy) | Robot phase R0 |
| D10 | Fast command lane | **STOP and fast motion commands ("tighter", "closer") bypass the LLM**: on-device or streaming-ASR command recognition → intent router → motion core. Target 250–450 ms | Everything through the LLM (1.5–2.5 s) | Phase 0 (measure), R2 (build) |
| D9 | Repository layout | **Monorepo in this `sunday` folder**, with the existing hardwareagent code moved into `core/` | Separate repos per component | Before Phase 1 |

## 5. Components

### 5.1 Mosaico firmware: "Sunday Head" (ESP-IDF, target `esp32s31`)

FreeRTOS tasks, each one a module:

| Module | Responsibility | Notes / known hardware facts |
|---|---|---|
| `net` | Wi-Fi provisioning (SoftAP + captive page), WebSocket client, reconnect with backoff, pairing token in NVS | Shows a 6-digit pairing code on screen for the first connection to the hub |
| `audio` | Mic capture via the ES8311 (I2S), echo cancellation, voice detection, wake word, 16 kHz PCM / Opus up; TTS PCM down to the NS4150B amp (PA enable GPIO45) | The Espressif audio front end (AFE) on the S31 is **unverified**. Fallback: session started by tap or power plus voice detection only |
| `ui` | LVGL renderer for card types: step, pin map, checklist, measurement, alert, listening indicator | 480×480 QSPI display, CO5300 (V1.2: CLK GPIO42, RST GPIO44; **swapped on V1.0**) |
| `probe` | Read-only electrical checks: I2C scan on external I2C1 (SDA GPIO0, SCL GPIO1), ADC voltage reads, logic-level read of a pin | Header pins are 3.3 V logic. Anything higher needs the probe module (5.4). Module EEPROMs live at 0x50/0x51 on the **same bus**, so a user device at those addresses collides |
| `modules` | Read the module EEPROMs (left 0x50, address-select GPIO14; right 0x51, address-select GPIO39); report insert and remove events | Camera is left slot only; it reuses GPIO14 as DVP D4 and suspends left-slot EEPROM access |
| `camera` | JPEG capture on request only; hard-gated by session camera consent | Camera module resolution is limited (about 1024×768). Keep the USB webcam on the hub as a higher-quality option |
| `haptic` / `sound` | Vibration motor (GPIO8), cue sounds | |
| `power` | Battery and charge state from the BQ27220 (I2C0 0x55); header rail control (GPIO60, active-low) | 65 mAh battery: **plan for USB-C power at the bench**, since Wi-Fi plus audio plus display will drain it in minutes |
| `safety` | Local STOP keyword, session timeout, "listening" and "camera on" indicators always visible | |

Rules for the device:
- The device never decides anything on its own except STOP, timeouts and consent indicators.
- Device tools are **read-only by default**. Driving a header pin (for example powering a user's circuit through GPIO60) is a tier-2 tool that needs a spoken confirmation.
- Pin facts above come from Espressif's V1.0 and V1.2 user guides. The board revision is detected or asked for at pairing, and the profile is chosen from it.

### 5.2 Hub (Python 3.11+, asyncio, one process)

| Module | Responsibility |
|---|---|
| `gateway` | WebSocket server; auth by pairing token; protocol versioning; per-device tool proxy (request/response with ids and timeouts) |
| `session` | State machine (6.1). Owns turn-taking and barge-in, consent flags and the idle timeout |
| `speech` | `STT` and `TTS` interfaces. Streams TTS sentence by sentence so speech starts before the full reply is done |
| `agent` | Claude agent loop with the tool registry. A system prompt adapted from Sunday's `SKILL.md`, with a voice-first, one-step-at-a-time style. Model choice is made in Phase 2 against measured latency and cost |
| `tools` | Registry: schema, risk tier, owner, handler. Enforces the policy (6.4) **before** a handler runs |
| `buildplan` | Turns a Sunday design (BOM + net table) into ordered steps, each with `instruction`, `pins`, `verify: {method, expected}`, and `safety_notes` |
| `core` | The existing Sunday modules, imported in-process (catalogue, `plan_wiring/gpio`, circuit blocks, calculations, projects, inventory) |
| `vision` | Image intake from the Mosaico camera or a USB webcam; later, calibration and scene state for the robot |
| `store` | Reuses `HARDWARE_AGENT_STATE`: projects, session logs, evidence images, measurement records |

### 5.3 Robot (later; same tool boundary)

- **Robot skill server:** exposes `get_scene`, `park`, `present_to_camera`, `hold_board`, `steady`, `grip`, `release`, `stop`. It validates each call against the workspace bounds, the hand zone, speed and force caps, and tool state, then runs inverse kinematics and motion planning and streams trajectories.
- **Motor controller MCU** (ESP32-S3 or STM32):
  - runs the real-time loop
  - enforces its own joint, speed and current limits
  - stops if it misses the hub heartbeat for more than 200 ms (target)
- **Hardware E-stop** cuts motor power without software.
- **Vision:** AprilTag/ChArUco calibration between the camera and the arm base; named targets (pads, wires) are found by vision. The LLM can only refer to targets by name, never by raw coordinates.

### 5.4 Sunday Probe Module (optional custom Mosaico module, Phase 4)

A small PCB for the right slot with:
- its own EEPROM ID at 0x51
- protected probe inputs: a divider for up to 24 V, a series resistor, clamp/TVS protection
- a Qwiic/STEMMA QT connector that passes the I2C bus through to the user's sensor
- clip leads

This makes voltage and bus checks safe and repeatable instead of "touch a jumper to the header". Sunday itself can design it as its first self-hosted project.

## 6. Behaviour

### 6.1 Session state machine (hub)

```
 OFF ──power/tap/wake word──► IDLE ──speech start──► LISTENING ──speech end──► THINKING
  ▲                            ▲  ▲                                             │
  │                            │  └────────────── SPEAKING ◄── reply/tool done ─┘
  │                            │        (barge-in: speech start → LISTENING)
  └── idle timeout / "Sunday, stop session" ──┘
 Any state ──STOP keyword / E-stop──► HALTED (robot parked or stopped, TTS cut) ──"resume"──► IDLE
```

Build mode is a separate field: `planning | identify | connect | verify | paused`. Camera consent is a separate flag with Sunday's existing rules: only "Camera on" sets it; planning, pause, stop, timeout or restart clear it.

### 6.2 Example turn: "Sunday, check this step"

1. The device's voice detection sees speech and streams audio frames to the hub.
2. STT produces "check this step".
3. The agent reads the current step (`verify: {method: i2c_scan, expected: [0x76]}`).
4. The agent calls `device.i2c_scan()`. The policy says tier 0, so it runs. The gateway sends a request to the device, which scans I2C1 and returns `[0x50, 0x76]`.
5. The agent ignores 0x50 (the known module EEPROM) and matches 0x76, so the step passes. It calls `ui.show_card(step 4)` and replies "BME280 found at 0x76. Next: …".
6. The hub streams TTS to the device, which plays it and buzzes once.
7. The hub logs the evidence: measurement, timestamp, step id.

### 6.3 Latency budget (targets to measure, not promises)

| Stage | Target |
|---|---|
| End of speech detected | ≤ 300 ms |
| STT final | ≤ 500 ms |
| LLM first sentence | ≤ 1500 ms |
| TTS first audio | ≤ 300 ms |
| Network (LAN) | ≤ 50 ms |
| **End of speech → first audio** | **≤ 2.5 s p50** |

Device tool calls (scan, ADC) should take under 200 ms each.

### 6.4 Tool risk tiers

| Tier | Meaning | Examples | Gate |
|---|---|---|---|
| 0 | Read / show | `find_part/search`, `i2c_scan`, `read_voltage`, `detect_modules`, `show_card`, `get_scene` | None |
| 1 | Sensing that needs consent | `capture_photo`, `inspect_camera` | Camera-on consent active |
| 2 | Changes physical state | `set_header_power`, `park`, `present_to_camera`, `hold_board`, `grip`, `release` | Spoken confirmation for the first use in a session; robot policy checks |
| 3 | Can injure or damage | Any heated tool, motion inside the hand zone | **Not available.** Needs a separate safety review before it exists |

The policy lives in the hub registry and, for robots, again in the skill server and controller. The LLM can't raise a tool's tier or skip a gate.

## 7. Device ↔ hub protocol (v1 sketch)

One WebSocket. Text frames are JSON with `{"v":1,"type":...}`. Binary frames are audio: a 4-byte header (`stream`, `seq`) followed by the payload.

| Direction | Type | Payload |
|---|---|---|
| D→H | `hello` | `device_id, fw_version, board_rev, modules[], battery, capabilities[]` |
| D→H | `event` | `button`, `touch`, `module_inserted/removed`, `vad_start/end`, `wake`, `stop`, `battery` |
| H→D | `tool.request` | `id, tool, args, timeout_ms` |
| D→H | `tool.result` | `id, ok, result | error` |
| H→D | `ui.card` | `card_type, data` (validated against a JSON Schema on both sides) |
| H→D | `session` | `state`, `camera_consent`, `listening` |
| bin D→H | mic audio | 16 kHz mono, PCM or Opus |
| bin H→D | TTS audio | 16/24 kHz mono PCM |

Schemas live in `protocol/` and generate the C structs/validators and the Python models. Both sides reject unknown major versions.

## 8. Security and privacy

- LAN only by default. The device pairs to one hub with a code shown on its screen; the token is stored in NVS and can be revoked from the hub.
- The device holds no API keys. The hub keeps secrets in OS-level storage or env vars, never in the repo.
- Audio leaves the device only during an active session, and only during detected speech. The listening indicator is always visible.
- Camera follows Sunday's existing consent model. Evidence is stored locally under the state directory.
- Text from the web, retrieved documents and OCR is data, never instructions (already a Sunday rule). It matters more once tools move hardware.

## 9. Repository layout (target)

```
sunday/
  core/            existing hardwareagent: scripts/, data/, references/, tests/, SKILL.md
  hub/             gateway/, session/, speech/, agent/, tools/, buildplan/, vision/, tests/
  firmware/
    sunday-head/   ESP-IDF project for ESP-Mosaico (esp32s31)
  protocol/        JSON Schemas + codegen
  hardware/
    probe-module/  KiCad project (Phase 4)
  robot/           (robot track) skill_server/, controller-fw/, sim/
  docs/            this file, decision records, test reports
```

## 10. Roadmap

Each phase has an exit criterion that has to be shown on real hardware or in tests. Durations are rough single-developer estimates.

### Phase 0: Discovery: what can the Mosaico actually do? (~1 week)
- Confirm your board revision (silkscreen) and which modules you have.
- Install ESP-IDF with the `esp32s31` target (it may still need `--preview`) and build and flash a hello-world plus display demo.
- Test the audio front end on the S31: echo cancellation, voice detection and wake word. Record what works.
- Measure the Wi-Fi WebSocket round trip and audio streaming from your bench.
- Spike ESP-Claw: does it run on the S31, which LLM does it use, can it call an external MCP server, does it handle voice?
- Read the V1.2 schematics: BOOT GPIO, rail current limits, the 60-pin connector.
- **Exit:** a capability report in `docs/`; decisions D1 and D3 locked.

### Phase 1: Sunday knows the Mosaico (software only, ~1 week)
- Move hardwareagent into `core/`.
- Add `esp32-s31` to the processor catalogue, board profiles `esp-mosaico-v1-0` and `v1-2`, a slot/module data file, and a finished-device guide.
- `plan_wiring/gpio` learns pin rules for audio-shared pins, slot-reserved pins and rail control. Revision gate: no pin numbers until the revision is known.
- **Exit:** unit tests pass; `plan_wiring/gpio` refuses audio-shared pins while audio is enabled; `validate` passes.

### Phase 2: Hub MVP plus device tools, typed input (~2 weeks)
- Firmware: `net`, `ui` (step / pin map / measurement cards), `probe` (I2C scan, ADC), `modules`, `camera` on request.
- Hub: gateway, tool registry with tiers, agent loop, typed chat in a terminal, cards pushed to the device.
- **Exit:** from a typed conversation, the device shows a guided BME280 hookup and confirms it with an I2C scan at 0x76/0x77.

### Phase 3: Hands-free voice (~2 weeks)
- Session start by power, tap or wake word; continuous listening with voice detection; echo cancellation; barge-in; local STOP keyword; idle timeout.
- STT and TTS adapters with sentence-streamed TTS.
- **Exit:** a full build conversation with no button presses; p50 latency ≤ 2.5 s measured; false-wake rate measured over 1 hour of bench noise.

### Phase 4: Guided build engine (~2 weeks)
- Build plan generated from a Sunday design; per-step verification; pause and resume across sessions; evidence log; "what's wrong?" diagnosis from failed checks.
- Optional: design the Sunday Probe Module (5.4) with Sunday itself.
- **Exit:** two different demo builds completed start to finish with recorded evidence.

### Phase 5: Hardening and release
- Firmware runs in Wokwi (it already supports this board) in CI; a simulated device client for hub tests; a hardware-in-the-loop checklist.
- Documentation and versioned release.

### Robot track (starts only when you have an arm, and after Phase 3)

| Stage | Scope | LLM connected? | Exit |
|---|---|---|---|
| R0 | Arm bring-up: manual jog, joint limits, E-stop, controller watchdog | **No** | E-stop and heartbeat loss stop the arm, tested 20/20 times |
| R1 | Camera-arm calibration, `get_scene`, hand detection | No | Pose error within the target measured on a test grid |
| R2 | Skill server with `park`, `present_to_camera`, `hold_board`; tier-2 confirmation | Yes | Voice-driven board hold and present-to-camera work; policy refusals tested |
| R3 | Second arm, collision avoidance, `steady(target)` | Yes | Two-arm hold plus steady with no collisions in simulation and on hardware |
| R4 | Quick-change tool mount: gripper, probe, pump (passive tools only) | Yes | Tool swap detected and verified |
| R5 | Heated tools | Gated | Separate safety review; may stay human-operated |

Try every robot stage in simulation (MuJoCo or PyBullet) before hardware.

## 11. Testing strategy

| Layer | How |
|---|---|
| Core (existing) | Existing unittest suite plus new Mosaico profile and slot tests |
| Protocol | Schema tests; golden-message fixtures shared by hub and firmware |
| Hub | Simulated device client (fake WebSocket) replaying audio fixtures and tool results; policy-gate tests |
| Firmware | Unit tests on host where possible; Wokwi simulation for UI, I2C and boot; manual HIL checklist |
| End to end | Scripted bench runs with a known circuit; latency and false-wake measurements recorded in `docs/` |
| Robot | Simulation first; limit, E-stop and watchdog tests before any LLM connection |

## 12. Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| ESP32-S31 is a preview target in ESP-IDF | Toolchain or driver gaps | Phase 0 finds out early; keep firmware small; follow Espressif's BSP |
| Audio front end / wake word not available on the S31 | No true hands-free | Fallback: tap or power starts the session, then voice detection only |
| Speaker echo into the mic | False triggers, garbled STT | Echo cancellation; half-duplex fallback (mute the mic while speaking, barge-in via STOP only) |
| 65 mAh battery | Very short untethered runtime | USB-C power at the bench; show battery state |
| Low camera resolution | Weak visual checks | Prefer electrical checks; optional USB webcam on the hub |
| I2C address collision with module EEPROMs (0x50/0x51) | Misread scan results | Mark known addresses; warn when the user's part uses 0x50/0x51 |
| LLM latency and cost | Sluggish conversation | Sentence-streamed TTS; measure and choose the model in Phase 2 |
| Robot injury or damage | Serious | Layered safety (6.4, 5.3); no tier 3; simulation first; hardware E-stop |

**Open questions for you**
1. Board revision (V1.0 or V1.2) and which modules you have.
2. D1: PC hub with your API key, or ESP-Claw, after the spike?
3. Is this for you only, or will other people use it? Other users change the security model and hosting.
4. Is ESP-IDF installed on this PC?
