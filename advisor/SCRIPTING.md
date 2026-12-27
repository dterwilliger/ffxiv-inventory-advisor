# For AI agents and scripts

The advisor is a command line program with file input and file output. No server, no MCP, no prompts: every command runs to completion on its own. It needs Python 3.11+ and only the standard library.

It never touches the game. Run it in either of two ways:

- **From a repository checkout (Windows, Linux, macOS):** `python advisor/advisor.py <command> [options]` (`python3` on Linux and macOS).
- **On a Windows PC with the plugin installed and no system Python:** `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd <command> [options]`. On every load, the plugin writes `advisor.cmd` atomically in its config folder, pointing at the installed plugin's packed `python.exe` and `advisor.py` by relative path (`%~dp0...`) and forwarding all arguments and exit codes unchanged.
  - **PowerShell:** `& "$env:APPDATA\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd" cleanup --json out.json --no-table`
  - **cmd.exe:** `"%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd" cleanup --json out.json --no-table`
  - **Git Bash note:** MSYS2 / Git Bash has trouble invoking `.cmd` files whose path contains spaces (such as a Windows user folder with a space) and can misparse quoted arguments. From Git Bash, invoke the installed plugin's `python/python.exe` directly or call `advisor.cmd` through PowerShell (include `; exit $LASTEXITCODE` so exit codes like `2` are not collapsed to `1`):
    ```bash
    powershell.exe -NoProfile -Command '& "$env:APPDATA\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd" cleanup --json out.json --no-table; exit $LASTEXITCODE'
    ```

## Commands

| Command | Does | Writes | `--json` top-level keys (besides `meta`) |
|---|---|---|---|
| (none) | every held item with its recipes and verdict | | `items` |
| `cleanup` | one action per stack of recipe materials | | `groups`, `keeping`, `kept` |
| `verdicts` | advice for the hover line and the plugin window, materials and gear | `verdicts.json` | the `verdicts.json` object itself, no `meta` |
| `plan` | `cleanup` as ordered steps | | `plan` |
| `bagmess` | one action per piece of gear | | `pieces`, `gearsetUpdates` |
| `coffers` | which job to open each gear coffer on | | `coffers` |
| `ventures` | ventures that unlock the most new recipes | | `ventures`, `retainers`, `openAtLevel`, `craftableNow` |
| `batch` | every new checkbox craftable now | | `crafts`, `subcrafts`, `pulls`, `bagSpace`, `byJob` |
| `market` | listings to reprice and candidates to list | | `reprice`, `candidates`, `freeSlots`, `staleListings`, `unpricedItems` |
| `shops ITEM...` | who sells an item | | `items` |
| `cleanup keep\|unkeep ITEM`, `cleanup keep list` | materials never to sell | `keep.json` | none |
| `cleanup keep ITEM --stacks N [--of 99]` | keep N stacks' worth, sell the rest | `keep.json` | none |
| `cleanup keep\|unkeep furnishings\|topsoil` | a kind never to sell | `keep.json` | none |
| `market --keep-file PATH --answers PATH`, `coffers --keep-file PATH` | read those answers instead of your own | | |
| `bagmess keep\|unkeep ITEM`, `bagmess keep list` | gear never to move | `keep.json` | none |
| `bagmess glamour yes\|no\|forget\|list ITEM` | looks to keep | `glamour.json` | none |

`ITEM` is an exact name, part of a name matching one item, or an item id. `keep forget ITEM` equals `unkeep ITEM`, and `keep --list` equals `keep list`. The file's form and what each rule covers are in [Keep rules](README.md#keep-rules). `python tools/plan_counts.py` (from a checkout) prints how good the advice is on a `state.json`, as counts with no item or character names.

## Flags and output

- `--json PATH` writes the full result, creating folders as needed. `--no-table` prints no report. Use both to read only the file.
- `--state PATH` reads another `state.json`. `--no-market` skips price lookups. `--cache-dir` moves the download cache (default `~/.cache/ffxiv-advisor`). `--refresh-static` forces re-downloading game data (commands that read `state.json` also refresh sheets automatically when `gameVersion` changes, keeping cached copies if offline; `shops` reads no snapshot and still needs `--refresh-static`).
- `--help` works after any command. `--version` prints the shared plugin and advisor version number and exits 0.
- `--state` changes only the input. `verdicts.json` still goes to the plugin's folder, over the live advice, unless you name a file: `verdicts --out PATH`, or `cleanup --verdicts PATH` (`cleanup` has no `--out`).
- `verdicts` and `cleanup --verdicts` take `--answers PATH`, the glamour answers used for gear.
- `verdicts --answer WORDS...` saves one answer first, then writes the advice. `WORDS` is `cleanup keep|unkeep ITEM`, `bagmess keep|unkeep ITEM` or `bagmess glamour yes|no|forget ITEM`. It takes every word after it, so put it last. It uses the same `--keep-file`, `--answers` and `--cache-dir`. If the answer cannot be saved, no advice is written, stderr ends with `answer not saved` and the exit code is not 0.
- Reports go to stdout. Errors and lookup failures go to stderr. A failed price lookup still exits 0, without prices.
- The printed tables are for people and may change. Parse JSON.
- `meta` holds `mode` (the command name, `table` for none) and `version`, plus `writtenAt` and `saddlebagRead` for commands that read `state.json` (`shops` does not).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done. Warnings may still be printed. |
| 1 | Nothing matched: no items to work on (but see below for the exports), or a name matching no item or several. |
| 2 | Could not run: wrong arguments, a missing or unreadable file, missing completion data, or a failed download. |

