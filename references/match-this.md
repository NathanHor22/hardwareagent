# Match this

Use the [installed guide sample](guide-sample.json), returned by `show_steps` with `action: sample`, for the format. The development checkout also has fuller guide fixtures in `tests/guides/`. Use the new project's own parts, numbers and wiring.

## What the user sees

1. **The 3D steps come first, inside the chat.** Interactive WebGL, one step at a time, like a LEGO booklet. No flat pictures, links, side panels or browser tabs in its place. If the app can't show 3D, say so in one sentence.
2. **Everything else goes underneath as short chat text:** what to do, the parts, what to check.

## Every step

- Shows the parts it talks about, large enough to recognise. No empty scenes and nothing important cut off.
- Adds or does one thing. New parts stand out, and parts already fitted stay in place.
- The picture agrees with the words: same part, same direction, same end, same power state.
- Arrows point the way the part really moves.
- Wires run from one real pin to another, go around solid parts, and stay visible in later steps.
- A wrong-way example sits to one side and is labelled as wrong.
- Says what "done right" looks like.
- Uses plain words for someone who has never touched a circuit board.

## Every build

- Parts look like the real thing: shape, colour, connectors and pin labels, not plain boxes.
- Numbers come from a datasheet, a calculation or the user's own measurement. Anything unknown is shown as unknown.
- The concept returns seven safety questions. Answer them with guide references. A STOP or incomplete answer blocks the final guide.

## The reference guides are not approved builds

They show the format. Some still have known faults, listed in `docs/known-issues.md`.
Don't hand one to a user as a finished build, and don't copy a listed fault.

## Checking a new guide

Look at every step, not a sample, and compare each picture with its words. Report how many steps were looked at.
