# One keep decision for every command

**Decision:** what `bagmess` keeps or a keep rule keeps is never offered for sale: not by the hover line and To do list, `cleanup`, `plan`, `bagmess`, `coffers` or `market`.

- `keep.json` holds whole items (`keep`), kinds (`kinds`: `furnishings`, `topsoil`) and amounts (`amounts`: a number of stacks of a size). What is over an amount may be sold. An amount is filled from the largest stacks first.
- `market` offers only gear `bagmess` itself would LIST, nothing `cleanup` would have you craft or use, and no gear when a keep check could not run. It ranks seeds, materials, materia, then other things, gear last.
- An item whose unit price is under 100 gil is KEEP, not LIST, when every spare stack of it in one place is over 99: a listing holds 99, and part of a cheap stack is not worth a market slot.
- A learned Triple Triad card nothing else takes goes to the Triple Triad Trader for MGP instead of being discarded.
- Beastmaster stops at level 50 ([Square Enix's job guide](https://na.finalfantasyxiv.com/jobguide/beastmaster/)).

**Why:** on real saved data a quarter of what `market` offered was something the hover line or the player said to keep. Advice that contradicts itself cannot be followed, and a wrong sale cannot be undone.

**Said by:** Daniel, approving the plan to fix the advisor's advice.

**Date:** 2026-12-26
