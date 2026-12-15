# Observe the bench conservatively

Use the host’s vision on the actual returned pixels. Report what is visible, the capture time when freshness matters, and the one missing detail that would change the decision. For a blurred marking or hidden connector, request one specific move, flip, tilt, underside view, label or measurement. Wait for readiness and get fresh authorized pixels before describing the result. Cropping a saved frame adds no optical detail.

Record visible markings and candidates with `my_parts/observe`. Use `my_parts/confirm` only on actual user confirmation or matching label/document evidence for the named part and quantity. Record that evidence. Lexical rank, OCR and model confidence cannot confirm identity. A photo cannot establish hidden breadboard continuity, polarity behind a part, health or the rating of an unmarked component.

Give one manageable spoken action using identifiable landmarks. After the user is ready, compare the fresh view to the confirmed netlist. Correct a visible mismatch directly. For an occluded pin, say which endpoint or measurement would resolve it. Treat a camera error as an error, report it once and continue work independent of sight.

## Choose the evidence path

- For a finished device, use the CLI completed-device search then the CLI completed-device guide for the exact revision before wiring or changing firmware. Read `bench-coach` for feedback grounded in what is visible.
- For a saved image, use `camera/saved_capture` or `camera/crop` offline. A path alone is insufficient for visual inspection. Offline evidence keeps its original timestamp.
- For a live bench session, follow `voice-workbench` and `bench-vision`. Only the real user’s explicit “camera on” authorizes device access. The host handles microphone, speech and image interpretation. Session mode and software setup grant no camera consent.
- For an explicitly authorized buffer, follow `buffered-camera`. Only selected frames reach the host. A stored mode or active worker supplies no visual assessment between tool turns. An in-flight operation may finish after revocation. Discard its result. Camera off cannot recall pixels already shared.
- Legacy snapshots and a spoken loop were demonstrated on a Windows USB webcam. Buffered-worker timing, cue and physical shutdown require an explicitly authorized actual-device test. Software tests alone cannot establish that result.

Sunday provides no EasyEDA control, robot arm or continuous background recognition. Claim only operations performed with available tools. Keep the source-backed connection plan and real measurements for later work.
