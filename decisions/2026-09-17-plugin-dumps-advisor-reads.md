# The plugin dumps the game state; the advisor only reads it

**Decision:** a Dalamud plugin (`InventoryAdvisor`, then called `CraftingLogDump`) writes the game state to `state.json`, and a separate Python advisor reads that file. `ITEMFDR.DAT` stays as an offline fallback for the bags and retainers while the game is closed. The advisor is read-only: it never changes anything in the game, and every recommendation carries its reasons.

**Why:** the game's own crafting-log completion cannot be read from disk; only a plugin running in the game can read it. Keeping the advisor read-only means a wrong answer costs a re-read, never an item.

**Said by:** Daniel, in the feasibility work of 2026-09-17 (`docs/feasibility-2026-09-17.md`).

**Date:** 2026-09-17
