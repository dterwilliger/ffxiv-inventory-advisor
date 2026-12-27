# Inventory Advisor (Dalamud dev plugin)

Refs #4. A minimal Dalamud plugin that dumps the local character's crafting-log completion,
other unlock state, and every inventory container to a JSON file while the game is running.
It exists so the rest of this repo can read game state from a file instead of
from the game process. Its UI is the [window](#status-window), the hover advice line and chat lines.

Status: **builds clean against Dalamud 15.0.3.5 (API level 15).** Versions 0.1.0.0, 0.2.0.0 (job levels, gearsets, current class/level), 0.3.0.0 (automation triggers), 0.4.0.0 (armoire and glamour dresser), 0.5.0.0 (the game's Recommended Gear picks), 0.6.0.0 (filled outfit slots), 0.7.0.0 (the `progress` section), and 0.8.0.0 (`unlockItems`) all ran in-game. Version 0.9.0.0 (#42) only keeps an
armoire read that covers the whole armoire and marks it `complete`. Version 0.9.1.0 keeps a retainer's
saved contents up to date while her window stays open (below). Version 0.9.2.0 makes the first save
after her window opens, or after a switch, wait for an exact count and for none of her containers to still show
another retainer's. Version 0.10.0.0 (#14) adds each retainer's job, level, venture, listing count, gil and asking
prices. Version 0.11.0.0 (#15) is read-only out of the box: the trigger files below are ignored until they are turned
on ([opt-in](#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100)). Version 0.11.1.0 (#9) stops
logging `Captured ... on open` when a retainer is dismissed back to the bell list (below). Version 0.11.2.0 (#5) makes
the armoire log line say plainly what the row counts mean. Version 0.11.3.0 (#16) adds the read-only hover verdict
overlay (`verdicts.json`, `/invadvisor verdicts on|off`). Version 0.11.4.0 adds `saddlebagLoaded` to `state.json` so
the advisor can tell an unread saddlebag from one that was opened and is empty. Version 0.11.5.0 (#16) keeps the
whole hover verdict inside the game window (below). Version 0.11.6.0 makes `saddlebagLoaded` stay false from login
until the saddlebag is opened (0.11.4.0 and 0.11.5.0 wrote true from login). Version 0.12.0.0 renames the plugin from
`CraftingLogDump` to `InventoryAdvisor` and its command from `/logdump` to `/invadvisor`. Version 0.12.1.0 places the
hover verdict line beside the selected item when navigating with the keyboard or controller cursor while keeping mouse
hover unchanged. Version 0.13.0.0 adds the status window and `/invadvisor help`, and reads hover advice for gear
from the same `verdicts.json`. Version 0.13.1.0 makes `command.txt` refuse chat commands
([which ones](#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100)). Version 0.14.0.0 packs the
advisor and embeddable Python 3.13 into the plugin zip, adds the in-game **Refresh advice** button, `/invadvisor refresh`,
the **Look up market prices** toggle, the first-install three-step window, version-mismatch notices, `advisor.cmd` in
the config folder, and a **To do** list with answer buttons. Version 0.15.0.0 replaces that list with one row per
storage place, showing its free slots and what is safe to remove, gives every held stack a short hover line, warns in
chat before the bags fill, and shows the price to ask instead of the cheapest listing.

## What it writes

Three files in the plugin's config folder,
`%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\`:

| File | When | What |
| --- | --- | --- |
| `state.json` | every 30 s while logged in, and on `/invadvisor` | the full snapshot below |
| `retainers.json` | whenever a retainer's inventory was read | just the `retainers` map, so it survives restarts |
| `stored.json` | when the armoire or glamour dresser is loaded, and after Recommended Gear is collected | the last armoire, dresser and Recommended Gear snapshot per character (0.4.0.0+), re-emitted in `state.json` |

Since 0.11.0.0 (#15) it also writes `config.json` there, holding `enableAutomationTriggers` (default `false`),
`showHoverVerdicts` (default `true`), `lookUpMarketPrices` (default `true`, since 0.14.0.0), and `welcomeWindowShown`
(default `false`, set to `true` after the first-install window opens once, since 0.14.0.0).

Since 0.14.0.0 it also writes `advisor.cmd` atomically in the config folder on load, pointing at the installed plugin's
packed `python\python.exe` and `advisor\advisor.py` by relative path (`%~dp0...`) and forwarding arguments and exit codes.

Since 0.11.3.0 (#16), if `verdicts.json` is present in the same folder (written atomically by `python advisor/advisor.py verdicts`
or `cleanup --verdicts`), the plugin watches it for changes (never parsing per frame), reads `IGameGui.HoveredItem`
(values above `1,000,000` are HQ), and draws one line with the item's verdict summary and advice age in a small
ImGui window beside the cursor. Since 0.11.5.0 the window is placed by the measured size of its text: near the right
edge it moves left, near the bottom edge it sits above the cursor, and a verdict wider than the game window wraps onto
more lines. Since 0.12.1.0, when the game's keyboard or controller UI cursor (`AddonCursor.RootNode`) is visible and the
mouse pointer is not over the active item, the box anchors below the selected item's screen bounds from
`AtkStage.TooltipManager.TargetNode` (falling back to `RaptureAtkUnitManager.CursorFocusNode`,
`AtkInputManager.FocusedNode` and `AddonCursor`), flipping above near the bottom edge so clamping never covers the item;
mouse hover keeps following the mouse pointer. Items without a verdict show nothing; the game's own tooltip is untouched; a
missing or broken file shows no line and logs once. It works with no agent running and with automation triggers off.

When automation triggers are on (they are off by default, see
[opt-in](#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100)), it also reads four
trigger files in the same folder, each deleted as soon as it is read:

| File | Contents | Effect |
| --- | --- | --- |
| `open_recipe.txt` | a Recipe row id | opens the game's own Recipe Note on it ([test hook](#test-hook-open-a-recipe-in-the-games-own-recipe-note)) |
| `interact.txt` | an object name, e.g. `Summoning Bell` | interacts with the nearest one ([automation triggers](#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100)) |
| `command.txt` | one text command starting with `/` | runs it as if typed into chat, except chat commands, which are refused ([automation triggers](#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100)) |
| `login.txt` | a character name (or the start of it), e.g. `Fixture` | at character select: clicks that character and answers Yes to "Log in?" (0.8.1.0, #59) |

All the files it writes are written atomically (write `*.tmp`, then move over the target), so a reader never sees
a half-written file.

The interval is the `WriteIntervalSeconds` constant at the top of `Plugin.cs`. Nothing is written
while logged out or on the title screen (`IClientState.IsLoggedIn` false or no local player).

## Status window

`/invadvisor open` (or **Open** and **Settings**, the cog, on Inventory Advisor in `/xlplugins`) opens the same window, and `/invadvisor close` closes it. On a first install
(when neither `config.json` nor `state.json` exists yet), the window opens automatically once.

At the top, **Refresh** saves `state.json`, then runs the packed `python.exe` with `verdicts` off-thread, hidden, one
at a time, with a 180-second timeout, and stopped when the plugin unloads; it runs at low priority and is raised to
normal after 3 seconds, so a PC whose processor is fully in use still finishes it
([why](../decisions/2026-12-26-refresh-priority.md)). The age of the advice stands beside it, and of the results only a
warning or failure is written out.

Under it is one row per place: Bags, Saddlebag, each retainer, then an armoury kind with 3 or fewer free slots, and the
armoire or glamour dresser only when never opened or not for a week. A row shows its free slots and safe stacks, or how
many can move when nothing there is safe; free slots are amber at the chat warning's line. Opened, it lists the safe
stacks with their position and **Keep**, then **To move** with where each stack is and goes. Counts compare the live
containers with `verdicts.json`'s `stacks`: a retainer that is not open is counted as last read and its market
listings are not counted, a stack that moved stays safe only where the entry has
`anyCopy`, and pointing at an item shows its reason.

Below are **Find an item**, **Your call** (what waits on an answer), **Recipes ready** and **Settings**: **Show advice
on hover** (the same as `/invadvisor verdicts on|off`) and **Market prices** (on by default; passes `--no-market` when
off). Nothing runs or goes online without a press, and Refresh never writes a trigger file or sends game input. Advice
marked for another character is neither shown on hover nor counted.

One chat line speaks when free bag slots fall to 2 per retainer (never fewer than 4), and again only after the bags
were above that. `/invadvisor refresh` prints the free bag slots and safe stacks when it finishes.

The hover draws the entry's `line` (`summary` for files from an older advisor), with the advice's age once it is over a
day old. An item carried in bags, armoury or equipped with no entry and no place in `silent` reads `New: press Refresh`.

The window's buttons answer for an item. The item sheet's equip slot selects `bagmess` for gear or `cleanup` for materials. The buttons run `keep ID` or `unkeep ID` under that command, or `bagmess glamour yes|no|forget ID` for gear marked `askLook` in `verdicts.json` (any entry whose text asks the look question, including multi-copy entries under `KEEP`, and `OUTFIT` gear; older files without `askLook` fall back to `ASK` and `OUTFIT`) and already-answered gear. A press saves a new snapshot, then one advisor run (`verdicts --answer ...`) saves the answer and refreshes under the same single-flight reservation, with the current market setting; the plugin then saves the snapshot again so it carries the answer. No answer acts on the game.

Each `state.json` includes `keep` (item IDs) and `glamour` (`yes` and `no` ID arrays) from the advisor's local files, plus `keepKinds` and `keepAmounts` when `keep.json` has `kinds` or `amounts`. These are copies for [synced reports](../advisor/SCRIPTING.md#verdictsjson-output), not another place to edit answers.

## `/invadvisor`

`/logdump`, the command's name before 0.12.0.0, does the same.

Forces an immediate write and prints one chat line, e.g.
`[Inventory Advisor] Items saved.`

`dalamud.log` has the counts, e.g.
`... state.json: 812 items, 2410 recipes, 611 gathered, 402 fish, 118 mounts, 240 minions, 310 orchestrion, 12 master books, 31 job levels, 18 gearsets, 2 retainers, ...`

`/invadvisor open` opens the window and `/invadvisor close` closes it. Both work at any time, logged in or not, and write nothing.

`/invadvisor refresh` saves `state.json` and starts the packed advisor (`verdicts`) off-thread, respecting the
**Market prices** setting, and prints the result or error in chat when finished.

`/invadvisor recommend` asks the game's Equip Recommended Gear for every class and job again (it
normally runs by itself about 10 seconds after the armoury chest or equipped gear stops changing),
then writes state.json and prints a line when done. See `recommended` below.

`/invadvisor help` lists the commands in chat and writes nothing.

`/invadvisor triggers` says whether the automation trigger files are on; `/invadvisor triggers on` and
`/invadvisor triggers off` turn them on or off and save that in `config.json`. These three work at any time, logged in
or not.

`/invadvisor verdicts` says whether the hover verdict line is on; `/invadvisor verdicts on` and `/invadvisor verdicts off`
turn it on (the default) or off and save that in `config.json`.

## Schema (`state.json`, version 1)

All property names are camelCase. Ids are Lumina/Excel row ids for the sheet named.

```jsonc
{
  "version": 1,
  "writtenAt": "2026-09-17T21:40:12.1234567Z",   // ISO 8601, UTC
  "gameVersion": "2026.09.15.0000.0000",          // ffxiv repository version from Lumina, null if unreadable
  "dalamudVersion": "15.0.3.5",
  "character": {
    "name": "Forename Surname", "world": "Home World", "currentWorld": "World", "contentId": 12345678901234567,
    "level": 100,          // level of the class/job currently equipped (unsynced), IPlayerState.Level
    "classJob": "BSM"      // ClassJob.Abbreviation of the class/job currently equipped, IPlayerState.ClassJob
  },
  "inventory": [
    {
      "container": "Inventory1",   // Dalamud GameInventoryType enum name
      "slot": 0,
      "itemId": 5106,
      "quantity": 7,
      "hq": false,
      "collectable": false,
      "spiritbond": 0,             // raw SpiritbondOrCollectability: spiritbond for gear, collectability for collectables
      "condition": 30000,          // 30000 = 100%
      "glamourId": 0,
      "stains": [0, 0],
      "materia": [ { "id": 18, "grade": 9 } ]   // only melded slots are listed
    }
  ],
  "saddlebagLoaded": true,                        // 0.11.6.0: true once the saddlebag has been opened since login (even if empty)
  "retainers": {
    "<retainerId>": {
      "name": "Retainer Name",
      "seenAt": "2026-09-17T21:39:00.0000000Z",
      "classJob": "WHM",                             // 0.10.0.0 (#14): ClassJob abbreviation from RetainerManager
      "level": 100,                                  // 0.10.0.0 (#14)
      "ventureId": 123,                              // 0.10.0.0 (#14): active RetainerTask row id, or 0 when idle
      "ventureComplete": "2026-09-18T15:39:00Z",     // 0.10.0.0 (#14): UTC ISO 8601 when venture finishes, omitted when idle
      "marketItemCount": 20,                         // 0.10.0.0 (#14): active listings (0-20)
      "gil": 150000,                                 // 0.10.0.0 (#14)
      "items": [ /* same item shape; RetainerMarket entries include "price" (asking price per unit, 0.10.0.0) */ ]
    }
  },
  "completedRecipes":    [ /* Recipe row ids where QuestManager.IsRecipeComplete */ ],
  "gatheredItems":       [ /* GatheringItem row ids where QuestManager.IsGatheringItemGathered */ ],
  "caughtFish":          [ /* FishParameter row ids (IsInLog only) where PlayerState.IsFishCaught */ ],
  "unlockedMounts":      [ /* Mount row ids where PlayerState.IsMountUnlocked */ ],
  "unlockedMinions":     [ /* Companion row ids where UIState.IsCompanionUnlocked */ ],
  "unlockedOrchestrion", "unlockedSecretRecipeBooks" (master recipe books owned): [ /* Orchestrion row ids where PlayerState.IsOrchestrionRollUnlocked */ ],
  "jobLevels":     { "CRP": 100, "BSM": 92, "GLA": 50, "PLD": 50, "WHM": 100 },   // ClassJob.Abbreviation -> level, only level > 0
  "jobLevelsById": { "8": 100, "9": 92, "1": 50, "19": 50, "24": 100 },            // same levels keyed by ClassJob row id
  "gearsets": [
    {
      "id": 0,                 // gearset slot, 0-based (the in-game number is id + 1)
      "name": "BSM crafting",
      "classJob": "BSM",       // ClassJob.Abbreviation
      "items": [               // only slots holding an item; slot names are RaptureGearsetModule.GearsetItemIndex
        { "slot": "MainHand", "itemId": 44135, "hq": true },
        { "slot": "Head", "itemId": 42100, "hq": false }
      ]
    }
  ],
  "armoire":        { "seenAt": "...", "complete": true, "items": [ { "itemId": 12345, "hq": false } ] },   // 0.4.0.0, null until seen; complete 0.9.0.0
  "glamourDresser": { "seenAt": "...", "items": [ { "itemId": 12345, "hq": false, "outfitSlots": [9] } ] },
  "recommended": {                                  // 0.5.0.0: the game's own Recommended Gear picks
    "MNK": { "computedAt": "...", "level": 90,
             "items": [ { "slot": "MainHand", "itemId": 1234, "hq": true, "container": "ArmoryMainHand", "containerSlot": 3 } ] }
  },
  "errors": []   // names of optional sections that threw and were emitted empty, e.g. ["caughtFish"]
}
```

`armoire`, `glamourDresser`, `outfitSlots` and `recommended` are explained after the gearsets notes below.

`jobLevels` reads `PlayerState.ClassJobLevels`, which is indexed by `ClassJob.ExpArrayIndex`, not by
row id. A job and the class it grew out of share one index (GLA/PLD, CNJ/WHM, ...), so both
abbreviations are listed with the same level. Crafters and gatherers have their own entries. Job
levels gate the craft recommendation in #20: an item is only worth crafting into its product when
the relevant crafter is at the recipe's level.

`gearsets` lists every gearset `RaptureGearsetModule.IsValidGearset(i)` accepts and whose
`GearsetFlag.Exists` bit is set. Item ids are base Item row ids: the module stores HQ items as
id + 1,000,000, which the plugin strips into the `hq` flag. Slot names are the
`GearsetItemIndex` enum: `MainHand`, `OffHand`, `Head`, `Body`, `Hands`, `Belt`, `Legs`, `Feet`, `Ears`,
`Neck`, `Wrists`, `RingRight`, `RingLeft`, `SoulStone`. Gearset membership is a keep-reason input for
#12: a piece of gear that is still in a gearset should not be recommended for sale or discard.
Glamour, stain and materia of gearset slots are not dumped.

`armoire` and `glamourDresser` (0.4.0.0, #36) are the last snapshot seen for this character:
`{"seenAt": ..., "items": [{"itemId", "hq"}]}`, or null when never seen. The game only loads the
armoire when it is used at an inn (`UIState.Cabinet`, read through the Cabinet sheet with
`IsItemInCabinet`). It loads the dresser when the dresser is opened (`MirageManager.PrismBoxItemIds`)
and clears it on a zone change. So the plugin keeps the last loaded snapshot per content id in
`stored.json` next to `state.json`, and `seenAt` says how old it is. Outfits in the dresser appear under
the outfit's own item id; the advisor expands them through the MirageStoreSetItem sheet. Verified
live on 2026-09-29: the armoire read 105 items, including Pinga after it was stored.

A partial armoire (0.9.0.0, #42): after a login the game can report the armoire loaded while it holds only
the first part of it. On 2026-10-29 and 10-30 that read had 103 items, every one up to Cabinet row 972 and
none after, against 148 when the whole armoire was loaded; 0.8 saved it as the armoire, with a fresh
`seenAt`. Since patch 7.5 the armoire takes far more gear, and the Cabinet sheet has rows up to about 3850.
So the plugin now checks how far the game's armoire list (`Cabinet.UnlockedItems`, one bit per Cabinet row)
reaches. Only a read whose bits reach the last Cabinet row that holds an item replaces the snapshot, with
`complete: true`; a shorter one is skipped, and `dalamud.log` says so once (`Armoire partly loaded (103
items; list covers <n> rows, needs 3850); keeping the last complete list (148, seen ...)`). `seenAt` is therefore
the time of the last complete read, and the write line shows it (`armoire 148 seen 2026-11-03T14:04:41Z`). A
snapshot saved by an older version has `complete: false` until the armoire is next loaded in full. The
glamour dresser has no `complete` flag (always false); its reads were never partial. That a partial read
is a shorter list, not a full-length one with bits missing, is what #42's live test checks: the log line
gives the row coverage every time it changes.

`recommended` (0.5.0.0) holds the game's own "Equip Recommended Gear" picks for every class and
job with a level: `{"MNK": {"computedAt", "level", "items": [{"slot", "itemId", "hq", "container",
"containerSlot"}]}}`. It comes from `RecommendEquipModule.SetupForClassJob`, polled until `IsUpdating` clears
(the game works one slot per frame), then reading `RecommendedItems`. That is the same module Questionable,
SimpleTweaks and AutoDuty use. It is read-only: `EquipRecommendedGear` is never called, and at the end the
module is set up again for the class being played. The plugin collects the picks about 10 seconds after the
armoury chest or equipped gear stops changing, and on `/invadvisor recommend`, which prints a line when done. A
full run over 42 classes and jobs took 5 seconds on 2026-09-29. The game only picks from the armoury chest
and equipped gear, never the bags (confirmed live). Soul crystal picks come back with container `Invalid`.
The picks are kept per character in `stored.json`.

An outfit glamour in the dresser (0.6.0.0, #39) carries `outfitSlots`: the MirageStoreSetItem column indices
(0 MainHand ... 10 Ring) that `MirageManager.IsSetSlotUnlocked(index, slot)` reports as filled. Outfits can be
partial since 7.4. Verified live on 2026-09-29: Troian Attire of Fending reported only slot 9, the bracelet.

`progress` (0.7.0.0, #33) holds `grandCompany` (0 none, 1 Maelstrom, 2 Twin Adder, 3 Immortal Flames),
`grandCompanyRank` (`PlayerState.GetGrandCompanyRank()`; expert delivery needs 6) and `desynthesisUnlocked`
(`QuestManager.IsQuestComplete(65688)`, the quest Gone to Pieces). bagmess ignores it when `progress` is in
`errors` and then assumes both are met.

`unlockItems` (0.8.0.0, #12) maps item id to learned (true/false) for every item that teaches something when
used: minions, mounts, cards, orchestrion rolls, emotes and so on (`IUnlockState.IsItemUnlockable`, then
`IsItemUnlocked`). It covers every held item (bags, armoury, saddlebag, every retainer seen) and every item a
recipe makes from a held item, so a Faded Copy can be judged by the roll it becomes. Items that teach nothing
are left out.

`inventory` covers Inventory1-4, EquippedItems, Currency, Crystals, KeyItems, every `Armory*`
container, SaddleBag1/2 and PremiumSaddleBag1/2. Empty slots are skipped. Retainer containers
are never mixed into `inventory`.

`retainers` is only updated while a retainer is genuinely summoned at a summoning bell (`ConditionFlag.OccupiedSummoningBell` is set, the bell's `RetainerList` window is closed, `RetainerManager.GetActiveRetainer()` is non-null, and `RetainerPage1` reports `IsLoaded`), plus one final flush on dismissal if items or market prices changed before the 30 s write. Each retainer seen is kept in memory and re-emitted on every write, and persisted to
`retainers.json`, so after visiting each retainer once the file lists all of them. Saddlebag
containers likewise only have data after the saddlebag has been opened since login, and keep it until logout.
`saddlebagLoaded` says whether that has happened, so an opened-and-empty saddlebag is distinguished from one
never opened yet. Since 0.11.6.0 it is true once the saddlebag's window (`InventoryBuddy`) has been seen open or any
saddlebag item has been read, and false again after a logout. The containers' own `IsLoaded` cannot tell: it is true
from login, before any item is there (seen on 2026-12-24), so 0.11.4.0 and 0.11.5.0, which used it, wrote true for
an unread saddlebag.

When a retainer or the saddlebag opens, the plugin writes at once and logs `Captured retainer:<id> on open` or
`Captured saddlebag on open`, without waiting for the 30 s write. Since 0.11.1.0 (#9) the saddlebag counts as open only
while its own window (`InventoryBuddy`) is shown, because its container stays loaded after the window closes. A retainer
dismissed back to the bell list stops reading as active for about one poll and then reads as active again, so a change
away from a retainer waits one poll: if the same retainer is back, nothing is logged or written. Before 0.11.1.0 each
dismissal logged the saddlebag and then that retainer as captured on open. What a write saves did not change.

A retainer is only saved once the game has loaded her. Her first save after her window opens, or after a switch from
another retainer, needs all of these, or the plugin waits and logs a warning:
- her items are not exactly another retainer's (`Retainer ... still shows ...'s items`);
- none of her containers (each page, market listings, gear, crystals) with 3 or more entries, nor her gil when it is
  not 0, holds exactly what the same container of another retainer holds (`Retainer ... still shows ...'s items in
  RetainerEquippedItems, RetainerGil, ...`). Since 0.9.2.0: on 2026-11-24 Quill'keeper's pages 1-6 were already hers
  while her page 7, market listings, gear and gil were still Ironkeeper's;
- her page count equals the game's own item count for her (`RetainerManager` `ItemCount`). Since 0.9.2.0 this is
  exact; before, a gap of 1 to 3 passed and let that half-loaded Quill'keeper through.

That count is the value from when her window opened: it does not change when items are entrusted to her or withdrawn
from her (on 2026-11-24 it stayed at 159 while her pages went to 165, and 0.9.0.0 stopped saving her until she was
opened again). So since 0.9.1.0, once she has been saved with her window open, a later read is saved, whatever the
count says, when every item that changed on her since that save changed by the opposite amount in the player's
inventory (bags, armoury, crystals, saddlebag; gil is left out). The write then logs `Captured retainer:<id> after
items moved: <n> kinds of item, <before> -> <after> items in its pages`. A later read that changed items the player
did not move (a market sale, say) is saved when her pages are within 3 of the count. Opening her again, or another
retainer, starts these checks over. Every retainer read that is not saved logs a warning, never an information line,
and so does a later save that only passed because her pages were 1 to 3 off the count. A write where nothing changed on her since her last save in the same open session logs nothing at information level, keeps her existing `seenAt`, and does not rewrite `retainers.json`. Once she is dismissed back to `RetainerList` or after leaving the bell, automatic writes and manual refreshes preserve her last genuine `seenAt` so the status window ages naturally instead of staying at `just now`. Reopening the same retainer at a later bell visit updates `seenAt` again and restarts the first-read checks.

`inventory` and `completedRecipes` are the must-haves: if either throws, the write is skipped and
the error is logged. The six unlock lists, `jobLevels` (with `jobLevelsById`), `gearsets`, the
`character.level`/`character.classJob` pair (`characterLevel` in `errors`), `progress`, `unlockItems` and the retainer read
are each wrapped individually; a failure empties just that section and adds its name to `errors`. The retainer metadata
(0.10.0.0) is read apart from the retainer items: a failure keeps each retainer's last metadata and adds `retainerMetadata`;
an asking price that can't be read is left out of its `RetainerMarket` entry and adds `retainerMarketPrice`. Metadata is
only filled in for retainers whose items have been seen once, so a retainer never opened does not show up as empty.

## How it works

- Constructor injection of `IDalamudPluginInterface`, `IFramework`, `IClientState`, `IObjectTable`,
  `IPlayerState`, `IGameInventory`, `IDataManager`, `ICommandManager`, `IChatGui`, `IPluginLog`.
  (`IObjectTable` and `IPlayerState` are needed because Dalamud 15 moved `LocalPlayer` and the
  character name/world/content id off `IClientState`.)
- `IFramework.Update` handler checks the interval, builds the snapshot on the framework thread
  (inventory via `IGameInventory.GetInventoryItems`, unlock bits via FFXIVClientStructs), then
  serializes with System.Text.Json and writes on a thread-pool task.
- Every FFXIVClientStructs name used was checked against the `aers/FFXIVClientStructs` source and
  the shipped `FFXIVClientStructs.dll`: `QuestManager.IsRecipeComplete(uint)`,
  `QuestManager.IsGatheringItemGathered(ushort)`, `PlayerState.Instance()->IsFishCaught(uint)`,
  `IsMountUnlocked(uint)`, `IsOrchestrionRollUnlocked(uint)`, `UIState.Instance()->IsCompanionUnlocked(uint)`,
  `RetainerManager.Instance()->GetActiveRetainer()`, `InventoryManager.Instance()->GetInventoryContainer(...)->IsLoaded`,
  `PlayerState.Instance()->ClassJobLevels` (`Span<short>`, 35 entries, index = `ClassJob.ExpArrayIndex`),
  `RaptureGearsetModule.Instance()`, `->Entries` (`Span<GearsetEntry>`, 100 entries), `->IsValidGearset(int)`,
  `GearsetEntry.Id` / `.NameString` / `.ClassJob` / `.Flags` (`GearsetFlag.Exists`) / `.Items` (`Span<GearsetItem>`, 14 entries),
  `GearsetItem.ItemId`, and the `GearsetItemIndex` enum for slot names.
- Current class and level come from Dalamud's `IPlayerState.ClassJob` and `IPlayerState.Level`.

## Building and installing

See [INSTALL.md](../INSTALL.md) for full build, Dalamud dev-plugin setup, and reload steps.

## Verified in game

The plugin has run in game since 2026-09-17. Checked in the 2026-09-29 dump: every service
resolves and every section is written with `errors` empty.

`IsLoaded` on `RetainerPage1` does not flip back to false when the retainer window closes, and
`RetainerManager.GetActiveRetainer()` keeps returning the last selected retainer after dismissal
(earlier versions re-read and re-stamped that retainer on every automatic write until another
retainer was opened, leaving the status window stuck at `just now`). The plugin now gates retainer
reads on an active summoning-bell session (`OccupiedSummoningBell` with `RetainerList` closed) and
keeps `seenAt` unchanged across post-dismissal writes and unchanged polls while open.

Not measured: the per-write cost of iterating the Recipe sheet.

Item ids in `state.json` are base Item sheet row ids; `hq` and `collectable` are separate booleans.

## Test hook: open a recipe in the game's own Recipe Note

With automation triggers on (below), write a Recipe row id into
`%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\open_recipe.txt` while logged in. Within a second the plugin calls `AgentRecipeNote.OpenRecipeByRecipeId` and deletes
the file. The window that opens is the game's own crafting log, so the orange checkmark on the
recipe icon is ground truth for "completed", independent of what this plugin reports. Used on
2026-09-17 to validate the pipeline: recipe 547 (Dew Thread) showed the checkmark and the advisor
had called Diremite Web SAFE.

## Automation triggers: use an object, run a text command (0.3.0.0; opt-in since 0.11.0.0)

**Off by default (0.11.0.0, #15).** A fresh install only reads the game and writes the JSON files above. It
ignores `open_recipe.txt`, `interact.txt`, `command.txt` and `login.txt`: it does not read them, act on them or
delete them, and it logs one warning per file that appears (`interact.txt ignored: automation triggers are off`), so
whoever wrote it can see why nothing happened.

To turn them on, on a machine whose owner has agreed to it
([decision](../decisions/2026-09-27-plugin-triggers-need-consent.md)), either:

- run `/invadvisor triggers on` in game (`/invadvisor triggers off` turns them off again), or
- with the game closed, write `{"enableAutomationTriggers": true}` to
  `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\config.json`. The plugin reads this file only when it loads.

`config.json` holds that setting and `showHoverVerdicts`. For the triggers, a missing file, a file that can't be read, or
anything but `true` means off; the property names may be in any case. The command writes it atomically and, if it can't, leaves the setting as it
was and says so in chat. When triggers are turned on with the command, any trigger file written while they were off
is removed without being acted on (the log names each one), so an old request never runs late. Turning them off
also drops an interaction or login that is still in progress.

Two more files in the same folder, polled once a second while logged in (when triggers are on), each deleted as soon as it is read. They exist because synthesized keyboard input does not reach a game launched elevated, and a
mouse click on a crowded summoning bell selects the players standing on it.

- `interact.txt`: an object name, for example `Summoning Bell`. The plugin finds the nearest object
  with exactly that name in the object table and calls `TargetSystem.InteractWithObject` on it, as if
  it had been clicked. Nothing happens when none is nearby; the Dalamud log says so.
- `command.txt`: one text command starting with `/`, for example `/saddlebag`, `/invadvisor` or
  `/shutdown`. It runs through `UIModule.ProcessChatBoxEntry`, exactly as if typed into chat, so
  commands that ask for confirmation still show their dialog. It cannot send chat, because a line sent to
  other players by a program is a risk for the player's account, and no setting changes that (0.13.1.0; before,
  only lines not starting with `/` were refused). Refused, under every name the game's own command list gives
  them in the client's language:
  - messages: `/say`, `/yell`, `/shout`, `/tell`, `/reply`, `/party`, `/alliance`, `/freecompany`, `/pvpteam`,
    `/novice` (`/beginner`), `/linkshell` and `/cwlinkshell` with their numbered forms, and `/quickchat`;
  - `/emote` (`/em`), which sends your own words, and the rolls `/dice` and `/random`;
  - a file that is not one line starting with `/`.

  Every other command runs, including `/echo`, which only you see, and emotes such as `/wave`. A command that
  belongs to another plugin runs too, and this plugin cannot tell what that one does with it: a SomethingNeedDoing
  macro that sends chat still would. A refused chat command is one warning in `dalamud.log`, with the message left out:
  `command.txt refused, /tell sends chat to other players, which this file never does`.

Both write a line to `dalamud.log` (`Interacted with ...`, `Ran text command ...`). Since 0.8.1.0 (#55) `interact.txt` targets the object first, interacts without the line-of-sight check, and logs `Interacted with ... ; the game shows it open` only once the game reports an Occupied state (a Summoning Bell sets OccupiedSummoningBell). It tries once per file: if nothing opens within 3 seconds it logs one warning that the game refused, with the return value, and does not try again. Before 0.8.1.0 the success line was written whether or not anything opened. Checked on Dalamud 15.0.3.7, game 2026.10.06 (2026-10-15): the bell opened 3 times out of 3 from 3.6 yalms with the game in the background, and was refused from 8.2 yalms (out of range).

`login.txt` (0.8.1.0, #59) works before login, at character select: the plugin finds the character whose name starts with the file's text, sends the character list the same click event a mouse click sends, answers Yes to the "Log in?" prompt, and logs `login.txt: logged in as ...` once the character is in the world (or the step it stopped at, after 30 s to reach the prompt and 2 minutes to load). The game window can stay in the background. Tried 2026-10-15 12:31 with the game in the background: logged in after 43 s. Anyone who can
write to the plugin config folder can use them, which includes anyone with an SSH session as that
Windows user: install this version only on machines whose owner has agreed to that.

