# FFXIV Inventory Advisor

**Shows what is safe to remove and how full your bags are.**

The **Inventory Advisor** plugin for Final Fantasy XIV needs no Python install and no terminal. It only advises: it never moves, sells or discards anything.

Open your storage, press **Refresh** in the plugin window (or type `/invadvisor refresh`), then point at an item:

![An illustration with made-up items: each item has a short line beside it, Safe to remove: every recipe made, Keep: your choice, or Your call: want this look?](docs/images/hover-advice.png)

`/invadvisor open` shows the window: one row for your bags, saddlebag and each retainer, with free slots and how many stacks are safe to remove. Open a row to see them, and press **Keep** on any you want to hold on to. Below are **Find an item**, **Your call** and **Recipes ready**.

**Start here: [Install and first use](INSTALL.md).** No programming, no Python install and no terminal needed.

## Safety and privacy

- **Third-party tools are against Square Enix's rules for FFXIV.** That includes XIVLauncher, Dalamud and every Dalamud plugin, this one too. Use them at your own risk. This project is not affiliated with Square Enix.
- **Read-only by default.** The plugin reads what you own and writes it to files on your PC. Pressing **Refresh** runs the packed read-only advisor to write `verdicts.json`. Neither one presses buttons, moves items, sells anything or sends chat.
- **Only a press starts a refresh.** When you answer in the window, press **Refresh** or type `/invadvisor refresh`, the packed advisor downloads two things as needed: game item data from GitHub, and—while **Market prices** is ticked—market prices from [Universalis](https://universalis.app/). Price requests carry item numbers and a world name, not your character's name. Untick **Market prices** (or pass `--no-market` in a command) to turn price lookups off. XIVLauncher and Dalamud also use the internet to install and update the plugin.
- **What the files hold:** your character's name and world, your items, retainers, gil, progress and answers about what to keep and which looks you want. Look before you share one.
- **One optional feature can act in the game.** It is for people who write their own scripts, and it is off unless you type `/invadvisor triggers on`. While on, any program that can write to the plugin's folder can make your character use objects, run commands that start with `/` and log in. It refuses the game's chat commands, such as `/say`, `/tell` and `/party`. Refresh never writes a trigger file or sends game input. Leave triggers off if you are not sure. Type `/invadvisor triggers` to check.

## How it decides

- **Only the level-by-level crafting log counts.** A material is safe to let go when every recipe on your crafting log's level pages that needs it, directly or through other items, is done. Master, housing and dye recipes are not goals.
- **Crafting beats selling.** If a material can only usefully become one thing and you can make it, the advice is to craft it.
- **List rather than vendor.** Anything the market board takes is `LIST`, even if it sells for 1 gil, except part of a cheap stack over 99, which is `KEEP`. You may decide something else is not worth a market slot.
- **A price shows only on a stack worth 10,000 gil or more.** It is the price to ask: just under the second cheapest other seller, HQ against HQ; your own listings do not count. With prices off or a failed lookup, no line shows one.
- **Safe to remove needs proof.** Every crafting log recipe that needs the item is made, or only other recipes use it, or nothing does and it has no use of its own. Without proof the advisor leaves it to you.
- **Empty market boards are priced high.** With at most one other seller, the price is 50,000 gil (or more, when the wider region pays more).
- **Gear is kept by default.** A piece stays if it is the best you own for any of your jobs, now or at a later level.
- **What you keep is never offered for sale.** An item, all furnishings or topsoil, or a few stacks of something: see [keep rules](advisor/README.md#keep-rules).
- **A tie is not an upgrade.** A gearset is only said to need updating for a strictly higher item level.

Every item in your bags, saddlebag, retainers and market boards gets an answer, except food and potions no recipe uses and soul crystals. The full rules are in [decisions/](decisions/).

## Words you will see

| Word | Meaning |
|---|---|
| **Safe to remove** | Proven that nothing needs it. |
| **Keep** | Something needs it, or you keep it. |
| **Your call** | No proof either way. |
| **Store it** | It belongs in the armoire or glamour dresser. |
| `New: press Refresh` | You picked it up after the last refresh. |

The codes in terminal reports and `verdicts.json` are listed for [agents and scripts](advisor/SCRIPTING.md#action-words).

**Where an item is.** In terminal reports, the `where` column can show a position, counting slots left to right, then top to bottom, in rows of five:

| Code | Place |
|---|---|
| `Bag t2:18` | inventory tab 2, slot 18 |
| `Saddle L5`, `Saddle R5` | saddlebag, left or right page, slot 5 |
| `Saddle PL5`, `Saddle PR5` | premium saddlebag, left or right page, slot 5 |
| `Kitaret t1R:9` | retainer Kitaret, tab 1, right-hand grid, slot 9 |

Positions come from the order the game last saved, so they can lag behind right after you move things.

## Extra reports in a terminal (optional)

You do not need a terminal for hover advice. If you also want full printed lists, a session checklist, coffer picks or market pricing, the plugin writes a single command (`advisor.cmd`) in its config folder that uses its packed Python:

```powershell
& "$env:APPDATA\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd" cleanup
```

| I want to know... | Command argument |
|---|---|
| which crafting materials I can get rid of | `cleanup` |
| the same, as a numbered to-do list | `plan` |
| what to do with all this gear | `bagmess` |
| which job to open a gear coffer on | `coffers` |
| advice when I hover an item in game | `verdicts` |

From a source checkout with Python installed, run `python advisor\advisor.py <command>` on Windows or `python3 advisor/advisor.py <command>` on Linux and macOS. [advisor/README.md](advisor/README.md) lists every command and option.

## For AI agents and scripts

Commands, `advisor.cmd`, exit codes, JSON output, `state.json` and `verdicts.json` are described in [advisor/SCRIPTING.md](advisor/SCRIPTING.md).

## For developers

- **License:** [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0`). Copyright (C) 2026 dterwilliger.
- **Docs:** [advisor/README.md](advisor/README.md) (commands), [plugin/README.md](plugin/README.md) (schema and options), [decisions/](decisions/) (how it works and why), [docs/roadmap.md](docs/roadmap.md), [docs/idea.md](docs/idea.md) (where the project started).
- **Build and test:** see [INSTALL.md](INSTALL.md#for-developers-build-from-source-and-test).
- **What does not belong here:** real game data (a personal `state.json`, real character or retainer names, or personal storage layouts; test data is made up), passwords, tokens or other secret values, and notes about external automation or personal machines.
- **Scope:** this is a standalone tool. Anyone should be able to install and use it from this repository alone. The plugin's [automation triggers](plugin/README.md#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100) are a generic hook any script can use; bots that drive the game do not belong here.
- **History:** issue numbers in code comments and docs (such as `(#33)`) come from development before this repository was created. Until version 0.12.0.0 the plugin was called `CraftingLogDump`.
