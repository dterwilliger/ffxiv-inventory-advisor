# advisor v0: is this item safe to dump?

Refs #5. A read-only command-line pass over the bags and retainers that answers,
for every stack: which recipes consume this item, have I already completed all of
them (or are there none), and what is it worth. It never touches the game.

## Commands and flags

Every command has `--help`. Run them from the repo root as `python advisor/advisor.py ...`. Exit codes, JSON output and files are summarized in [SCRIPTING.md](SCRIPTING.md).

| Command | What it does |
|---|---|
| `cleanup` | One action per stack for recipe materials (food and potions only when a recipe uses them): CRAFT, LIST, VENDOR, DISCARD or USE, or KEEP for a cheap stack over 99. Grouped by who holds it, in the game's Sort order. [Details](#cleanup-mode) |
| `cleanup keep <item>` | Never offer this item for sale, in any command. Also a kind (`cleanup keep furnishings`, `cleanup keep topsoil`) or an amount (`cleanup keep <item> --stacks 3 --of 99`). `cleanup unkeep` (or `keep forget`) undoes each; `cleanup keep list` shows your answers. [Details](#keep-rules) |
| `verdicts` | Export cleanup and bagmess gear verdicts atomically to `verdicts.json` in the plugin config folder for in-game hover display (#16). |
| `plan` | The cleanup list as a numbered checklist for one session, checking bag space (venture rewards included) and depositing only where the storage layout says. Same options as `cleanup`, except `--csv`, plus `--layout` and `--ventures`. [Details](#plan-one-session-as-a-checklist) |
| `bagmess` | One action per piece of gear, BAG MESS order. [Details](#bag-mess-what-to-do-with-each-piece-of-gear) |
| `bagmess glamour yes\|no\|forget\|list <item>` | Record whether you want a piece's (or an outfit's) look. |
| `bagmess keep <item>` | Keep a piece of gear (a quest or keepsake piece): never an action or ASK again. `bagmess unkeep <item>` undoes it; `bagmess keep list` shows what you keep. |
| `coffers` | Which job to open each gear coffer on, checked against everything each job owns. [Details](#coffers-which-job-to-open-each-gear-coffer-on) |
| `shops <item>` | Who sells an item for gil, and what it trades for. [Details](#shops-who-sells-it-what-it-trades-for) |
| `ventures` | Rank 1-hour procurement ventures by how many new crafting-log recipes they unlock (`--retainer Name=JOB:LEVEL`, `--kind`, `--tier`, `--top`, `--json`). |
| `batch` | All unfinished crafting-log checkboxes craftable from current holdings (sub-crafts, craft order, pull list with screen positions, bag-space check). |
| `market` | Reprice diff for active retainer market listings and ranked candidates to fill empty market slots (`--world`, `--region`, `--no-market`, `--fresh`, `--slots`, `--keep-file`, `--answers`, `--json`). [Details](#market-reprice-listings-and-fill-empty-slots) |
| (no command) | The full per-item table: recipes that use each item, done or not, prices, verdict. [Details](#usage) |

Options for `cleanup` and `plan`:

| Flag | Meaning |
|---|---|
| `--state PATH` | state.json to read (default: the plugin's, `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\state.json`) |
| `--world NAME` | world or data center for prices (default: the character's world) |
| `--no-market` | no Universalis: no prices, and anything tradable is LIST |
| `--threshold N` | the old action rule: LIST only at N gil per unit or a stack worth 10N, VENDOR otherwise |
| `--keep-file PATH` | your keep answers (default `keep.json` in [your files folder](#your-files)) |
| `--all-recipes` | old rule: every recipe counts, not just the level-by-level crafting log |
| `--itemodr PATH`, `--no-positions` | where ITEMODR.DAT is for on-screen positions, or leave positions out |
| `--cache-dir DIR`, `--refresh-static` | where sheets and prices are cached; force re-downloading sheets (snapshot commands also refresh automatically when `gameVersion` changes; `shops` reads no snapshot and still needs `--refresh-static`) |
| `--json PATH`, `--csv PATH`, `--no-table` | also write JSON (and CSV, cleanup only); do not print |
| `--verdicts [PATH]` | cleanup only: also write `verdicts.json` atomically (default: the plugin's config folder) |
| `--layout PATH` | plan only: the [storage layout](#storage-layout) (default `layout.json` in [your files folder](#your-files), else the advisor's own `layout.json`) |
| `--ventures N` | plan only: bag slots to keep free for [venture rewards](#venture-rewards) (default 2 per retainer; 0 when no venture is out) |

Options for `bagmess`:

| Flag | Meaning |
|---|---|
| `--state`, `--world`, `--no-market`, `--cache-dir`, `--refresh-static`, `--json` | as for cleanup |
| `--window N` | only look N levels ahead for Best (default: every level up to 100) |
| `--role-lookahead` | only look ahead to your highest job in the same role |
| `--unlocked-only` | ignore jobs you have not unlocked |
| `--answers PATH` | your glamour answers (default `glamour.json` in [your files folder](#your-files)) |
| `--keep-file PATH` | the gear you keep, shared with cleanup's keep answers |
| `--no-table` | do not print |
| `--show-keep` | also list the pieces kept |
| `--no-legend` | leave out the BAG MESS legend |
| `--explain ITEM` | every step for one item, with the reason each one did or did not apply |

Options for `coffers`: `--state`, `--cache-dir`, `--refresh-static` and `--json` as for cleanup,
`--all-jobs` to name every job on each line instead of the first three, `--world` to price coffers
on another world or data center (default: the character's world), `--no-market` to skip the
price lookup, and `--keep-file` to read another keep file.

The flags of the full table (no command) are listed under [Usage](#usage).

### Your files

`keep.json`, `glamour.json` and `layout.json` are yours. On Windows they are in `%APPDATA%\ffxiv-advisor\`; elsewhere in `~/.config/ffxiv-advisor/`. On Windows a file that exists only under `~/.config/ffxiv-advisor/` is still read and written there.

## Keep rules

`keep.json` holds three kinds of answer. What it keeps is never offered for sale by `cleanup`, `plan`,
`market`, `coffers` or the hover line, which says why it is kept.

```json
{"keep": [5106], "kinds": ["furnishings", "topsoil"], "amounts": {"5825": {"stacks": 3, "of": 99}}}
```

| Command | Keeps |
|---|---|
| `cleanup keep <item>` / `bagmess keep <item>` | all of one item (`keep`) |
| `cleanup keep furnishings` | every housing item: furnishings, fixtures, rugs, paintings (`kinds`) |
| `cleanup keep topsoil` | every topsoil (`kinds`) |
| `cleanup keep <item> --stacks 3 [--of 99]` | that many units; the rest may be sold (`amounts`) |

An amount is filled from the largest stacks first, then bags, saddlebag, retainers. `cleanup unkeep
<item>` removes a whole-item keep first and leaves its amount or kind in place; run again, it removes the
amount. A file with only `keep` still loads. An older advisor that saves a keep answer drops `kinds` and
`amounts`, so add them only once every advisor you run reads them. Gear is kept whole. The plugin copies
all three into `state.json`, so reports run on a synced snapshot keep the same things.

## Cleanup mode

Refs #22. The one command to run while standing at a retainer:

```
python advisor/advisor.py cleanup                   # default state.json, prices from the character's world
python advisor/advisor.py cleanup --threshold 250   # the old rule: list only at 250 gil per unit (or 2,500 per stack)
python advisor/advisor.py cleanup --no-market       # offline: no prices, anything tradable is LIST
python advisor/advisor.py cleanup --json out.json --csv out.csv --no-table
python advisor/advisor.py cleanup --verdicts        # also write verdicts.json for in-game hover
python advisor/advisor.py verdicts                  # export verdicts.json directly (--out PATH to override)
python advisor/advisor.py cleanup keep "Copper Ore"     # never sell this item (also: unkeep <item>, keep list)
```

`verdicts.json` is `{"version": 1, "writtenAt": ..., "characterContentId": "...", "verdicts": {"<itemId>:nq|hq": {itemId, hq, name, action, summary,
marketMin, askPrice, ...}}}`, written the same way by `verdicts` and `cleanup --verdicts`. `marketMin` is the
cheapest listing. `askPrice` is what [the pricing rule](#market-reprice-listings-and-fill-empty-slots) asks for one,
and a sell `summary` reads `List at N gil` with it; it is null, and `summary` says `no price`, with `--no-market`, when the
lookup failed, and for anything the advice does not offer for sale. Materials carry cleanup's action, and every
other stack in bags, saddlebag, retainers and market boards gets one too ([what each entry holds](SCRIPTING.md#verdictsjson-output)). Gear
carries bagmess's (KEEP, RETRIEVE, ARMOIRE, DRESSER, OUTFIT, ASK, EXPERT, DESYNTH, LIST, VENDOR, DISCARD, STORED) plus
`askLook` (`true` when any copy asks the look question or is OUTFIT, `false` otherwise),
using your glamour answers (`--answers`) and keep file. The game's hover does not say which copy is under the cursor,
so copies of one gear item share an entry: `action` is the one that loses the least, and `summary` lists each when they
differ, a confirmed armoire or dresser copy included. When the crafting recipes, job levels or gear sets could not be
checked, advice to get rid of a piece reads `Not checked` and its `action` is ASK. `characterContentId` names the
character the advice is for (left out when the snapshot has none); the plugin hides another character's advice. If the
gear sheets cannot be had, the materials are still written and a warning says gear was left out.

What it covers (#41, Daniel 2026-09-29): every SAFE item in bags, saddlebag and retainers that is
a recipe ingredient. **Food and potions** (item category Meal or Medicine) are in only when a recipe
uses them, and then they get the same action as any other ingredient (Daniel, 2026-11-24:
the advisor gives no advice on what to eat or drink). Before that, cleanup covered
every food and potion and said USE, "nobody buys it: use it", where another item would be DISCARD.
Food and potions already on a market board still show in the listed group, so it matches the board.
**Gear is never in cleanup**, even when a recipe uses it (a Blunt weapon for its
Vintage recipe): anything with an equip slot belongs to `bagmess`, which keeps the pieces an
unfinished crafting-log recipe needs. Minions, orchestrion rolls, furnishings and other unlock
items stay out until they have their own reasons (#12).

Also covered (#12, 2026-10-01): items no recipe uses that an NPC sells for gil any time, with no
quest, achievement or seasonal event in the way. Letting them go costs only gil, and the notes say
where to buy them back: `rebuy for 80 gil from Alaric (Old Gridania) and 22 other vendors`. The
named vendor is one with a known place outside the housing districts whenever there is one. Any
row already in the list gets the same note when it is rebuyable. Vendors sell normal quality only,
so an HQ stack never counts as rebuyable and gets no note. And it only counts when the round trip is
cheap: buying one back may cost at most 1,000 gil more than selling one earns after the 5% market tax
(Daniel, 2026-10-01; `REBUY_MAX_LOSS`). Flawless Band (rebuy 30,000, sells for 999) stays kept.
Food and potions no recipe uses stay out even when a vendor sells them. With no market price the vendor price itself may be at
most 1,000. Stacks already on a market board are always shown, so the list matches the board. `--no-shops` leaves these out
and skips the shop sheets. **Never in cleanup**, rebuyable or not (Daniel, 2026-10-01): fishing
tackle (some fish only bite on one bait), every grade of Dark Matter and Glamour Dispellers
(supplies in regular use; how big a working stack to keep is #52).

Items that teach something when used (#12 step 3, plugin 0.8.0.0): minions, mounts, Triple Triad
cards, orchestrion rolls, emotes, hairstyles, bardings and the rest. The plugin asks the game, through
Dalamud's IUnlockState, whether each one is learned. Already learned: it can go, with the note
`already learned`; a card nothing else takes is `VENDOR` to the Triple Triad Trader for its MGP, which
`plan` lists as its own step. Not learned yet: **USE**, `not learned yet: use it to learn it`.

The plugin also asks about every item a recipe makes from something you hold. An item that nobody can
craft, whose recipes all make something that teaches, and one of them something you have not learned,
goes to **Keeping for later** with the reason: a Faded Copy of Hubris is kept because the Hubris
Orchestrion Roll is not learned yet. A Blank Orchestrion Roll is not kept for this, because a
carpenter can make another. Once the roll is learned, the faded copy can go like any other ingredient.
A dump older than 0.8.0.0 has no such data, and these items are handled as before.

The output is shaped for the retainer window:

- Rows are grouped by who holds them: **Bags** (Inventory1-4 merged), **Saddlebag** (all
  four saddlebag containers), then each retainer by name (its seven pages merged), then
  **Already listed on market boards** for stacks that exist only on a retainer's board.
  A stack split between a retainer's bag and its board stays with the retainer, with the
  board quantity noted in `where` ("Kitaret, 20 on board").
- Within a group, rows follow the in-game Sort button (research on #23): the
  `ItemSortCategory.Param` bucket, then `ItemUICategory` OrderMajor and OrderMinor, then
  item level descending, name, item id. Press Sort in game and read the list top to bottom.
  No page numbers, because the dump's internal pages do not match the tabs on screen (#21).
- Columns: item, qty, hq, where, vendor (unit), market min (unit, with world/dc/region
  marker), stack value (qty times market min), action, notes (CRAFT rows, see below).
- The action rule, Daniel's (2026-09-27, #43), the same as bagmess: **LIST** whenever the
  market board takes the item, whatever the price; **VENDOR** only when it cannot be listed
  and a vendor pays; **DISCARD** when nobody takes it. **USE** is only for an item that
  teaches something not learned yet (see above). Untradable items are never LIST. `--threshold N` brings back the
  2026-09-19 rule (LIST at N gil per unit or a stack worth 10N, VENDOR otherwise).
- Troll listings (#43): when the cheapest listing is in nine figures (100,000,000 gil or
  more) and more than ten times the recent sale average, the average stands in for it
  (`avg dc` in the market column) and the notes say which listing was skipped. Daniel's rule
  (2026-10-01): a troll is nine figures, and only when that is far above what the item sells
  for, because some items really do sell for nine figures. With no sale history the listing
  stands. The price to list at is the hover line's and `market`'s, from the pricing rule.
- Outlier listings: when the cheapest listing is below 100,000,000 gil, at
  least 10,000 gil (`OUTLIER_MIN`), and more than ten times the recent sale average
  (`OUTLIER_FACTOR`, preferring the listing's own scope, then `world`, `dc`, and `region`
  for the same quality), the listing price and scope stay unchanged (preserving the nine-figure troll
  rule) and an informational note is emitted in `marketNote` and appended to `notes`, such
  as `outlier listing (689x world sales average 1,451)`. Listings under 10,000 gil, listings
  without sale history, and legitimately expensive items within 10x of their sales average
  are not flagged.
- Keep answers (#41): [keep rules](#keep-rules) take things off the sell actions (`--keep-file`), and the
  footer names what was kept. Gear is kept with `bagmess keep <item>` instead (#9), in the same file.
- A LIST row whose unit price is under 100 gil is `KEEP` when every spare stack of the item in that place
  is over 99: a listing holds 99, and part of a cheap stack is not worth a market slot.
- A header says how old `state.json` is, who and which world, which retainers and which
  saddlebag containers are in the dump (or `empty` when opened and empty, `not read` when
  unread), and how many recipes are completed, with a WARNING line when the file is older
  than 10 minutes or has not read the saddlebag in this
  session (open it once in game; an empty saddlebag with `saddlebagLoaded: true` from
  plugin 0.11.6.0+ does not trigger this; 0.11.4.0 and 0.11.5.0 wrote true from login, so
  with them an unread saddlebag is not caught). Every command that depends on the saddlebag
  (`cleanup`, `plan`, `verdicts`, `coffers`, `ventures`, `bagmess`, `batch`, `market`, and
  the unfiltered default table) warns the same way instead of answering as if it had
  searched the saddlebag.
  A footer totals the actions and the stack value of the LIST rows (the listed group is
  reported separately and not counted).

The output looked like this on 2026-09-19, under the old action rule:

```
cleanup: state.json written 2 min ago (2026-09-19T18:29:45Z); Fixture Character @ Gilgamesh
retainers in dump: Quill'keeper, Kitaret, Ironkeeper; saddlebag: none
1465 recipes completed; prices: Gilgamesh; threshold 100 gil/unit (LIST at >= 100/unit or stack >= 1,000)

== Bags (9 stacks) ==
item                    qty  hq  where  vendor  market min  stack value  action
----------------------  ---  --  -----  ------  ----------  -----------  ------
Animal Sinew              3      Bag         1     1 world            3  VENDOR
Blue Yarzon Leg           7      Bag         1    96 world          672  VENDOR
Enchanted Electrum Ink    1      Bag         1   400 world          400  LIST

== Ironkeeper (19 stacks) ==
item                    qty  hq  where       vendor  market min  stack value  action
----------------------  ---  --  ----------  ------  ----------  -----------  ------
Mythril Sand             28      Ironkeeper       1   380 world       10,640  LIST

== Already listed on market boards (25 stacks) ==
item                qty  hq  where         vendor  market min   stack value  action
------------------  ---  --  ------------  ------  -----------  -----------  ------
Cloud Cutter          1      Quill'keeper       2  6,500 world        6,500  LIST

actions: LIST 11, VENDOR 17; LIST stack value 95,652 gil; already listed: 25 stacks
```

`--json` writes `{"meta": {...}, "groups": [{"name", "items": [...]}]}` and `--csv` one row
per stack with a `group` column. `--state`, `--cache-dir`, `--world`, `--refresh-static`
and `--no-table` mean the same as below.

## Plan: one session as a checklist

Refs #30. `python advisor/advisor.py plan` (same options as `cleanup`, except `--csv`, plus `--layout` and `--ventures`) turns the cleanup list into
numbered steps, checking bag space (140) at every one:

1. **Sell from your bags**: VENDOR and DISCARD stacks, except stacks a craft uses or adds to.
2. **Deposit**, only when the bags would not fit the withdrawals and the venture rewards: bag stacks of ingredients that
   nothing today uses or sells, and only where the [storage layout](#storage-layout) puts that kind
   of item. A place already holding the item takes it first (no slot used), then the place with the
   most free slots (175 for a retainer, 70 for the saddlebag, 140 with the premium one). When every
   place for that kind is full, the plan does not pick another retainer: it lists the stack under
   "Decide where these go", grouped by kind with the reason (`crafting materials (Ironkeeper is full)`),
   and only as many stacks as the slots still missing after everything that fits has been placed. A retainer with nothing at all in the dump is never a target;
   the plan warns instead, because it was probably never opened.
3. **Withdraw**: the craft ingredients the bags do not already hold, per retainer and saddlebag,
   totalled across crafts, largest holder first.
4. **Craft**, grouped by crafter, new checkboxes first. When everything cannot fit at once, the
   plan says to withdraw and craft one crafter at a time.
5. **Run cleanup again** for the selling pass.

The space needed is withdrawn stacks the bags do not have yet, plus products the bags do not hold,
plus 3 spare, plus the venture rewards.

### Venture rewards

Refs #14. A venture's rewards land in the player's bags when it is collected, not on the retainer
(Daniel, 2026-10-25), and an exploration venture brings back two stacks (Kitaret, 2026-10-26: 10
Allagan Silver Pieces and 4 Tumbleclaw Weeds). So the plan keeps 2 bag slots free per retainer in
the dump (6 for Daniel's three) on top of what the crafts need, and deposits to make that room.
Retainers keep no room for ventures: they can be filled to 175. `--ventures N` sets the number of
slots instead, for example `--ventures 0` when no venture is out.

The bag line says it: `bags: 131 of 140 used; the crafts need 7 free (...), and venture rewards 6
more (they land in the bags)`. When the bags have fewer free slots than that right now, the plan
warns near the top, before anyone collects and resends the ventures at the bell: sell and deposit
first, or, when even the plan's selling and depositing would not make the room, make room by hand.

### Storage layout

Refs #13. Daniel keeps his storage in a layout: bag-only items stay in the bags, one retainer holds
gear and material overflow, one crafting materials, one cooking materials. Before this, plan sent
Grade 6 Dark Matter and a Saurian Tabard to the cooking retainer because it had the most room.

The retainer names in this repo (Kitaret, Ironkeeper, Quill'keeper) are made up. Your own
layout, with your retainers, lives outside the repo in [your files folder](#your-files), so the plan
uses it when present instead of the example below.

The layout is one JSON file the plan reads: `layout.json` (`--layout PATH`).
While that file does not exist, the plan uses the advisor's own [`layout.json`](layout.json) and says
so near the top (`storage layout: the default ...`); copy it there to change it. Editing the file changes the plan's advice with no
code change.

- `places` maps a kind of item to where it lives, as a list. `Bag` means it stays in the bags and is
  never deposited, `Saddlebag` is the chocobo saddlebag, and any other name is a retainer.
- `items` puts single items into a kind, by name (`*` matches anything, case does not matter), and
  wins over everything else. A kind named here must have places.
- Every other item gets the first kind that fits, in this order: `gear` (anything you can wear),
  `materia`, `consumables` (food and potions), `fishing tackle`, `cooking materials` (ingredients
  Culinarian uses in more recipes than any other crafter), `crafting materials` (any other
  ingredient), `other`. A kind with no places uses the places of `other`.

The default (an example layout):

| Kind | Where |
|---|---|
| bag: every Dark Matter, Glamour Dispeller, Phoenix Down, Cordials, tickets | stays in the bags |
| gear, materia, other | Kitaret |
| consumables, fishing tackle | Saddlebag |
| cooking materials | Quill'keeper |
| crafting materials | Ironkeeper |

Kitaret's material overflow (mats Daniel no longer needs that wait for board space) is not a kind
of its own: the plan never deposits those, because they are LIST stacks in cleanup.

## BAG MESS: what to do with each piece of gear

Refs #33. `python advisor/advisor.py bagmess` goes through every piece of gear in the armoury
chest, bags, saddlebag and retainer bags and gives each one action. The goal is free space,
the armoury chest first. Cleanup handles crafting materials and bagmess handles gear, so the
two lists do not overlap.

The philosophy is Banesworth's, from "FFXIV: How to Manage Your Inventory" on Late to the Party
Finder (https://latetothepartyfinder.com/how-to-manage-your-ffxiv-inventory/): "BAG MESS (Best,
Armoire, Glamour, Materia, Expert delivery, Synthesis, Sell)". Each piece goes down the list
and the first step that applies is its action.

| Step | Action | What the tool means by it |
|---|---|---|
| B, Best | KEEP | Best right now is the game's own Equip Recommended Gear pick for each job (plugin 0.5.0.0; Daniel, 2026-09-29: tie into the game's systems). The game only sees the armoury chest and equipped gear, so a piece in the bags, a retainer, the armoire or the dresser counts only when our ranking puts it above the game's pick. If the game had candidates and picked nothing (a shield for a two-handed job), nothing is best in that slot. For future levels, gear the game cannot see, and jobs without a current record, our ranking follows the Gearsetter plugin's order: weapon damage, scaling gear, the job's main stat (crafters and gatherers: their three stats), Vitality, equip level, defense, item level, with HQ bonuses included (substats left out: the game ignored them in a live test). The default errs on the side of keeping (Daniel, 2026-09-27): a piece is kept if it is the best piece you own for any of your jobs at its current level or at any later level up to 100 (80 for Blue Mage, 50 for Beastmaster). That covers current gear, every upgrade on the way up, and gear saved for later. Jobs you have not unlocked count from the level they start at (Samurai and Red Mage 50, Gunbreaker and Dancer 60, Reaper and Sage 70, Viper and Pictomancer 80, Blue Mage and Beastmaster 1), because each arrives with its own gear for that level. Ties are all kept: two different pieces with the same item level (and HQ or not) are both best, since substats decide between them; a second copy of the same item is a duplicate, not a tie. The piece also has to suit the job: crafting stats for crafters, gathering stats for gatherers, the job's main stat for combat jobs; when a job owns nothing that suits it in a slot, the piece its own gearset uses is kept anyway. Narrowing is opt-in: `--window N` looks only N levels ahead, `--role-lookahead` only up to your highest job in the same role, `--unlocked-only` ignores jobs you have not unlocked. The copy you are wearing always stays. |
| R, Recipe | KEEP | An unfinished level-by-level crafting-log recipe needs it, directly or further down (#41: a Blunt weapon for its Vintage recipe). The same check cleanup uses for OPEN. Cleanup never lists gear, so bagmess keeps these itself. Comes right after Best. |
| K, Kept | KEEP | You keep it: `bagmess keep <item>` (#9: quest and keepsake pieces that came back as ASK on every review). It is stored by item id in the same file as `cleanup keep` (`keep.json`, `--keep-file`), so it survives every new dump. Every carried copy is KEEP, even one that Best or Recipe would keep anyway, and the piece is never listed in its group (not even with `--show-keep`): it is named once, on the `kept: ...` line at the end. A piece you are wearing stays "wearing it", and a copy in the armoire or dresser keeps its RETRIEVE or STORED verdict. `bagmess unkeep <item>` stops keeping it; `bagmess keep list` shows what you keep. |
| A, Armoire | ARMOIRE | The armoire takes it (the `Cabinet` sheet). Only one copy goes in. Without a complete armoire read (plugin 0.9.0.0 marks one `complete`, #42) the piece is ASK, "armoire not read": a copy may already be in the armoire, and that decides between ARMOIRE and the steps below (EXPERT, DESYNTH, sell). The header gives the armoire count with the age of the read it comes from (`armoire: 148 items, seen 3 days ago`), says "not confirmed complete" for a list from an older plugin, and "no complete read yet" when there is none. Using the armoire at an inn loads it in full. |
| G, Glamour | DRESSER | You said you want its look: `bagmess glamour yes <item>`. Answers live in `glamour.json`. `glamour no <item>`, `glamour forget <item>` and `glamour list` do what they say. |
| M, Materia | (side step) | Listed on any piece it applies to, whatever the action: convert gear at 100% spiritbond, and retrieve melded materia before a piece leaves. |
| E, Expert delivery | EXPERT | Only gear the Grand Company accepts; otherwise the step is skipped (Daniel, 2026-09-27). That is Grand Company rank 6 or higher (the tab is hidden below that), a green, blue or pink name (Rarity 2, 3, 7) and a vendor sell price (Item.PriceLow above 0). Seals come from GCSupplyDutyReward for the item level. Checked in game on 2026-10-01 against the Expert Delivery list with Show All Items: all 286 armoury pieces agreed, every seal count matched. Gearset, HQ, melded and untradable pieces are accepted, and so are Calamity Salvager gear (24 augmented tomestone pieces) and off-hand crafting tools (6 Militia tools), although the wikis and AllaganLib say otherwise. The rank comes from plugin 0.7.0.0; an older dump assumes rank 6 and the trace says so. The seal cap per rank is not modelled: the game warns before it throws the excess away. |
| S, Synthesis | DESYNTH | The item can be desynthesised (Item.Desynth), the quest Gone to Pieces is done, and the crafter that repairs it (ClassJobRepair) is level 30 or higher, the same check AutoRetainer makes. The piece's level never blocks: since patch 5.1 desynthesis cannot fail, a low skill only lowers the results. Equipped, gearset, melded, unique and untradable pieces are allowed behind a confirmation. Checked in game on 2026-10-01: the Desynthesis window listed the same 45 pieces with the same classes on the Main Hand/Off Hand and Equipped pages. The quest comes from plugin 0.7.0.0; an older dump assumes it is done and the trace says so. |
| S, Sell | LIST, VENDOR, DISCARD | LIST whenever the market board takes the piece, whatever the price (Daniel, 2026-09-27). VENDOR only when it cannot be listed and a vendor pays for it. DISCARD when nobody takes it. With `--no-market`, every tradable piece is LIST. |
| | OUTFIT | The piece belongs to an outfit glamour (MirageStoreSetItem; Daniel, 2026-09-29, #39): register it in the glamour dresser with the rest of the outfit. Since 7.4 pieces can be added one at a time. The note names the outfit and the empty slot: for an outfit not in the dresser yet it also says how many of its pieces you have. A piece whose slot in the registered outfit is already filled (NQ or HQ) is not OUTFIT; it goes on down the list (#10). `glamour no <item>` or `glamour no <outfit name>` lets it go on down the list. Armoire items never go to the dresser. Only the slots the plugin reports as filled (0.6.0.0, `IsSetSlotUnlocked`) count as stored; without that information, outfit pieces never compete. |
| | RETRIEVE | A piece in the armoire or glamour dresser (plugin 0.4.0.0, #36) is the best piece a job has at its current level, no carried piece covers that slot, and it carries the stats the job uses. Take it back out. Stored pieces that are only best later stay stored (STORED), and a stat-less glamour piece is never retrieved. Stored pieces compete for Best like carried ones, so a carried piece that a stored one beats becomes surplus. A carried copy of an item already in the armoire skips the armoire step, and armoire items never go to the dresser (they glamour from the armoire). A carried copy of an item already in the dresser skips the dresser step (Daniel, 2026-09-29). |
| | ASK | Nobody would buy it, so it would be discarded, and you have not said whether you want the look. `glamour yes` sends it to the dresser, `glamour no` makes it DISCARD, `keep` keeps it (step K). |

The output starts with this legend (`--no-legend` hides it). After it come:

- **The groups:** armoury chest (in the game's slot order), bags, saddlebag, then each retainer.
- **The rows:** each group shows the pieces to move out. Pieces kept as best are counted but
  not listed; `--show-keep` lists them.
- **Convert to materia:** every piece at 100% spiritbond, kept or not.
- **Gearsets to update:** slots where you own a better piece than the one the gearset saves.
- **A footer:** action counts, slots freed and total seals, then the `kept` line naming the gear you keep.

`--explain <item>` prints every step for one item, with the reason each one did or did not
apply:

```
Manderville Cane (item level 615, equip level 90, MainHand; WHM) in Armoury MainHand: ASK
  B no   not best: Diadochos Cane HQ (IL 640, Armoury MainHand) beats it for WHM 100
  A no   the armoire does not take it
  G no   not asked yet; `bagmess glamour yes <item>` makes it DRESSER
  M no   no materia to convert or retrieve
  E no   white or purple name, no expert delivery
  S no   cannot be desynthesised
  S yes  ASK: nobody buys it: `glamour yes` sends it to the dresser, `glamour no` discards it, `keep` keeps it
```

"Not best" names the piece that beats it, its item level and where it is (bags, armoury,
saddlebag, or a retainer and page), for each job that could use it (#11). For a job still below
the piece's equip level, that is the piece that wins once the job reaches it, for example
`Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7) beats it for RDM at 70`.
"Cannot wear it until level N" only appears when that level is past how far the job looks
ahead (`--window`, `--role-lookahead`, or a job's level cap). The report's location column
also names the retainer page.

The expert delivery and desynthesis rules were checked against the game's own lists on 2026-10-01 (#33).
(Two earlier gaps are closed: the armoire and glamour dresser contents are read since plugin 0.4.0.0,
and "best" follows the game's own Recommended Gear since 0.5.0.0, both in #37.)

## Coffers: which job to open each gear coffer on

Refs #12. `python advisor/advisor.py coffers` lists every unopened gear coffer in the bags,
saddlebag and retainers, and says which job to open it on, the slot it fills, its item level and
what it replaces. Checking gearsets alone once missed a better Red Mage
weapon on a retainer, and the White Oak weapon coffer was opened on Red Mage for nothing (10-26).

```
White Oak Weapon Coffer (IL 385) (Bags): level 70, weapon, IL 385
  NO JOB GAINS: 6 jobs already have as good or better; 13 jobs are below level 70. Instead: keep it for DRG (61 now): an upgrade once DRG reaches level 70
  later: DRG (61) once it reaches 70, +115 IL; WAR (55) once it reaches 70, +255 IL; PLD (55) once it reaches 70, +165 IL; and 10 more
  already covered: WHM (100) has Diadochos Cane HQ (IL 640, Armoury MainHand); DNC (92) has Augmented Twin Moons (IL 660, Armoury MainHand); GNB (90) has Hyperion (IL 560, Armoury MainHand); and 3 more
Skyruin Weapon Coffer (IL 710) (Bags): level 100, weapon, IL 710
  OPEN ON WHM (100): Skyruin Cane (IL 710) for the weapon slot, replacing Diadochos Cane HQ (IL 640, Armoury MainHand), +70 IL
```

How it decides:

- **What the coffer gives.** The sheets do not list a coffer's contents, but its description gives
  the slot, the level and the item level ("Required level: 70. IL: 385. Weapon type determined by
  current job or class at time of opening"). The jobs it can serve are the ones some item of that
  slot, level and item level fits (so a pre-Dawntrail coffer has nothing for Viper). The piece is
  named when an item at that level shares the coffer's name (Skyruin Cane, Figment of Sweetness);
  otherwise it is "an IL 385 weapon". Crafters and gatherers only count when the coffer's own
  pieces name them. Coffers whose contents do not depend on the job (a complete armor set) are
  listed at the end with their description.
- **What each job already owns.** Every piece for that slot the job can wear and whose stats it
  uses, wherever it is: equipped, armoury chest, bags, saddlebag, every retainer, the armoire and
  the glamour dresser. The highest item level is what the coffer would replace (for rings, the
  weaker of the best two). A job that owns the same item level or higher is never recommended:
  it is listed under "already covered" with the piece and where it is.
  A coffer you [keep](#keep-rules) gets no job and no sale.
- **Which job.** Of the jobs at or above the coffer's level, the one that gains the most item
  levels; the others that gain are listed after it. Jobs below the level are listed as "later".
- **When no job gains** (criterion 3), it says what to do instead, the first that applies: keep it
  for a job that will gain once it reaches the level; sell it unopened on the market board if it
  can be traded; open it and desynthesise the piece; sell it to a vendor; otherwise keep it or open
  it for the look. A coffer whose pieces carry no stats the job uses (the Figmental Weapon Coffer's
  item level 1 pieces) is only a look, and the line says so.
- **The price of a coffer to sell unopened** (#52). That line ends with its market price on the
  character's world from Universalis: the lowest listing and how old that listing data is (when the
  world was last uploaded), for example `Market price: lowest listing 3,079,855 gil on Gilgamesh,
  12 min old`. With nothing listed it gives the last sale and its age; with no data, or when
  Universalis cannot be reached, it says so. A troll listing is skipped for the sales average, as
  in cleanup; a sub-100,000,000 outlier listing (at least 10,000 gil and over 10x the recent sale
  average) keeps its lowest listing and appends the same `outlier listing (...)` note. Prices are
  cached for an hour in the cache directory.
- **The job that decided it is always named** (#52). "already covered" names three jobs and counts
  the rest, but a job covered only by a piece out of sight (a retainer, the saddlebag, the bags,
  the armoire or the dresser) always comes first, with where the piece is, even without
  `--all-jobs`: `RDM (61) has Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7)`. In the
  JSON, such a job has `"onlyElsewhere": true`.

Item level is the measure here, not the full BAG MESS ranking: most coffers' pieces are not named
in the sheets, so their stats are unknown.

## Market: reprice listings and fill empty slots

Refs #13. `python advisor/advisor.py market` reads the retainers' market listings and all storage
from state.json, asks Universalis for the live board on the character's world (`--world` for
another), and prints two lists. It never lists or reprices anything itself.

```
market: Fixture Character @ Adamantoise; prices: Adamantoise
market slots (3 free total): Kitaret 3 free

== Active listings: 2 total (1 OK, 1 to check/reprice) ==
  [OFF  ] Kitaret: Mythril Sand x10  900 -> 499  (cheapest 400, 2nd 500)

== Top listing candidates (showing 3 of 3) ==
  [material] Huge Stack Ore x90 @ Bags -> 50,000 (stack ~90g; thin board, 50,000 by the rule; only competitor 1; recent sales: none; region sales: none; sells for ~1 (cheapest listing, no recent sales))
  [material] Lonely Hide x5 @ Bags -> 50,000 (no price signal; thin board, 50,000 by the rule; no competitor; recent sales: none; region sales: none; no sales or listings, ranked last)
  [materia ] Savage Aim Materia V x2 @ Bags -> 6,999 (stack ~10,000g; cheapest 5,000, 2nd 7,000; sells for ~5,000 (cheapest listing, no recent sales))
```

- **The pricing rule** (the same as the SND reprice macro): same quality only (HQ against HQ),
  your own retainers left out, troll listings (100 million or more and over 10 times the recent
  sale average) skipped. With two or more other prices, one gil under the second cheapest but
  above the cheapest; never under the vendor price (then twice the vendor price).
- **Thin boards** (no other price, or only one) get 50,000 (`--empty-price`), Daniel's rule
  even when the only competitor asks 1 gil. The line says why: `thin board, 50,000 by the
  rule`, the only competitor's price (or `no competitor`), the recent sales on the world (or
  `none`) and the region's. **Cross-world exception:** a thin-board item is also looked up
  across the world's region (North-America for Gilgamesh; `--region` for another); when it
  has at least 3 recent same-quality sales there and their median is above 50,000, that
  median is the price (`by the cross-world exception`). With only 1 or 2 such sales it stays
  at 50,000 and the line says so (`region: 1 sale at 89,999, too few for the exception`). If
  that region lookup fails, the item is not priced rather than put at 50,000.
- **Active listings** are OK, OFF (listed at another price than the rule), CHECK (`state.json` holds no asking
  price for it, so open that retainer again) or not checked. Your asking price is the one the plugin saved
  (0.10.0.0 on), not one looked for on the public board.
- **Free slots** are 20 less the saved listings. When the game counts fewer listings than are saved for a
  retainer, the free slots follow the game's count and a warning names the retainer to open again.
- **Candidates** are unlisted, tradable stacks of 99 or less (`--allow-split` for more) that no
  open crafting-log recipe needs, that are not crystals, that [keep rules](#keep-rules) do not keep and
  that `cleanup` would not have you craft or use. Gear is offered only when `bagmess` would LIST it.
  They are ranked seeds, materials, materia, other things, then gear. Within a kind, by
  what the stack can really fetch: the median of recent same-quality sales, else the cheapest
  real listing, capped at the rule price. A stack whose board has neither ranks after every
  priced one, whatever its 50,000 list price. Ties go to a stack already on a retainer with free
  slots ("no move"). `--slots N` shows N
  candidates instead of one per free slot.
- **When Universalis fails.** Batches of 50 items that get 429 or 5xx are split in half down to
  single items. An item that still fails is shown as not checked, never priced as an empty
  board, and is not cached. After 4 failed requests in a row, or one with no answer at all, the
  run stops asking and says Universalis is unavailable. Answered boards are cached for 15
  minutes (`--fresh` asks again).
- **`--no-market`** skips Universalis: nothing is priced and the report says so.

## Shops: who sells it, what it trades for

Refs #12 (step 1). `python advisor/advisor.py shops <item> [<item> ...]` says, for each item:

- who sells it for gil and at what price (`Item.PriceMid`), cheapest first, with where they stand;
- how many more vendors sell it only behind a quest, an achievement or a seasonal event;
- what it trades for at an exchange (totems, potsherds, scrip tokens), and what it is traded from.

```
Bloodworm
  sold for 3 gil by Admiranda (Old Gridania), Evrardoux (The Pillars), Junkmonger and 9 more
Fiend Totem
  no NPC sells it for gil
  trades for 17 item(s) at Bertana, Rowena's representative: Axe of the Sephirot, ... and 11 more
```

A shop only counts when an NPC actually opens it. `advisor/shops.py` starts at every NPC and
follows the same menus the game does: shops listed directly on the NPC, "which shop?" menus
(TopicSelect), gates (PreHandler), scripted talks and their nested menus (CustomTalk,
CustomTalkNestHandlers), scrip-style exchanges (InclusionShop) and FATE vendors (FateShop).
`StateRequired` on GilShopItem is ignored: it holds patch numbers, not a lock. A shop with
`FestivalId` set only opens during a seasonal event, so it counts as locked.

Checked on 2026-10-01 against Teamcraft's extracted shop data: 6,669 of its 6,678 gil-sold
items match; the other 9 come from enemy NPCs, which this walk leaves out. Glamour Dispeller's
500 gil matched the game's own tooltip. SpecialShop costs below 100 are currency indices
(tomestones, scrips) and stay unresolved until step 4.

The sheets (about 30 MB, ENpcBase is most of it) download once into the cache, like the rest.

## CRAFT actions and the Keeping section

Refs #20. Cleanup is the one list: every stack gets exactly one action. Daniel's rules
(2026-09-24): crafting a single-purpose material always beats selling it, even when the
product only gets sold afterwards; sale price plays no part (the inventory-space preset).

A material is single-purpose when every recipe that matters for it makes the same product. The
recipes that matter are level-log recipes, plus any recipe (master included) whose product leads
on to a level-log recipe. Several recipe rows making the same item, one per job, count as one
product. Crystals are ignored, as ingredients and as materials.

- **CRAFT**: a single-purpose material the character can process now (job level from the plugin
  0.2.0.0 dump, any master book owned) that gets its ingredients in the share-out below. It
  applies whatever the verdict, so a material still needed downstream shows up here too. Stacks
  already on a market board are never CRAFT. The notes say `6x into Enchanted Gold Ink (ALC 50)`,
  `with your Hammerhead Shark` when another held material goes into the same craft, `NEW
  CHECKBOX` when the recipe has never been made, `master recipe` for a master step on the way to
  the log, `then sell it` when nothing needs the product, and `19 left, waiting for 16 Black
  Alumen` when the rest of the stack has to wait.

Ingredients are shared out in priority order (Daniel, 2026-09-24), counting everything held in
bags, saddlebag and retainers, because moving items is trivial. Crystals are not counted.

1. Checkbox crafts get one craft each, in turn: one is all a checkbox needs.
2. Every other unfinished level recipe reserves one craft's worth of each ingredient it uses
   directly, even the ones the character cannot make yet.
3. Processing crafts share what is left, all or nothing per recipe, aiming to use up the most
   limiting material stack: most slots freed first, then fewest contested ingredients, then the
   product with the higher vendor price. No partial crafts: 3 of 31 Peiste Skins frees nothing.

The live case that set this rule: 7 Black Alumen. Coeurl Fur (never made) gets 1, Raptor Skin
gets 3 and finishes its stack, Peiste Skin gets none and is LIST ("not crafted: waiting for 28
Black Alumen"). All 5 Basilisk Whetstones are reserved for 29 unfinished recipes, so Cactuar
Needle is VENDOR. The old co-ingredient WARNING is gone: the reserve replaces it.

- **LIST / VENDOR / DISCARD**: SAFE ingredients that are not CRAFT, as before. A single-purpose
  material that lost the share-out says why: `not crafted: waiting for 28 Black Alumen`.
- **Keeping for later**: a section after the groups for single-purpose materials that cannot be
  processed yet and are not safe to sell: level too low ("LTW 98, you are 57"), master book not
  owned, fewer than one craft's worth ("short by 1"), or "waiting for" other ingredients.

Crafting takes materials from the bags only, so withdraw CRAFT stacks first, craft, and run
cleanup again: the products that say `then sell it` show up as LIST or VENDOR on the next run.
The footer adds how many slots the crafts free and how many new checkboxes they tick.

## What it reads

1. **Primary:** `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\state.json`,
   written by the InventoryAdvisor Dalamud plugin in `plugin/`. It holds
   the inventory, the retainers and the list of completed recipe ids. A sample is in
   `advisor/fixtures/state.json`.
2. **Fallback:** `--itemfdr <path to ITEMFDR.DAT>` runs `tools/itemfdr_parse.py` on
   the game's item-finder cache. That gives the saddlebag and retainers with quantities
   (not the main bags or the armoury chest, which the file does not hold) but no
   completion data, so the `done` column reads `unknown` and the verdict can only be
   SAFE (no recipe uses it) or UNKNOWN (N recipes use it). The glamour dresser block
   is skipped because its quantities mean nothing.
3. `--completed <json>` supplies the completed-recipe list separately: either a bare
   JSON list of recipe row ids or an object with a `completedRecipes` key. It works
   with either input above and overrides what state.json says.

Static data is the English sheets from xivapi/ffxiv-datamining (`Item`, `Recipe`,
`RecipeLevelTable`, `RecipeNotebookList`, `SecretRecipeBook`, `CraftType`,
`ItemUICategory`, `ItemSortCategory`), cached in the cache dir and refreshed automatically
when `state.json`'s `gameVersion` changes (keeping cached copies if offline). `shops` reads no
snapshot and still uses `--refresh-static`. Prices come from the
Universalis aggregated endpoint, cached for one hour.

## Usage

```
python advisor/advisor.py                              # reads the default state.json
python advisor/advisor.py --state advisor/fixtures/state.json
python advisor/advisor.py --itemfdr "path\to\FFXIV_CHR.../ITEMFDR.DAT" --completed done.json
python advisor/advisor.py --only-safe --container Inventory
python advisor/advisor.py --json out.json --csv out.csv --no-table
```

Options:

| Flag | Meaning |
|---|---|
| `--state PATH` | state.json to read (default: the InventoryAdvisor path above) |
| `--itemfdr PATH` | parse ITEMFDR.DAT instead |
| `--completed PATH` | completed recipe ids as JSON |
| `--world NAME` | world or data center for prices; default is the character's world from state.json, else `Aether` |
| `--cache-dir DIR` | where sheets and market answers live (default `~/.cache/ffxiv-advisor`), with `static.pickle`, `gear.pickle` and `shops.pickle`, stored copies of the parsed sheets that are remade when a sheet, the game version or the advisor changes, and are safe to delete |
| `--refresh-static` | force re-downloading the sheets (snapshot commands also refresh automatically when `gameVersion` changes; `shops` reads no snapshot and still needs `--refresh-static`) |
| `--no-market` | skip Universalis entirely; verdicts still work offline once the sheets are cached |
| `--only-safe` | show only SAFE rows |
| `--container X` | keep only containers whose name, or whose retainer's name, starts with X; repeatable or comma-separated (`Inventory`, `Inventory2`, `Retainer`, `Crystals`, a retainer name) |
| `--json PATH`, `--csv PATH` | also write the result; JSON includes every consuming recipe with its done flag |
| `--no-table` | do not print the table |

Requires Python 3.11+ and nothing outside the standard library.

## The table

One row per item and HQ flag, quantities totalled across every bag and retainer that
matched the container filter. Columns: item, qty, hq, category, uses (count of recipes
that consume it), done (how many of those are completed, or `unknown`), up to three
not-yet-completed recipes with job and level (lowest level first), vendor sell price,
market minimum listing (with the scope it came from: world, dc or region; `n/a` when
Universalis lists the item as unmarketable; `-` when nothing is listed), daily sale
velocity, verdict.

Verdicts:

- **SAFE**: no level-log recipe needs it, or every level-log recipe that needs it is already completed.
- **OPEN**: at least one level-log recipe that needs it is not completed. The first example is the
  lowest-level open recipe.
- **UNKNOWN**: level-log recipes need it and there is no completion data.

"Needs it" follows the item through everything it crafts into; see the two sections below.

Daniel's rule: list or vendor; discard only when unsellable. The verdict says whether an
item is free to go; what to do with it is the cleanup mode's action column above.

Rows are sorted so the safest come first: SAFE, then UNKNOWN, then OPEN; within a
group by number of open recipes, then number of uses, then name. An item that is itself
craftable but never an ingredient (most gear) simply shows uses 0. Every item is treated
the same way; there is no special casing for gear, materia or crystals.

## Notes

- The datamining repo moved its CSVs into `csv/en/` in 2026; the old `csv/Item.csv` path
  returns 404. The loader also accepts the older three-row header layout.
- The `RecipeNotebookList` column inside `Recipe.csv` is 0 for every row; the notebook
  page comes from the `RecipeNotebookList` sheet instead.
- Universalis: aggregated prices in batches of 100 ids and live boards in batches of 50, `User-Agent: ffxiv-inventory-advisor/0.1`, a short
  pause between batches, 429 retried with backoff, 404 treated as "nothing listed". A
  network failure prints a warning and the verdicts still come out without prices.

## Tests

```
python -m pytest advisor
```

Runs fully offline: the sheets are tiny hand-written CSVs and the Universalis fetchers
are monkeypatched.

The tests stay away from your own files. `advisor/conftest.py` points `APPDATA` and the home folder
at a temporary folder before any advisor code loads, so a test that forgets to pass a path does not
write over your advice, keep, layout or glamour files. Every `advisor/test_*.py` starts with
`from advisor import conftest`. To run the tests against an older version of the advisor, copy
`conftest.py` along with them: without it they stop at that import and nothing runs.

## Only the level-by-level crafting log counts (decided 2026-09-24, #20)

The goal is every checkbox on the level pages of the crafting log. Master recipes, housing,
dyes and the other special tabs have no checkbox: the plugin asks the game about every recipe,
and all 1,465 completed ones in the reference dump are on level pages, none of the 3,459 master
recipes. So those recipes are never targets. They still count as steps: an item stays OPEN if
any unfinished level recipe is reachable from it through any chain of recipes, master recipes
included, and for that every player is assumed to own every master book. Six level-50 recipes
(Tidal, Levin and Ice Barding, Magic Broom, Nana Bear, Model Magitek Bit) need an ingredient
only a master recipe makes; the trace covers those and anything deeper without a hand-made list.

A recipe is on a level page when its `RecipeNotebookList` row is 0-319 (crafter index times 40
plus the level band). The `log` column counts the level-log recipes reached; `uses` still counts
every recipe. On the live dump this took the cleanup list from 24 to 167 stacks: Mortar,
Palladium Ingot and Hagnos Cloth feed only special or master recipes, and Bronze and Steel
Ingot's level recipes are all done.

`--all-recipes` restores the old rule where every recipe counts (decided 2026-09-17, now
replaced). Under it, an open recipe behind a master book the character does not own is counted
in the `gated` column and labelled `[needs Master Alchemist II]`; `--ignore-book-gated` stops
those blocking SAFE. Level recipes never need a book, so gating means nothing by default.

`--only-ingredients` keeps only items that at least one recipe consumes, whatever their category. Combine with `--only-safe --container Inventory` for the bag cleanup list, or just run `cleanup` (above), which does that across bags, saddlebag and retainers.

## Downstream uses (decided 2026-09-19)

SAFE means nothing is open anywhere downstream, not just one step. The advisor follows what an
item crafts into: Dodore Wing makes Dodore Leather (done), but five recipes that use the leather
are not, so the wing stays OPEN and the example reads `via Dodore Leather: Uraeus Coat (LTW 50)`.
The `down` column counts recipes reached through intermediates. `--direct-only` restores the
one-step rule for comparison. Credit: a second player spotted this on the first live run.

### On-screen positions in cleanup mode

When the character folder's `ITEMODR.DAT` is found (or `--itemodr` points at it), the `where`
column adds the position the game draws the item at: `Bag t3:20` is bag 3, slot 20 (rows of
five, counting left to right, top to bottom); `Saddle L5` / `R5` are the saddlebag's left and
right pages, `PL5` / `PR5` the premium pages; `Ironkeeper t1R:9` is retainer tab 1, right grid,
slot 9, because the retainer window shows two 35-slot pages side by side on each tab (checked
13 of 13 on 2026-09-29, #21). `--no-positions` turns it off. Positions come from the display order the game saved at its last write of that file, so
after moving items around, log out or wait for the game to save before trusting them.
