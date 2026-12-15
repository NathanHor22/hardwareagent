# Engineering tool contracts

The host model performs design synthesis. These tools retrieve evidence and check specific deterministic parts of the result. Complete circuitry, mechanical design and measured operation still require the project workflow.

Sunday 0.26.0 has ten MCP tools. This reference describes their input and output contracts. A tool/action pair such as `plan_wiring/gpio` means call `plan_wiring` with `action: gpio` and put its named inputs in `args`. Camera `command` and `fps` are top-level inputs. See the [tool table](../docs/design/tools.md) for the CLI commands.

## Completed-device guides and audit evidence

the CLI completed-device search retrieves lexical candidates with exact model/SKU scope and variant checks. It does not identify an object in an image or report visual confidence. Excluded variants can appear in retrieval text; confirm the actual label instead of selecting the top result automatically.

the CLI completed-device guide accepts `overview`, `identify`, `first_use`, `programming`, `firmware`, `interfaces` or `projects`. It returns the selected section with identity, variant checks, unresolved points, sources, claim checks and evidence limits. Observe the existing app first. Programming can replace software and needs exact variant/firmware compatibility; requesting a guide does not authorize flashing.

the CLI catalogue audit exposes the original 139-record structural audit, independently sampled claims and current weak-access IDs. `find_part/details` and search results include `evidence_summary`, which distinguishes source origin/access from named independently rechecked claims. A page-read source does not mean every field is verified. New device records do not inherit the original sample's factual checks or add a GPIO profile merely by existing.

## GPIO planning

Call `find_part/boards` and read the selected full profile. `plan_wiring/gpio` requires `board_id` and a list of signal objects:

```json
{
  "board_id": "raspberry-pi-pico-rp2040-r3",
  "signals": [
    {"name":"sensor_sda","function":"i2c_sda","bus_group":"sensor"},
    {"name":"sensor_scl","function":"i2c_scl","bus_group":"sensor"},
    {"name":"load_enable","function":"digital_output","gpio":"GP14"},
    {"name":"button","function":"digital_input","gpio":"GP15"},
    {"name":"status_led","function":"digital_output","gpio":"GP16"}
  ],
  "reserved_gpios": []
}
```

`gpio` fixes an assignment; `preferred_gpios` ranks alternatives. Generic functions include `digital_input`, `digital_output`, `pwm`, `interrupt`, `adc`; profiles can expose additional named capabilities. Bus functions include `i2c_sda/scl`, `uart_tx/rx/cts/rts`, `spi_sck/mosi/miso/cs`, optionally with an exact controller index such as `i2c0_sda`. Every bus signal needs a `bus_group`; related signals share a controller. Distinct groups use distinct controllers. Represent one shared physical bus as one group. For several SPI devices on that bus, assign their independent software chip selects as ordinary `digital_output` signals; the allocator rejects duplicate aliases of one hardware CS function. Driver support and software buses need separate review.

Default `preserve_resources` is `native_usb`, `console_uart`, `jtag`. `allow_special_pins` permits deliberately reviewed default-avoid pins but never enables flash/PSRAM pins. Clearing preservation constraints also requires considering the actual bridge/debug connections. Boot straps and onboard devices still need their documented states.

Pico PWM requests can include `frequency_hz`. The allocator prevents different requested frequencies on one slice and independent outputs on GPIO aliases of the same PWM channel. ESP LEDC channel count is bounded, but timer resolution/frequency combinations are not solved. `candidate_gpio_plan` means the recorded map and these constraints fit; it does not establish electrical compatibility or firmware timing. `partial` lists unmet signals, and `search_budget_exhausted` distinguishes a bounded search from proof of impossibility.

## Circuit part quantities

Search with `plan_wiring/blocks`, then read `plan_wiring/block`. Call `plan_wiring/instantiate` with `block_id`, optional `instance_id`, `channels`, and `include_conditional_refs` from the block's exact references. Required parts are counted automatically. Conditional parts remain visible until deliberately included/resolved; omission does not imply that they are unnecessary.

