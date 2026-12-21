# Sunday

Sunday helps you choose parts, check your hardware design and follow it in an interactive 3D guide. Turn the model to see where a part goes, then move through the build one step at a time.

## Get started

Install [uv](https://docs.astral.sh/uv/), then install Sunday in Claude Code.

```text
/plugin install sunday --marketplace NathanHor22/hardwareagent
```

See [Start here](START-HERE.md) for Codex setup and a first prompt.

Type `$sunday` (Codex) or `/sunday` (Claude) and say what you want to build. Sunday draws a first concept in the chat. Underneath it, you will see what you need to do, which parts are still uncertain and what needs checking.

Before showing a final guide, Sunday reviews the parts, wiring, measurements and build order. The concept asks seven safety questions. An incomplete answer or a STOP tells you what to resolve before final steps. If the design needs a measurement, Sunday can show the part to measure and save your reading.

## What Sunday can help with

- Find parts, read an official datasheet and explain what its numbers mean.
- Map pins, check which devices can connect and work out the order to turn them on.
- Check clearances, loads and printed fits with sourced numbers or your measurements.
- Turn a proven circuit into a two-layer circuit board: KiCad files, Sunday's own checks, KiCad's checks when KiCad is installed, and a fab order you review and pay for yourself.
- Walk through a lesson from a picture, then ask you to predict what changes.
- Look at a part on your bench if you explicitly say `camera on`. Say `camera off` to revoke access. A picture can help identify marks and connectors.

Sunday 0.34.3 opens the 3D steps when the skill loads. The model sees ten tools. Two more serve the viewer only. Each guide opens with the parts, shows instructions and checks beside every 3D step, and ends with the finished build. In a voice chat, say “next”, “go back” or ask about the step, and the picture follows. [Tool migration and CLI access](docs/design/tools.md) covers the previous names. [Match this](references/match-this.md) describes the guide format. The guide files in `tests/guides` are test fixtures. See [known issues](docs/known-issues.md) for their open defects.
