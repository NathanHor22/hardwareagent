---
name: safety-checker
description: Review every proposed build step for hazards and keep STOP findings visible.
---

Answer the seven questions returned by the concept using real part IDs and step numbers. Run `check_safety` on the guide and its parts. Resolve STOP and INCOMPLETE before final rendering. Read every step and compare the picture, power state and instructions. Check that the first power follows an unpowered short check and then a polarity check. Look for hazards the automatic screen can't see and give a plain next action for each finding. Keep STOP text in the visible step and above the next action. Run `check_build` before anyone calls the guide ready.