`verdicts` and `cleanup --verdicts` write even when no materials are left: with only gear held, or with no items at all, when `verdicts` is an empty object and the exit code is 0, not 1. If the gear sheets cannot be had, they write the materials, warn on stderr that gear is left out, and exit 0.

## `state.json` (input)

Written by the plugin every 30 seconds while logged in, at `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\state.json`. All names are camelCase and item ids are `Item` sheet row ids. The full schema is in [plugin/README.md](../plugin/README.md#schema-statejson-version-1); a made-up sample is [fixtures/state.json](fixtures/state.json).

| Key | Holds |
|---|---|
| `writtenAt` | ISO 8601 time. Check it: the advisor warns after 10 minutes but still answers. |
| `character` | name, world, current level and job |
| `inventory` | `{container, slot, itemId, quantity, hq, ...}` per stack |
| `saddlebagLoaded` | `false` means the saddlebag is unknown, not empty |
| `retainers` | by id: `name`, `seenAt`, `items`; only retainers opened at least once |
| `completedRecipes`, `jobLevels`, `gearsets`, `recommended` | progress and gear picks |
| `armoire`, `glamourDresser` | last contents seen, or `null` |
| `errors` | sections that could not be read and are empty |

## `verdicts.json` (output)

Written atomically by `verdicts` (or `cleanup --verdicts`) to the plugin's folder, unless `verdicts --out PATH` or `cleanup --verdicts PATH` says otherwise, whatever `--state` reads. It covers `cleanup`'s materials and `bagmess`'s gear.

```json
{
  "version": 1,
  "advisorVersion": "0.15.0.0",
  "writtenAt": "2026-12-25T20:32:51Z",
  "snapshotWrittenAt": "2026-12-25T20:30:00Z",
  "characterContentId": "18000000000000001",
  "verdicts": {
    "5509:nq": {
      "itemId": 5509, "hq": false, "name": "Latex", "action": "CRAFT",
      "quantity": 4, "where": ["Bags, tab 2, slot 3"],
      "summary": "Craft: 4x into Rubber (ALC 7), new in your crafting log", "marketMin": null, "askPrice": null,
      "line": "Keep: ready to craft", "remove": "keep",
      "stacks": [{"container": "Inventory1", "slot": 2, "amount": 4, "decision": "keep", "at": "tab 2, 3"}]
    }
  },
  "recipes": [{
    "recipeId": 170, "itemId": 5056, "name": "Bronze Ingot", "job": "ARM", "level": 1,
    "needs": [{"item": "Copper Ore", "quantity": 2, "from": "Ironkeeper"}], "tooLow": ""
  }],
  "silent": ["4551:nq"]
}
```

Keys are `<itemId>:nq` or `<itemId>:hq`. Read `remove` and `action`; `summary` and `line` (what the hover shows) are text for people, in words rather than codes. `quantity` totals matching copies of that quality across reported locations (including market listings). `where` lists places in words; positions appear when known. Both fields can be absent on older exports. Whatever a keep rule covers is `KEEP`, and `summary` says whether the player chose it or a rule did. When only part is kept (an amount), `action` is still `KEEP` and `summary` starts `Keep: N of them.` with what the rest is. The `cleanup` report still separates `kept` from `groups`.

- `marketMin` is the cheapest listing. `askPrice` is the price per unit to list at, from the [pricing rule](README.md#market-reprice-listings-and-fill-empty-slots), for what the advice offers for sale, including the spare stacks of an item an amount rule keeps. It is `null` for anything else, with `--no-market`, and when the lookup failed; absent on older exports.
- Every stack in bags, saddlebag, retainers and market boards has an entry, except food and potions no recipe uses and soul crystals. A material an unfinished level-log recipe needs is `KEEP`, naming the lowest such recipe and how many the whole log still takes.
- `remove` answers whether the item can be given up: `safe` (proven that nothing needs it), `move` (kept, and a slot comes free with nothing lost), `ask` (no proof either way) or `keep`. It is the most careful of its stacks' answers.
- `stacks` lists each copy held, as `container`, `slot`, `amount`, `decision` and, on a retainer, `retainer`. `at` is where the game shows it (absent when no display order is saved, and in the armoury). A `move` stack names where it goes in `to`: a retainer, `Saddlebag`, `armoire` or `glamour dresser`. When copies differ, each stack also has its own `line`, and you act on the stacks, not on `remove`. It is empty for what is only on a market board or only stored.
- `anyCopy: true` says the proof covers the item itself, so any stack of it is safe, moved or not. Omitted otherwise.
- `recipes` lists every unfinished crafting log recipe `batch` can make from what is held, with what each takes (`from` names the place to fetch it from, `make` says it is crafted on the way). `tooLow` names the Craftsmanship or Control minimum that no saved gearset for the job meets, counting gear and materia without food; it is empty otherwise.
- An item without proof never reads `LIST`, `VENDOR`, `DISCARD`, `EXPERT` or `DESYNTH`: its `action` is `ASK`, and `summary` names the route that waits behind your answer.
- `silent` lists the keys held that have no entry on purpose. The plugin calls any other item without an entry new.
- `hoverOnly: true` marks an entry added so the stack has a line, with nothing to do about it. Omitted otherwise.
- Gear carries `bagmess`'s actions: `KEEP`, `RETRIEVE`, `STORED`, `ARMOIRE`, `DRESSER`, `OUTFIT`, `ASK`, `EXPERT`, `DESYNTH`, `LIST`, `VENDOR`, `DISCARD`.
- Gear entries include `askLook`: `true` when any copy asks the look question or is `OUTFIT`, and `false` otherwise (including unread-armoire and unchecked warnings). Omitted on materials, except an `ASK` material, where it is `false`.
- Copies of one gear item share an entry, because the game's hover does not say which copy is under the cursor. `action` is the one that loses the least; `summary` lists each when they differ.
- When the crafting recipes, job levels or gear sets could not be checked, gear advice to get rid of a piece has `action` `ASK` and a `summary` starting `Not checked`.
- `characterContentId` names the character the advice is for, as a string. It is left out when the snapshot has none. The plugin hides another character's advice.
- `advisorVersion` is the advisor version that wrote the file (matching the plugin's version). `snapshotWrittenAt` is the `writtenAt` timestamp of the `state.json` snapshot the advice was computed from.

## Action words

Terminal reports and `verdicts.json`'s `action` use these.

| Word | Meaning |
|---|---|
| `SAFE` | Nothing on your crafting log still needs it. |
| `OPEN` | A recipe you have not made yet needs it. |
| `UNKNOWN` | The advisor does not know which recipes you have made. |
| `CRAFT` | Turn it into something first. |
| `LIST` | Put it on the market board. |
| `VENDOR` | Sell it to a shop NPC; the market board will not take it. |
| `DISCARD` | Nobody buys it. |
| `USE` | It teaches something you have not learned. Use it. |
| `KEEP` | Keep it: a material your crafting log still needs, gear you will wear, a supply you use, something you or your rules keep, or a cheap stack not worth a market slot. |
| `ARMOIRE`, `DRESSER`, `OUTFIT` | Store it in the armoire, the glamour dresser, or the dresser as part of an outfit. |
| `EXPERT` | Hand it in to your Grand Company (expert delivery). |
| `DESYNTH` | Desynthesise it. |
| `ASK` | You decide: gear with something still open (its look, a gear set, materia in it, or nobody buys it), or an item nothing proves you can give up. |
| `RETRIEVE`, `STORED` | Take it out of the armoire or dresser; or leave it there. |
| HQ | High quality. |
| `world`, `dc`, `region` after a price | Where that price was seen: your world, your data center, or your region. |

## Files the player owns

The plugin's **Keep**, **Stop keeping**, **Want this look?** and **Undo** buttons run `verdicts --answer` with one of the commands above and a numeric ID, for example `verdicts --answer cleanup keep 5106`, which saves the answer and writes the advice in one run. The commands themselves still only change the local answers; run them alone and refresh, or use `--answer`, to update the window and hover advice. Each plugin save copies answers to `state.json`, for example `"keep": [5106], "glamour": {"yes": [20002], "no": []}`. `keep.json`'s `kinds` and `amounts` are copied as `keepKinds` and `keepAmounts`. Reports choose each source separately: an explicit `--keep-file` or `--answers` path first (even if missing), otherwise the local file if present (even if empty), otherwise the snapshot. Older snapshots without answers supply none. Syncing does not write preferences back to the receiving machine.

`keep.json`, `glamour.json` and `layout.json` are in `%APPDATA%\ffxiv-advisor\` on Windows and `~/.config/ffxiv-advisor/` elsewhere. On Windows, a file that exists only under `~/.config/ffxiv-advisor/` is read and written there.

## Acting in the game

The advisor cannot. The plugin has separate trigger files that are off until the owner turns them on; see [plugin/README.md](../plugin/README.md#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100) and ask the owner first.

With triggers on, `command.txt` runs one text command, such as `/saddlebag` or `/invadvisor`. It cannot send chat: `/say`, `/tell`, `/party` and the game's other chat commands are refused, along with `/emote` text, `/dice` and `/random`. The file is deleted either way, so read `dalamud.log`: `Ran text command ...` or `command.txt refused, ...`.
