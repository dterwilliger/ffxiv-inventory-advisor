# Feasibility study: reading inventory and crafting-log state (2026-09-17)

Refs #1. Question asked: can a program read my current inventory (game open or closed),
read my crafting-log completion, and cross-reference items against recipes and market
prices, so it can tell me "every recipe this item feeds is already done, safe to dump"?

Short answer: **yes, all of it is possible.** The only piece that needs the game running
and a Dalamud plugin is the crafting-log completion state. Everything else can be done
from files on disk and public web APIs, and I tested the file and API halves on this
machine against my real inventory.

## What was verified hands-on today

| Step | Result |
|---|---|
| Read inventory with the game closed | **Works.** `ITEMFDR.DAT` in the character folder decodes (XOR 0x73) to my 140 bag items with stack counts (correction, 2026-10-01: that 140-slot block is the saddlebag; the main bags and armoury chest are not in the file), three retainers (14 equipped + 175 bag each), and the glamour dresser. Parser: `tools/itemfdr_parse.py`. |
| Validate the item IDs | 42499, 42918, 41885 resolved on XIVAPI v2 to Black Star Mask of Healing, Archeo Kingdom Coat of Healing, Loboskin Fingerless Gloves of Healing. Real gear, real quantities (Northern Krill x95, Red Balloon x50). |
| "Which recipes use this item" lookup | **Works.** Garland Tools item JSON has `ingredient_of` (Copper Ore feeds seven recipes: Bronze Ingot, Copper Ingot, Brass Ingot, ...). No key needed. |
| Market price lookup | **Works.** Universalis aggregated endpoint, no key, returns min listing, average sale price and daily velocity per world, data center and region. |
| Crafting-log completion with the game closed | **Not possible.** It is server state, never written to disk, not on the Lodestone, not in the Companion App API. |
| Crafting-log completion with the game open | **Possible, and already done by an existing plugin.** See below. |

Gaps in the offline file: no armoury chest, no saddlebag, no currencies or crystals.
Freshness is the open question: the file was written at 13:29 while I played until 16:37,
so it is a snapshot taken on some trigger (probably retainer access or the item search
window), not a live mirror. A short in-game test (open item search, close game, check the
file timestamp) will settle what the trigger is.

## The crafting-log problem, and the answer

In memory, while logged in, the game keeps a bitfield of completed recipes on the
`QuestManager` singleton (FFXIVClientStructs, `Client/Game/QuestManager.cs`,
`IsRecipeComplete(recipeId)`). It is populated at login and does not need the Recipe Note
window open. The same struct holds quest completion and the gathering log; `PlayerState`
holds the fish guide, orchestrion and mounts; `UIState` holds minions.

Dalamud's public API has a safe inventory wrapper (`IGameInventory`) but nothing for recipe
completion, so a plugin reads that one field through ClientStructs directly.

**Allagan Tools already does this.** Its `IsRecipeCompletedFilter` calls
`QuestManager.IsRecipeComplete` and it persists inventory to
`%APPDATA%\XIVLauncher\pluginConfigs\InventoryTools\inventories.csv` (readable with the
game closed), has a CSV export, tracks retainers by caching each one as you open it, and
shows a "Used In" reverse-recipe list per item. What it does **not** have is the roll-up:
"walk every recipe that consumes this item, check they are all complete or non-scoring,
emit one safe-to-discard verdict." Nobody has that. Teamcraft's Inventory Optimizer is the
closest in spirit but uses an item-level threshold, not my actual completion flags.
ARDiscard automates discarding but the rules are hand-written. No LLM-driven advisor
exists publicly.

## Paths, ranked

1. **Install XIVLauncher + Allagan Tools, build the advisor as an external script.**
   Allagan Tools writes inventory to disk; a small companion plugin (or a one-line fork)
   dumps the completed-recipe bitfield to JSON. The advisor reads both files plus Garland
   and Universalis and prints the verdict list. Cheapest path to the feature; nothing in
   the game loop is touched.
2. **Own Dalamud plugin from scratch.** Tick on `IFramework.Update`, gate on
   `IClientState.IsLoggedIn`, read bags via `IGameInventory`, retainers via the same
   pattern Allagan Tools uses, recipes via `QuestManager.IsRecipeComplete` over the Recipe
   sheet, write JSON every N seconds. More work, full control, same ToS posture.
3. **No Dalamud at all: `ITEMFDR.DAT` for inventory, plus a one-time crafting-log capture.**
   The completion bitmask is sent by the server as a packet when you open the crafting log;
   Teamcraft captures it via Deucalion/Machina (both current as of this month). Doable but
   the packet capture stack is heavier than a plugin, and the file freshness caveat applies.
4. **Sharlayan** (external memory reader, updated 2026-09-10) reads inventory without
   Dalamud but has no recipe-completion support.

Static data for the recipe side is a solved problem: xivapi/ffxiv-datamining publishes
`Recipe.csv`, `RecipeLevelTable.csv`, `RecipeNotebookList.csv` and `SecretRecipeBook.csv`,
which together answer "is this recipe in the leveling log, which page, is it quest-gated."

## ToS

Square Enix's user agreement forbids third-party tools. XIVLauncher's FAQ reports no
known bans for Dalamud or plugins; the norm is never to mention it in-game. Dalamud's own
plugin restrictions ban automation of server interaction, combat help, and harvesting
other players' data. A read-only dump of my own inventory and log is at the low-risk end.

## Recommendation

Path 1. Install XIVLauncher and Allagan Tools, confirm `inventories.csv` appears, then
write the advisor as a Python script over that file. The `ITEMFDR.DAT` parser stays as a
zero-install fallback for bags and retainers. First scope for the advisor: for each bag
item, list consuming recipes, mark each complete or not from the exported bitfield, print
"safe" when all are complete or none exist, with vendor price and market price alongside.

Sources: goatcorp/Dalamud, aers/FFXIVClientStructs, Critical-Impact/InventoryTools and
CriticalCommonLib, ffxiv-teamcraft/ffxiv-teamcraft, FFXIVAPP/sharlayan, ff14wed/deucalion,
karashiiro/FFXIVOpcodes, xivapi/ffxiv-datamining, carriejv/libxivdat, xiv.dev character
data docs, dalamud.dev plugin restrictions and the 2025-01-10 account-ID statement,
goatcorp XIVLauncher FAQ. Endpoints tested: v2.xivapi.com/api/sheet/Item,
garlandtools.org/db/doc/item/en/3/{id}.json, universalis.app/api/v2/aggregated/{region}/{id}.
