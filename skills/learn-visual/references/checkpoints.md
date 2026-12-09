# Visual checkpoints

Checkpoints test the learner's **mental picture**, not their recall of words. Ask for a prediction first, then reveal the correct figure.

## Formats

| Format | How it works | Good for |
|---|---|---|
| **Predict the picture** | Describe a change ("double R"). The learner predicts the new waveform or curve: steeper or slower, higher or lower, where it crosses. Then show the computed before/after overlay | Time constants, filters, transients, performance curves |
| **Pick the figure** | Show 3 candidate figures (A/B/C), exactly one correct, each wrong one built from a common misconception. The learner picks and says why | Schematics, waveforms, timing, sequence diagrams |
| **Find the fault** | Show a schematic, timing diagram or code-flow diagram with one planted error. The learner locates it | Wiring, polarity, missing pull-up, race conditions |
| **Label it** | Show an unlabelled figure with numbered markers. The learner names the parts or regions | Block diagrams, regions of operation, protocol phases |
| **Probe it** | Show a schematic. The learner says where to put the scope probe and ground, and what trace to expect | Measurement thinking (E&E) |
| **Sketch it** | The learner describes or uploads a sketch. Compare it with the computed figure and highlight the differences | Advanced learners |

## Rules

- **One or two checkpoints per lesson**, right after the key figure, not all at the end.
- Wrong options in "pick the figure" must each come from a **named misconception**, so a wrong answer diagnoses something.
- After any answer, show the **correct figure** with a callout on what the learner should have noticed.
- For a wrong answer, show a **contrast figure**: the learner's mental model next to the real one, with the difference highlighted. Then re-ask with a variation.
- Record results in `state.json` under the topic: checkpoint id, correct or not, the misconception hit. Reuse unresolved misconceptions in later sessions.

## state.json shape

```json
{
  "learner": {"level": "beginner|intermediate|advanced", "goals": []},
  "topics": {
    "rc-time-constant": {
      "status": "learning|reviewing|mastered",
      "last_session": "2026-12-09",
      "checkpoints": [
        {"id": "rc-01", "format": "predict", "correct": false,
         "misconception": "thinks the capacitor charges linearly"}
      ],
      "open_misconceptions": ["thinks the capacitor charges linearly"]
    }
  }
}
```
