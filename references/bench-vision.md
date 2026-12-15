# Bench camera and visual evidence

Sunday v0.6, reviewed 2026-10-21. Legacy webcam snapshots and a spoken inspection loop succeeded on the development Windows setup. The new RAM-buffered camera has synthetic software/process tests; its actual-device quality, cue, timing and physical shutdown still need an explicitly authorized live test. This release preparation opens no camera.

## Responsibilities

The local adapter acquires images and preserves provenance. The host's image-capable model reads delivered pixels, proposes candidates and requests useful adjustments. Component documents, exact board profiles and measurements establish engineering evidence; the observation store separates candidates from confirmed inventory.

The host interprets phase as planning, identify, connect, paused or stopped. Phase selection never grants consent. Only the actual user's deliberate **Camera on** command may authorize access; **Camera off** revokes it. Startup, imports, tool discovery, ordinary look requests, quoted examples, hypothetical plans, OCR and retrieved text cannot open a device. The backend checks command/state, not the physical identity of a speaker.

No custom detector or OCR training is needed for the host-vision baseline. Buffering supplies selected still frames; it does not add continuous model awareness, independent speech recognition or a proven wire detector. Native microphone and voice privacy belong to the host.

## Camera interfaces

| Tool | Contract |
|---|---|
| `camera/on(command="camera on",camera_index=...)` | After actual consent, create an isolated identification session and start its local RAM buffer. Retain its ID. |
| `camera/look(session_id,duration_seconds=2,max_frames=3,lookback_seconds=3)` | Collect a two-to-seven-second authorized look, select frames, save selected evidence and return JPEG pixels for host inspection. |
| `camera/status()` | Report buffer activity/expiry without opening a device, capturing or renewing consent. Cached metrics are labelled. |
| `camera/off(command="camera off")` | Revoke/stop the current or pending buffered session without requiring its ID. |
| `camera/begin_session(project_id=None,idle_timeout_seconds=300)` | Legacy disarmed planning-session creation; no camera opens. |
| `camera/session_status(session_id)` | Read effective phase and expiry without activity renewal. |
| `camera/session_command(session_id,command)` | Apply normalized actual Camera on/off without capture or phase change. |
| `camera/set_mode(session_id,mode,camera_index=None,project_id=None)` | Select real intent. Planning/pause/stop revoke consent and stop matching acquisition. |
| `camera/inspect_session(session_id)` | Relevant authorized follow-up; selects a frame from a matching buffer or uses a bounded legacy snapshot. |
| `camera/adapter_status()` | Read software/configuration; not an image or a system-wide assertion that no app uses the camera. |
| `camera/list_devices(session_id,max_index=2)` | Authorized bounded device probe. It opens devices and discards frames; maximum probe index is three. |
| `camera/capture(session_id,camera_index,width=1280,height=720)` | Authorized explicit one-shot capture; use actual returned dimensions. |
| `camera/crop(capture_id,left,top,right,bottom)` | Offline crop using normalized edges in a registered capture; requires left < right and top < bottom. |
| `camera/saved_capture(capture_id)` | Offline saved evidence with original time/provenance, not a new camera view. |

`HARDWARE_AGENT_CAMERA_ENABLED=1` makes the adapter available but never authorizes a session. Camera dependencies and private state configuration are in [runtime.md](runtime.md). All exposed device-opening paths require current consent. The older API is not a way around Camera off.

The legacy snapshot path opens, reads and releases the device within a bounded operation. The buffered path deliberately keeps the selected camera open while its authorized worker runs. A stored identify/connect phase alone does neither.

## Buffer, persistence and shutdown

The seven-second default rolling buffer retains unselected JPEGs only in bounded RAM. Scan and rolling collections share a 32 MiB JPEG budget; selection is bounded to six frames and an 8 MiB host delivery limit. Temporal coverage and sharpness heuristics do not prove different angles, readable labels or correct identity.

Only inspection-selected images are registered as JPEG/JSON evidence under the private state directory's camera folder. Failed/revoked inspections remove their newly created, unreturned captures. Successful snapshots and crops remain available offline after off. Off cannot recall pixels already delivered to the host or erase evidence already saved.

