# Start here

1. Install [uv](https://docs.astral.sh/uv/).
2. In Claude Code, install Sunday.

   ```text
   /plugin install sunday --marketplace NathanHor22/hardwareagent
   ```

   In Codex, install Sunday from the plugin marketplace or use the [local MCP configuration example](mcp.codex.example.toml).

3. Type `$sunday` (Codex) or `/sunday` (Claude) and say what you want to build. For example, "Help me put together a small desk thermometer. I have a Raspberry Pi Pico and a display, but I don't know the display model."

Sunday starts with an interactive 3D concept inside the chat. Turn it to see the parts and use the arrows to move through the steps. Look below the guide for what to do and what to check. If you can read a part number, tell Sunday so it can look up the right datasheet.

Keep power disconnected until the guide calls for it. If Sunday marks a step STOP, follow the stop instruction before continuing. If it asks for a caliper measurement, use the inspection guide to find the two surfaces to measure.

The camera starts off. When you want Sunday to look at your bench, say `camera on`. Say `camera off` when you are done.
