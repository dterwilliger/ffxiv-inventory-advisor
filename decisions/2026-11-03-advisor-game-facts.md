# FFXIV advisor: game facts checked in game

**Decision:** the advisor follows these facts, each checked in game:
- Venture rewards land in the bags, not on the retainer, so plan keeps 2 bag slots free per retainer.
- The game may report only part of the armoire, so the plugin keeps the last complete read with a `seenAt`, and bagmess says "armoire not read" instead of guessing.
- A retainer must finish loading before it is saved.
- The game's item count for a retainer is the one from when her window opened; it does not follow entrusts or withdrawals. So while she stays open, the plugin saves her when what changed on her changed the opposite way on the player (2026-11-24).
- HQ and NQ never share a stack, so plan counts a slot for each quality.
- The 140-slot block in ITEMFDR.DAT is the saddlebag.
- Expert delivery and desynthesis rules were checked against 286 of 286 pieces.
- Deposits follow `advisor/layout.json`, and the advisor asks Daniel rather than pick another retainer.

Also:
- Expert delivery needs Grand Company rank 6 only; the Salvager and off-hand rules were disproved in game, so the Salvager item list was deleted and is not to come back. Desynthesis needs the repair class at level 30 and the quest Gone to Pieces. The plugin records Grand Company rank and quest state for this.
- `ITEMODR.DAT` is XOR 0x73 after a 16-byte header, and the client since patch 6.0 writes 15 lists. Retainer pages read as two 35-slot pages side by side. A retainer whose pages are more than 3 off the game's own item count is still loading and is read again.

**Why:** a guess about the game costs bag space or items, so the advisor follows what the game was seen to do.

**Said by:** Daniel, from live game checks, 2026-10-01 to 2026-11-03.

**Date:** 2026-11-03