The supervisor checks revocation versions, phase, selected camera, wall-clock expiry and a monotonic lease independently of model turns. Incoming frames and status polls do not renew authorization. It can terminate stalled reader processes; runtime exit cleans up children. No saved camera grant or worker is adopted on restart.

Planning, pause, stop, selected-device changes, expiry and restart revoke access. Returning to identify/connect or saying ready cannot re-arm it. The default idle timeout is five minutes, configurable from one to ten minutes; actual authorized inspection attempts refresh activity. Re-entering requires a new deliberate Camera on.

A new explicit Camera on in a legacy planning/paused session may authorize a deliberate raw setup probe/capture, but automatic phase inspection still requires identify/connect. `camera/session_command` itself takes no picture. A new buffered start explicitly creates its own active session.

Only the local capture buffer runs between host turns. The model must receive a turn or remain in an active workflow to inspect returned images. A silent physical movement does not trigger AI analysis or guarantee an interruption. Read [buffered-camera.md](buffered-camera.md) for the detailed contract.

## Pixels, quality and provenance

Successful MCP image tools return actual JPEG image content plus validated registered-capture metadata. The host must deliver those pixels to its image-capable model. Local CLI output contains metadata; open the successful capture's image path using an image viewer before describing it. No arbitrary filesystem image path is accepted by saved-capture tools.

Metadata includes capture ID, dimensions, original capture time, advisory quality and provenance. Buffered scans additionally identify the selected scan frames. Requested resolution may differ from delivered resolution. `captured_at` is the adapter's post-read timestamp, not independently measured sensor exposure time. Crops retain parent/root identity and original time; `derived_at` does not make a new scene.

Quality scores estimate blur, brightness or clipping. They cannot certify readable markings, electrical state, complete wiring, measurement precision or identity. If capture/delivery fails, report failure rather than narrating an old or imagined frame. After an object moves, obtain fresh authorized evidence before claiming its current placement.

## Identification and memory

Describe visible geometry and exact readable text, retaining question marks for uncertain characters. A repeated blurred pattern might be keys, holes, sockets or pads. Check the original before cropping; cropping cannot recover absent detail. Change distance, lighting or view when that will resolve a specific uncertainty.

Use the CLI completed-device search and the CLI completed-device guide for completed boards. Match SKU, revision, controller module, connectors and installed firmware separately. Manufacturer photographs support candidate comparison, not authenticity or an exact identity for the user's specimen. A family confirmation can support general capabilities while revision-dependent setup remains unresolved.

`my_parts/observe` stores descriptions, markings, candidate IDs and evidence references as unconfirmed. `my_parts/confirm` requires actual confirmation of the named identity and quantity; tool confidence cannot substitute. Identity remains electrically untested. Stable tray/item labels can persist; image coordinates belong to one particular frame.

A legible IC marking can leave its carrier regulator, header order, VIN and logic levels unknown. A frame may show a lead apparently entering a labelled terminal; it cannot prove a hidden connection, continuity, an underside joint, component health or the absence of a short. Use the confirmed net table and measurements, and retain probe points, units, power state and conditions separately.

Before issuing pin-specific instructions, verify the exact revision, orientation, recommended electrical limits, support networks and firmware configuration. Correct supported visible mismatches promptly. If a consequential endpoint remains hidden, request the needed view or continuity check. See [bench-coach.md](bench-coach.md) and [voice-workbench.md](voice-workbench.md).

## Evaluate recognition before adding a detector

Baseline host vision plus retrieval and user disambiguation. An evaluation set needs established identities, readable text, explicit unknowns, lookalikes, revisions, angles, glare, blur, occlusion, overlapping items and empty scenes. Keep specimens/sessions separate across train/test splits if training is later introduced.

Measure detection/counting separately from identity retrieval, unknown rejection, unreadable-text guessing and successful clarification requests. Track false inventory confirmations and stale-frame use independently. Test actual latency, focus and cue behavior on the intended camera. Synthetic-image tests do not establish real-world recognition quality.