`external_discrete_transistor_count` counts populated BJT/MOSFET packages outside ICs. An integrated H-bridge can need zero external power transistors while containing several switches internally. The `channels` argument repeats the entire named block: repeating the two-channel I2C shifter twice produces four signal channels. Shared rails, supply capacitors, connectors or controllers require an explicit merge and supporting design; the tool does not guess which items are shared.

The netlist remains the block's original logical topology per channel, including conditional-part connections. Resolve those populations and their affected nets, then map every retained net to exact device terminals and physical pins with independent channel names before producing assembly instructions.

## Calculations

Use `calculate/design(calculation, parameters)`. Every numerical limit must be either sourced for the exact device and conditions or explicitly introduced as an example/design assumption. Returned source links support the method, not arbitrary caller values.

| Calculation | Required parameters | Optional parameters |
|---|---|---|
| `led_resistor` | `drive_min_v`, `drive_max_v`, `vf_min_v`, `vf_max_v`, `current_max_ma` | `resistor_tolerance` (fraction, default 0.05), `resistor_ohms` |
| `bjt_base_drive` | `collector_current_ma`, `forced_beta`, `voh_min_v`, `vbe_sat_max_v`, `gpio_source_budget_ma` | `base_resistor_ohms` |
| `mosfet_loss` | `on_current_a`, `rds_on_hot_ohms` | `duty` (default 1); the full set `vds_v`, `rise_ns`, `fall_ns`, `frequency_hz`; `gate_charge_nc` plus `frequency_hz` and optional `gate_drive_v` |
| `voltage_divider` | `input_v`, `top_ohms`, `bottom_ohms` | `load_ohms` |
| `linear_regulator_heat` | `input_v`, `output_v`, `load_current_a` | `quiescent_current_a`, `theta_ja_c_per_w`, `ambient_c` |
| `inductive_energy` | `inductance_h`, `current_a` | None |
| `lever_torque` | `force_n`, `perpendicular_arm_m` | `gear_reduction` and `gear_efficiency` together |

The LED helper selects the next E24 resistor that respects the supplied worst-case current and resistor tolerance. It does not select a resistor package/derating or establish brightness. The BJT helper compares required base current against a supplied GPIO budget; worst-case maximum current and total pin-bank current are separate checks. The MOSFET helper uses RDS(on) at the actual drive and temperature, not VGS(th), and labels the approximate switching term's omissions.

The divider helper calculates a DC load, not ADC acquisition or a power supply. LDO heat depends on the actual board's thermal path. Inductive energy does not select a clamp by itself. Torque calculation is static; gear efficiency is an input, and acceleration, inertia, shock, friction and continuous-duty capability remain in the mechanical design.

Use `plan_wiring/i2c` for bus resistor range and `plan_wiring/logic` for supplied static voltage contracts. Those do not solve analog behavior, complete timing, EMC or physical assembly.

## Query guides from a remote MCP host

`teach/guide(topic="list")` returns available topics and engineering checklist IDs. Use `topic="checklist:<id>"` to read one checklist, or pass a guide topic from that listing. Read only what is needed. The same references are local Markdown files when the skill has filesystem access.

## Bench snapshots

`camera/adapter_status()` reads configuration/dependency presence without opening a device. `camera/list_devices(session_id,max_index=2)` explicitly probes a bounded index range and discards images; call only during requested camera setup. `camera/capture(session_id,camera_index,width=1280,height=720)` opens one selected camera, takes a still image and releases it. It needs the optional dependency, configured adapter and current explicit camera-on authorization for that session. Probing has the same authorization requirement.

`camera/crop(capture_id,left,top,right,bottom)` takes normalized edges in one registered image. `camera/saved_capture(capture_id)` retrieves a registered image; arbitrary paths are not accepted. MCP capture/crop/retrieval tools return JPEG image content as well as metadata. Local CLI returns metadata, so the host must open its image path using an image-viewing tool.

