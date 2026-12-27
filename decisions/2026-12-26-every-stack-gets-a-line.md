# Every stack says whether it can go

**Decision:** `verdicts.json` has a line for every stack in bags, saddlebag, retainers and market boards, except food and potions no recipe uses and soul crystals. Each stack has one decision, which every command reads: safe to remove, move, your call, or keep.

- Safe needs proof. For an item: every level recipe needing it is made, or only other recipes use it, or no recipe uses it and the game data shows no use of its own. Marketable materia is safe by the 2026-12-06 rule.
- Never safe: dyes and pigments, untradable items other than learned cards, and anything a keep rule covers. When no recipe uses it, also: what is used from the bag, what a quest or chocobo takes, catalysts, demimateria, miscellany and seasonal items.
- Gear is safe only when every keep check ran, no job needs it now or later, no gearset uses it, its look is answered, stored or not usable, and no materia is left in it.
- Without proof it is the player's call, and no command says to sell, shop, hand in or discard it. No rule is guessed for it.
- A material an unfinished level recipe needs is kept, extra included, so the 2026-10-01 rules stand.
- The line is at most 8 words, or 11 with a price. A price shows only when the stack is worth 10,000 gil or more, and the advice's age only past a day. The longer reasons stay in `summary`.
- When copies of one item differ, the line never says safe: the game does not say which copy is pointed at.

**Why:** the point is to find what is safe to remove and stay below the inventory cap, with every word earning its place.

**Said by:** Daniel, approving the plan for a calmer plugin.

**Date:** 2026-12-26
