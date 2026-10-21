# Buffered workbench camera

Sunday supports an explicitly authorized local camera buffer in addition to the original one-shot snapshot tools. The chat host supplies speech and visual reasoning. Buffering is not continuous model awareness.

## Spoken workflow

Only the actual user's deliberate **Camera on** command may call `start_camera_session(command="camera on", camera_index=...)`. This one setup operation creates an isolated session, enters identification mode, arms it, and opens the selected camera. Retain the returned session ID. Startup, imports and tool discovery never open a device.

During the session, use `inspect_camera_session(session_id, duration_seconds=2, max_frames=3, lookback_seconds=3)` when the user asks to look, finishes a wiring step, or completes a requested adjustment. A deliberate multi-angle scan can collect up to seven seconds. The seven-second default rolling buffer can include a brief presentation before the host tool call arrives; host/approval latency can still exceed that window. Do not promise a two-second response without measuring it.

The local worker chooses candidate frames using temporal coverage and scene-dependent sharpness. It does not identify objects, certify readable text, prove different viewing angles or check wiring. The host must inspect the returned pixels together. A crop preserves the original exposure context and cannot recover unreadable characters.

A short Windows system sound is requested after an authorized inspection has acquired frames. It confirms capture, not correct identification. Sound settings, output selection and actual audibility need testing. There is no independent microphone listener or spoken hotword recognizer.

For an actual **Camera off**, use `stop_camera_session(command="camera off")`; this does not require an ID and can cancel pending startup. The older `camera_control(session_id,"camera off")` remains available for a specific known session. Planning, pause, stop, a selected-camera change, idle expiry and runtime exit also stop acquisition. Re-entry and restart require fresh Camera-on consent. A software-upgrade instruction is not permission to test a physical camera.

## Storage and shutdown

Unselected JPEG frames stay in a bounded RAM ring; no video recording or preview file is created. The rolling and scan collections share a 32 MiB JPEG budget. The controller returns at most six selected frames, subject to a total 8 MiB host-delivery limit. Selected images requested for inspection are saved as registered JPEG/JSON evidence in the private state directory. Failed or revoked inspections remove their newly created, unreturned captures. Camera off does not erase successfully saved evidence or recall pixels already shared with the host.

An independent supervisor checks persisted privacy generations, phase, selected device, wall-clock expiry and a monotonic lease. Status polling and incoming camera frames never renew consent. It can kill a stalled native reader, and parent-exit controls clean up children. The default idle timeout is five minutes; actual host inspection attempts renew activity. No camera process is restored from a saved session after restart.

`buffered_camera_status()` reads state without capture or consent renewal. A cached metric is labelled cached. Legacy `camera_status()` reports software/configuration, not physical device use by other apps.

## App approvals

Camera consent and the chat host's tool approvals are separate. A spoken yes cannot be submitted to a host security dialog through this adapter. Where supported, choose a session-scoped approval in the host, or explicitly preapprove only the selected camera tools using the host's documented per-tool policy.

An example per-tool configuration is supplied separately. Saved host preapproval can outlive a bench session; Sunday still requires fresh Camera on for each session. Do not turn on unrestricted filesystem/network access to solve camera prompts. Managed policy and host reload behavior can still require user action. Verify actual prompts after reconnecting; do not claim the new policy is active merely because a file was written.

## Verification boundary

Legacy USB webcam snapshots and a spoken inspection loop were demonstrated on the development Windows setup. Buffered capture, cancellation and process cleanup have synthetic process tests. The new buffer's actual-device image quality, cue, timing and native voice round trip still require an explicitly authorized live test. No continuous background model or instantaneous wiring-warning service is bundled.