Every image remains a snapshot with an original capture time and `is_live=false`. A crop retains its parent/root provenance and original capture time. Quality scores are heuristics; neither a high score nor familiar appearance confirms part identity, readable text or correct wiring. Use [voice-workbench.md](voice-workbench.md) to request the missing evidence while talking with the user.

## Bench phases

`camera/begin_session(project_id=None,idle_timeout_seconds=300)` creates a session in planning, without opening devices. Keep the returned `session_id` in the conversation. `camera/session_status(session_id)` reads effective mode and expiry without renewing it. `camera/set_mode(session_id,mode,camera_index=None,project_id=None)` accepts planning, identify, connect, paused or stopped. The first active phase needs an explicitly selected camera index; later phases can retain it.

Entering identify/connect can call capture only after explicit camera on. A project change requests a fresh view if already authorized; switching a previously selected camera revokes authorization and needs a new on. An unchanged repeated mode returns no new image. `camera/inspect_session(session_id)` obtains the relevant next frame while the session is active. A camera failure returns `inspection_status=camera_unavailable` and no image. If state changes during capture, the view is withheld. It is not an instruction to retry indefinitely.

Session management does not interpret speech or independently detect movements between turns. The opt-in buffer worker can acquire images and supervise consent in the background; host/model analysis still happens only during actual inspection calls. The host maps actual intent to these tools; quoting “we're connecting now” as an example is not consent to activate the bench. Detailed behavior is in voice-workbench.md.

## Camera authorization

`camera/session_command(session_id,command)` accepts normalized camera on/off and returns consent state without capture. The host must establish actual human intent before forwarding it. Phase selection alone never grants access. Consent is runtime-local, session-specific and versioned for cross-controller revocation; startup/restart defaults off. Existing saved-image tools remain offline. See voice-workbench.md for the spoken workflow and its limits.

## Buffered camera sessions

`camera/on(command,camera_index=0,project_id=None,idle_timeout_seconds=300,width=1280,height=720,buffer_seconds=7,fps=3,cue=True)` is the combined setup path, usable only after the actual human deliberately says Camera on. It creates a session, selects identification mode, arms access and starts a local bounded camera buffer. Unlike `camera/session_command`, it deliberately opens the device. A new explicit command is required after revocation/restart.

`camera/look(session_id,duration_seconds=2,max_frames=3,lookback_seconds=3)` obtains candidate views from that already authorized buffer. Duration is two to seven seconds, selected count one to six, and lookback must fit the configured one-to-seven-second ring. Frame acquisition is three to five frames per second. The rolling and scan collections share a 32 MiB JPEG budget; total host delivery is limited to 8 MiB. Actual delivered dimensions and timestamps remain authoritative.

Selection uses temporal coverage and sharpness, not proof of distinct sides, readable codes or identity. Only selected inspection frames are saved as registered evidence and returned as JPEG content; unselected frames remain RAM-only and expire. Failed/revoked operations remove their newly created, unreturned captures. Saved successful images/crops remain offline after off. The optional Windows system sound requests a cue after capture; audibility and hardware latency need a live test.

`camera/status()` reports activity/expiry without opening a device or refreshing consent. `camera/off(command="camera off")` revokes/stops the current or pending buffer without requiring its session ID. A stopped or expired look cannot re-arm itself. Phase changes, selected-camera changes, expiry and runtime exit also stop acquisition; the supervisor monitors authorization independently of model turns.

The host receives still images per inspection call. No speech listener, between-turn image understanding or immediate wiring-warning service is created by a running buffer. Host tool approvals remain separate from Sunday consent and cannot be bypassed by this adapter. Legacy real-camera/voice checks succeeded on the development setup; new buffer quality, cue, timing and physical off behavior remain untested on hardware. Read [buffered-camera.md](buffered-camera.md) and [bench-coach.md](bench-coach.md).
