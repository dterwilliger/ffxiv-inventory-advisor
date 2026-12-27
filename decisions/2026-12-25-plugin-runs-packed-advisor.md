# The plugin may start its packed read-only advisor on a press

**Decision:** the Dalamud plugin (`InventoryAdvisor`) may start its own packed copy of the read-only Python advisor (`python\python.exe` running `advisor\advisor.py verdicts`) when the player presses **Refresh advice** in the status window or runs `/invadvisor refresh`. The advisor runs off the game's main thread, hidden, at low priority, one run at a time, with a time limit, and is stopped when the plugin unloads. Nothing runs or goes online without a press. The plugin also writes `advisor.cmd` in its config folder, pointing at the installed plugin's packed Python and advisor by relative path, so agents and scripts on a Windows PC without system Python have one fixed command.

**Why:** non-technical players were blocked by having to install Python and run a terminal command every time they wanted fresh hover advice. Packing the same advisor inside the plugin keeps one set of rules for players and agents alike, without rewriting the advisor in C# or weakening what agents can run. Keeping refresh strictly press-only ensures nothing goes online unasked. Refresh never writes trigger files (`open_recipe.txt`, `interact.txt`, `command.txt`, `login.txt`) or sends game input, preserving [the plugin dumps the game state; the advisor only reads it](2026-09-17-plugin-dumps-advisor-reads.md) and [the plugin is read-only until its owner turns the triggers on](2026-11-30-plugin-read-only-by-default.md).

**Refined:** since 2026-12-26 the low priority holds for the first 3 seconds of a run: [refresh-priority](2026-12-26-refresh-priority.md).

**Said by:** Daniel, approving the in-game refresh plan (press-only refresh, one packed advisor for players and agents).

**Date:** 2026-12-25
