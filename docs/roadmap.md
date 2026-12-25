# Roadmap (written 2026-09-18)

Refs #10. The question the tool answers is "do I need this?" for any item in the inventory,
with the reasons for and against. Two rules hold at every stage: the tool never touches items
in the game, and every recommendation carries its reasons.

## What exists (updated 2026-09-29)

Since the list below was written: cleanup mode with CRAFT / LIST / VENDOR / DISCARD / USE and the
game's Sort order (#26, #27, #29), the level-log-only rule (#28), `advisor plan` (#31), plugin
triggers for the summoning bell and text commands (#32), and `advisor bagmess` for gear with the
armoire, glamour dresser, the game's Recommended Gear and outfit glamours (#34, #35, #37, #38, #40).
Stage 0 ("use it") is done: live sessions on 2026-09-19, 09-24, 09-27 and 09-29. Cleanup scope and list-never-vendor (#41, #43) followed in #44.

### Merged 2026-09-18

- Dalamud dev plugin `InventoryAdvisor` (then `CraftingLogDump`): every 30 s while logged in, writes inventory (bags,
  armoury, saddlebag, retainers once opened), completed recipes, gathering log, fish, mounts,
  minions, orchestrion and owned master books to `state.json`. Also a file-triggered hook that
  opens the game's own Recipe Note for ground-truth checks. (#4, #6)
- `advisor/advisor.py`: per item, the recipes that consume it, whether each is completed,
  master-book gating, location, vendor and market price, and a SAFE / OPEN verdict. Validated
  against the game's crafting log. (#5, #14, #9)
- `tools/itemfdr_parse.py`: offline fallback reading `ITEMFDR.DAT` with the game closed. (#2)
- Initial setup notes. (#3, #8)

## Stage 0: use it

Merge, run a real cleanup session, write down what annoyed you. That list ranks the rest.

## Stage 1: facts layer, "what can this item turn into?"

Replace the single recipe index with an item graph. Nodes: items, currencies, unlocks. Edges:
crafts into, drops from, exchanges for, unlocks. Sources: Recipe (have), SpecialShop and
GilShop sheets, Garland Tools per-item sources and trade shops. Output per item is a reason
list; the crafting verdict becomes one reason among several.
Deliverable: `advisor --explain "Ebony Log"` prints every path out of the item with counts.
Covers the backbone of #12; most of #11 becomes filters over edge types.

## Stage 2: goals, "which paths lead somewhere I haven't been?"

Extend the plugin dump with the remaining unlock bitfields: hairstyles, emotes, bardings,
titles, achievements, Triple Triad cards, gearsets, job levels. Then reachability from each
bag item to any open goal, depth-capped, currencies as spend edges. Add the reversibility
fact: rebuyable, farmable, or gone for good.
Deliverable: "feeds hairstyle Y, you have 6 of the 10 needed".

## Stage 3: buckets and stances

Tag every goal node with an activity bucket derived from data (Gold Saucer, workshop,
housing, glamour, and so on; roughly 30 to 40 buckets). The profile is a small file of
stances per bucket: doing, done, not interested, undecided (default). Facts, reachability
and stances combine deterministically into a recommendation with reasons. Undecided buckets
and unobtainable items come out as "ask".
Deliverable: a full pass over bags and retainers where most rows resolve without a model.
This delivers #10 without #13.

## Stage 4: reasoning layer

Only now the LLM, and only for the "ask" rows and taste calls ("keep for glamour if you like
it"). Input: facts, paths, stances, character. Output: recommendation, reasons citing facts,
or a question whose answer is written back into the profile. Start from a 20-item fixture
with hand-written ideal answers so prompt changes are scored. (#13)

## Stage 5: in the game

A small Dalamud window or an Allagan Tools column showing the advisor's verdicts next to the
bags. Still read-only.

## Decisions so far

- Three goals in priority order (2026-09-24, #20): finish the level-by-level crafting log, then
  free inventory space without ever costing the first goal, then process single-purpose materials
  into their products. Only level-log recipes are targets; master and special recipes have no
  checkbox and count only as steps toward an unfinished level recipe, with every master book
  assumed owned. This replaces the 2026-09-17 rule that every master recipe counts as still to do.
- Recommendations come in presets; inventory space is the first. A money preset can come later.
- Consumables (2026-11-24): the advisor gives no advice on food and potions unless a recipe
  uses them; then they are ingredients like any other.
- Multi-step goals (map, drop, exchange, hairstyle) are graph reachability, not model work.
- Wiki prose is context to quote, never a fact to assert; sheets and Garland are the citable facts.
